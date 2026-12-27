"""Exercise the actual privileged activity with local artifacts and the PostgreSQL inbox."""

import json
from pathlib import Path
from uuid import uuid4

import pytest
from temporalio.testing import ActivityEnvironment

from threadkeep_adapters import (
    Database,
    DeterministicFixtureModelAdapter,
    MockIdempotentInboxProvider,
    MockNonIdempotentInboxProvider,
    ThreadkeepRepository,
    ThreadkeepSettings,
)
from threadkeep_adapters.artifacts import LocalArtifactStore
from threadkeep_core import ApprovalStatus
from threadkeep_core.ids import sha256_hex
from threadkeep_worker.activities import ActivityDeps, ThreadkeepActivities


@pytest.mark.fault
@pytest.mark.parametrize("fault", ["pending", "tampered", "interrupted"])
async def test_privileged_worker_never_posts_unapproved_or_ambiguous_writes(
    tmp_path: Path, fault: str
) -> None:
    cfg = ThreadkeepSettings.from_env()
    db = Database(cfg.database_url)
    tenant = f"dispatch_{uuid4().hex}"
    repo = ThreadkeepRepository(db)
    store = LocalArtifactStore(tmp_path, cfg.artifact_signing_secret)
    inbox = MockIdempotentInboxProvider(db)
    activities = ThreadkeepActivities(
        ActivityDeps(
            settings=cfg,
            repo=repo,
            artifacts=store,
            model=DeterministicFixtureModelAdapter(),
            idempotent_inbox=inbox,
            non_idempotent_inbox=MockNonIdempotentInboxProvider(db),
        )
    )
    env = ActivityEnvironment()
    try:
        job = await repo.submit_job_ingress(
            tenant_id=tenant,
            principal_id="owner",
            thread_id="review",
            objective="Compare runs",
            idempotency_key="job",
            input_payload={},
        )
        ids = {"tenant_id": tenant, "job_id": job.job_id}
        payload = json.dumps({"job_id": job.job_id, "destination": "local-review"}).encode()
        ref = f"draft_{job.job_id}_{sha256_hex(payload)}"
        await store.put_bytes(tenant_id=tenant, artifact_id=ref, content=payload)
        decision = {
            "kind": "propose_tool",
            "tool": "inbox.post",
            "reason": "Check before delivery",
            "args": {"destination": "local-review", "draft_ref": ref},
        }
        proposal = await env.run(
            activities.propose_write_and_approval, {**ids, "decision": decision}
        )
        assert proposal["requires_approval"]
        op_id = proposal["operation_id"]
        dispatch = {**ids, "operation_id": op_id, "provider_mode": "non_idempotent"}
        if fault != "pending":
            await repo.decide_approval(
                tenant_id=tenant,
                approval_id=proposal["approval_id"],
                reviewer_id="reviewer",
                decision=ApprovalStatus.APPROVED,
                expected_payload_digest=proposal["payload_digest"],
            )
        if fault == "tampered":
            (tmp_path / tenant / ref).write_bytes(b"{}")
            blocked = await env.run(
                activities.propose_write_and_approval, {**ids, "decision": decision}
            )
            assert not blocked["allowed"]
        if fault == "interrupted":
            # The former worker may have sent the request. A replacement cannot
            # safely infer the outcome, even if the local inbox looks empty.
            _, token = await repo.claim_operation_for_dispatch(tenant_id=tenant, operation_id=op_id)
            assert token is not None

        expected = {"pending": "proposed", "tampered": "failed", "interrupted": "unknown"}[fault]
        for _ in range(2):
            result = await env.run(activities.execute_external_write, dispatch)
            assert result["status"] == expected
        assert await inbox.list_items(tenant_id=tenant) == []
    finally:
        await db.close()
