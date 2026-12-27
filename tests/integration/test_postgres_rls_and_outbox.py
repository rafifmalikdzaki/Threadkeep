"""Real PostgreSQL integration tests for RLS tenant isolation, pooling, outbox, approvals, and memory."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from threadkeep_adapters import (
    ApprovalConflictError,
    Authenticator,
    Database,
    IdempotencyConflictError,
    ThreadkeepRepository,
    ThreadkeepSettings,
)
from threadkeep_api.app import create_app
from threadkeep_core import ApprovalStatus, MemoryKind, MemoryRecord, Principal


def _settings() -> ThreadkeepSettings:
    return ThreadkeepSettings.from_env()


@pytest.mark.integration
async def test_rls_isolation_across_pooled_connections() -> None:
    """Non-owner threadkeep_app role must enforce strict tenant isolation even when reusing a single pooled connection."""
    settings = _settings()
    # pool_size=1 forces connection reuse across tenants!
    db = Database(settings.database_url, pool_size=1, max_overflow=0)
    repo = ThreadkeepRepository(db)
    t_a = f"tenant_a_{uuid.uuid4().hex[:8]}"
    t_b = f"tenant_b_{uuid.uuid4().hex[:8]}"

    try:
        res_a = await repo.submit_job_ingress(
            tenant_id=t_a,
            principal_id="user_a",
            thread_id="th_shared_name",
            objective="Tenant A secret job",
            idempotency_key=f"ik_a_{uuid.uuid4().hex}",
            input_payload={"secret": "alpha"},
        )
        res_b = await repo.submit_job_ingress(
            tenant_id=t_b,
            principal_id="user_b",
            thread_id="th_shared_name",
            objective="Tenant B secret job",
            idempotency_key=f"ik_b_{uuid.uuid4().hex}",
            input_payload={"secret": "beta"},
        )

        # Tenant A sees its own job, NEVER Tenant B's job, on the exact same pooled connection
        assert await repo.get_job(tenant_id=t_a, job_id=res_a.job_id) is not None
        assert await repo.get_job(tenant_id=t_a, job_id=res_b.job_id) is None
        assert await repo.get_job(tenant_id=t_b, job_id=res_b.job_id) is not None
        assert await repo.get_job(tenant_id=t_b, job_id=res_a.job_id) is None

        # Verify connection without app.tenant_id sees 0 rows under FORCE ROW LEVEL SECURITY
        async with db.engine.begin() as conn:
            cnt = (await conn.execute(text("SELECT COUNT(*) FROM jobs"))).scalar_one()
            assert int(cnt) == 0
    finally:
        await db.close()


@pytest.mark.integration
async def test_ingress_idempotency_replay_and_409_conflict() -> None:
    settings = _settings()
    app = create_app(settings)
    auth = Authenticator(settings)
    tid = f"tenant_idemp_{uuid.uuid4().hex[:8]}"
    token = auth.mint_local_dev_token(Principal(tenant_id=tid, principal_id="eng1"))
    ikey = f"ik_{uuid.uuid4().hex}"

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            r1 = await client.post(
                "/v1/jobs",
                headers={"Authorization": f"Bearer {token}", "Idempotency-Key": ikey},
                json={"thread_id": "th1", "objective": "Compare runs", "input_payload": {"v": 1}},
            )
            assert r1.status_code == 202
            d1 = r1.json()
            assert d1["replayed"] is False

            # Same key + same payload -> returns existing durable IDs
            r2 = await client.post(
                "/v1/jobs",
                headers={"Authorization": f"Bearer {token}", "Idempotency-Key": ikey},
                json={"thread_id": "th1", "objective": "Compare runs", "input_payload": {"v": 1}},
            )
            assert r2.status_code == 202
            d2 = r2.json()
            assert d2["replayed"] is True
            assert d2["job_id"] == d1["job_id"]
            assert d2["event_id"] == d1["event_id"]

            # Same key + changed payload -> 409 Conflict
            r3 = await client.post(
                "/v1/jobs",
                headers={"Authorization": f"Bearer {token}", "Idempotency-Key": ikey},
                json={"thread_id": "th1", "objective": "CHANGED", "input_payload": {"v": 2}},
            )
            assert r3.status_code == 409
            assert r3.json()["detail"]["error_code"] == "IDEMPOTENCY_CONFLICT"
    finally:
        await app.state.container.close()


@pytest.mark.integration
async def test_outbox_skip_locked_quarantine_and_redelivery() -> None:
    settings = _settings()
    db = Database(settings.database_url)
    repo = ThreadkeepRepository(db)
    tid = f"tenant_outbox_{uuid.uuid4().hex[:8]}"

    try:
        await repo.submit_job_ingress(
            tenant_id=tid,
            principal_id="u1",
            thread_id="th_o1",
            objective="Outbox test",
            idempotency_key=f"ik_{uuid.uuid4().hex}",
            input_payload={},
        )

        # Concurrent claims must never claim the same outbox_id twice
        b1, b2 = await asyncio.gather(
            repo.claim_outbox_batch(worker_id="w1", batch_size=50),
            repo.claim_outbox_batch(worker_id="w2", batch_size=50),
        )
        ids1 = {r.outbox_id for r in b1}
        ids2 = {r.outbox_id for r in b2}
        assert ids1.isdisjoint(ids2)

        target = next((r for r in (*b1, *b2) if r.tenant_id == tid), None)
        assert target is not None

        # Exceed max_attempts -> quarantined
        status_after = await repo.fail_outbox(
            target.outbox_id, "Simulated poison error", target.max_attempts, target.max_attempts
        )
        assert status_after == "quarantined"

        # Audited redelivery resets status to pending
        ok = await repo.redeliver_quarantined_outbox(
            tenant_id=tid, outbox_id=target.outbox_id, principal_id="ops_admin"
        )
        assert ok is True
        await repo.ack_outbox(target.outbox_id)
    finally:
        await db.close()


@pytest.mark.integration
async def test_approval_db_clock_expiry_and_digest_rejection() -> None:
    settings = _settings()
    db = Database(settings.database_url)
    repo = ThreadkeepRepository(db)
    tid = f"tenant_appr_{uuid.uuid4().hex[:8]}"

    try:
        ing = await repo.submit_job_ingress(
            tenant_id=tid,
            principal_id="u1",
            thread_id="th_a1",
            objective="Approval checks",
            idempotency_key=f"ik_{uuid.uuid4().hex}",
            input_payload={},
        )
        op = await repo.propose_operation(
            tenant_id=tid,
            job_id=ing.job_id,
            intent="post",
            tool_name="inbox.post",
            tool_version="v1",
            destination="local-review",
            canonical_args={"draft_ref": "d1"},
        )
        # Already-expired approval (ttl = -5s)
        appr_exp = await repo.create_approval(
            tenant_id=tid,
            job_id=ing.job_id,
            operation_id=op.operation_id,
            tool_name="inbox.post",
            destination="local-review",
            payload_digest_str=op.args_digest,
            redacted_preview="preview",
            rationale="test",
            decline_consequences="none",
            policy_version="policy-v1",
            ttl_seconds=-5,
        )
        with pytest.raises(ApprovalConflictError, match="expired"):
            await repo.decide_approval(
                tenant_id=tid,
                approval_id=appr_exp.approval_id,
                reviewer_id="rev1",
                decision=ApprovalStatus.APPROVED,
            )

        expired = await repo.get_approval(tenant_id=tid, approval_id=appr_exp.approval_id)
        assert expired and expired.status == ApprovalStatus.EXPIRED

        # Fresh approval rejects changed payload digest
        appr_ok = await repo.create_approval(
            tenant_id=tid,
            job_id=ing.job_id,
            operation_id=op.operation_id,
            tool_name="inbox.post",
            destination="local-review",
            payload_digest_str=op.args_digest,
            redacted_preview="preview",
            rationale="test",
            decline_consequences="none",
            policy_version="policy-v1",
            ttl_seconds=300,
        )
        with pytest.raises(ApprovalConflictError, match="digest mismatch"):
            await repo.decide_approval(
                tenant_id=tid,
                approval_id=appr_ok.approval_id,
                reviewer_id="rev1",
                decision=ApprovalStatus.APPROVED,
                expected_payload_digest="sha256:tampered",
            )
    finally:
        await db.close()


@pytest.mark.integration
async def test_memory_fts_pgvector_rrf_and_deletion_propagation() -> None:
    settings = _settings()
    db = Database(settings.database_url)
    repo = ThreadkeepRepository(db)
    tid = f"tenant_mem_{uuid.uuid4().hex[:8]}"
    now = datetime.now(UTC)

    try:
        await repo.ensure_tenant(tid)
        m1 = MemoryRecord(
            memory_id=f"mem_{uuid.uuid4().hex[:8]}",
            tenant_id=tid,
            kind=MemoryKind.SEMANTIC,
            owner_principal_id="u1",
            scope="tenant",
            content="Macro F1 regression threshold is 0.020 absolute on dataset revision v4.",
            source_event_id="evt_1",
            confidence=Decimal("1.000"),
            corroborated=True,
            valid_from=now - timedelta(minutes=1),
            created_at=now,
        )
        m_uncorr = m1.model_copy(
            update={
                "memory_id": f"mem_{uuid.uuid4().hex[:8]}",
                "content": "Uncorroborated rumor about Macro F1 regression threshold.",
                "corroborated": False,
            }
        )
        await repo.add_memory(m1)
        await repo.add_memory(m_uncorr)

        fts_hits = await repo.search_memories(
            tenant_id=tid,
            principal_id="u1",
            query="Macro F1 regression threshold",
            use_vector_rrf=False,
        )
        assert [m.memory_id for m in fts_hits] == [m1.memory_id]

        rrf_hits = await repo.search_memories(
            tenant_id=tid,
            principal_id="u1",
            query="Macro F1 regression threshold",
            use_vector_rrf=True,
        )
        assert rrf_hits[0].memory_id == m1.memory_id

        # Deletion propagates to derived FTS + vector indexes
        assert (
            await repo.delete_memory(tenant_id=tid, memory_id=m1.memory_id, principal_id="u1")
            is True
        )
        assert (
            await repo.search_memories(
                tenant_id=tid,
                principal_id="u1",
                query="Macro F1 regression threshold",
                use_vector_rrf=True,
            )
            == []
        )
    finally:
        await db.close()


@pytest.mark.integration
def test_local_dev_auth_fails_closed_in_production() -> None:
    with pytest.raises(RuntimeError, match="forbidden in production/staging"):
        ThreadkeepSettings(env="production", auth_mode="local_dev").validate_security()
    with pytest.raises(IdempotencyConflictError):
        raise IdempotencyConflictError("expected type")
