"""PostgreSQL async repositories with RLS, SKIP LOCKED outbox, ledger, approvals, and memory."""

from __future__ import annotations

import json
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from threadkeep_adapters.db import Database
from threadkeep_core.ids import (
    logical_operation_id,
    new_id,
    payload_digest,
    workflow_id_for_thread,
)
from threadkeep_core.models import (
    TERMINAL_JOB_STATUSES,
    ApprovalRecord,
    ApprovalStatus,
    Checkpoint,
    Decision,
    JobRecord,
    JobStatus,
    MemoryKind,
    MemoryRecord,
    OperationRecord,
    OperationStatus,
    migrate_checkpoint,
)
from threadkeep_core.routing import DecisionRoute
from threadkeep_core.transitions import TransitionEvent, apply_transition
from threadkeep_runtime.memory import Preference, reciprocal_rank_fusion

_VISIBLE_NOTE = """
    m.tenant_id = :tid
    AND m.deleted_at IS NULL AND m.superseded_by IS NULL
    AND (m.scope = 'tenant' OR (NOT :shared AND m.scope = 'private' AND m.owner_principal_id = :pid))
    AND m.valid_from <= NOW()
    AND (m.valid_until IS NULL OR m.valid_until > NOW())
    AND (m.expires_at IS NULL OR m.expires_at > NOW())
    AND (:inc_uncorr OR m.corroborated)
"""


class IdempotencyConflictError(Exception):
    """Raised when an idempotency key is reused with a different payload (HTTP 409)."""


class ReconciliationConflictError(Exception):
    """The requested resolution does not agree with the ledger or provider evidence."""


async def lock_request(conn: AsyncConnection, tenant_id: str, key: str) -> None:
    """Serialize simultaneous retries, including the first request before an inbox row exists."""
    await conn.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:scope, 0))"),
        {"scope": payload_digest([tenant_id, key])},
    )


class OptimisticConcurrencyError(Exception):
    """Raised when an expected revision or fencing token does not match."""


class ApprovalConflictError(Exception):
    """Raised when an approval is stale, expired, already decided, or payload-mismatched."""


@dataclass(frozen=True, slots=True)
class IngressResult:
    tenant_id: str
    thread_id: str
    job_id: str
    workflow_id: str
    event_id: str
    thread_seq: int
    replayed: bool


@dataclass(frozen=True, slots=True)
class ClaimedOutboxRow:
    outbox_id: int
    tenant_id: str
    thread_id: str
    job_id: str
    workflow_id: str
    event_id: str
    thread_seq: int
    signal_name: str
    payload: dict[str, Any]
    attempts: int
    max_attempts: int


def _text_to_embedding_16(content: str) -> str:
    """Deterministic lightweight 16-d hashed bag-of-words embedding for local pgvector tests."""
    vec = [0.0] * 16
    tokens = [tok.strip(".,!?:;()[]{}\"'").lower() for tok in content.split()]
    for tok in tokens:
        if not tok:
            continue
        idx = sum(ord(ch) for ch in tok) % 16
        vec[idx] += 1.0
    norm = sum(x * x for x in vec) ** 0.5
    if norm > 0:
        vec = [x / norm for x in vec]
    return "[" + ",".join(f"{x:.6f}" for x in vec) + "]"


class ThreadkeepRepository:
    """Transactional PostgreSQL persistence facade enforcing RLS on all tenant operations."""

    def __init__(self, db: Database) -> None:
        self._db = db

    @property
    def database(self) -> Database:
        return self._db

    async def decision_state(
        self, *, tenant_id: str, job_id: str
    ) -> tuple[Checkpoint, DecisionRoute | None, str, list[OperationRecord]]:
        """Read the latest committed pins, context and trusted receipts in one snapshot."""
        async with self._db.tenant_tx(tenant_id) as conn:
            row = (
                (
                    await conn.execute(
                        text("""
                SELECT j.created_by,j.decision_route,c.payload,
                    (SELECT jsonb_agg(to_jsonb(o) - 'args_payload' ORDER BY o.created_at)
                     FROM operations o WHERE o.tenant_id=j.tenant_id AND o.job_id=j.job_id) AS ops
                FROM jobs j JOIN checkpoints c USING (tenant_id,job_id,revision)
                WHERE j.tenant_id=:tid AND j.job_id=:jid
            """),
                        {"tid": tenant_id, "jid": job_id},
                    )
                )
                .mappings()
                .one()
            )
        return (
            migrate_checkpoint(dict(row["payload"])),
            DecisionRoute.model_validate(row["decision_route"]) if row["decision_route"] else None,
            str(row["created_by"]),
            [OperationRecord.model_validate(op) for op in row["ops"] or []],
        )

    async def ensure_tenant(self, tenant_id: str, name: str | None = None) -> None:
        async with self._db.admin_tx() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO tenants (tenant_id, name)
                    VALUES (:tid, :name)
                    ON CONFLICT (tenant_id) DO NOTHING
                    """
                ),
                {"tid": tenant_id, "name": name or tenant_id},
            )

    async def submit_job_ingress(
        self,
        *,
        tenant_id: str,
        principal_id: str,
        thread_id: str,
        objective: str,
        idempotency_key: str,
        input_payload: dict[str, Any],
        parent_job_id: str | None = None,
        effect_reuse_policy: str = "reuse_confirmed",
        decision_route: DecisionRoute | None = None,
        implicit_route: bool = False,
    ) -> IngressResult:
        """Atomically insert inbox event, thread sequence, job, checkpoint, and outbox row."""
        canonical = {
            "thread_id": thread_id,
            "objective": objective,
            "input_payload": input_payload,
            "parent_job_id": parent_job_id,
        }
        # Preserve the canonical digest of existing submissions and default retries.
        if effect_reuse_policy != "reuse_confirmed":
            canonical["effect_reuse_policy"] = effect_reuse_policy
        if decision_route and not implicit_route:
            canonical["decision_route"] = decision_route.choice().model_dump()
        digest = payload_digest(canonical)
        wf_id = workflow_id_for_thread(tenant_id, thread_id)

        await self.ensure_tenant(tenant_id)

        async with self._db.tenant_tx(tenant_id) as conn:
            await lock_request(conn, tenant_id, idempotency_key)
            existing = (
                (
                    await conn.execute(
                        text(
                            """
                        SELECT event_id, thread_id, job_id, thread_seq, payload_digest
                        FROM inbox_events
                        WHERE tenant_id = :tid AND idempotency_key = :ikey
                        """
                        ),
                        {"tid": tenant_id, "ikey": idempotency_key},
                    )
                )
                .mappings()
                .first()
            )

            if existing is not None:
                if existing["payload_digest"] != digest:
                    raise IdempotencyConflictError(
                        f"Idempotency key '{idempotency_key}' already used with a different payload."
                    )
                return IngressResult(
                    tenant_id=tenant_id,
                    thread_id=str(existing["thread_id"]),
                    job_id=str(existing["job_id"]),
                    workflow_id=wf_id,
                    event_id=str(existing["event_id"]),
                    thread_seq=int(existing["thread_seq"]),
                    replayed=True,
                )

            await conn.execute(
                text(
                    """
                    INSERT INTO threads (tenant_id, thread_id, workflow_id, next_seq)
                    VALUES (:tid, :thid, :wfid, 0)
                    ON CONFLICT (tenant_id, thread_id) DO NOTHING
                    """
                ),
                {"tid": tenant_id, "thid": thread_id, "wfid": wf_id},
            )

            seq_row = (
                (
                    await conn.execute(
                        text(
                            """
                        UPDATE threads
                        SET next_seq = next_seq + 1, updated_at = NOW()
                        WHERE tenant_id = :tid AND thread_id = :thid
                        RETURNING next_seq
                        """
                        ),
                        {"tid": tenant_id, "thid": thread_id},
                    )
                )
                .mappings()
                .one()
            )
            thread_seq = int(seq_row["next_seq"])

            job_id = new_id("job")
            event_id = new_id("evt")

            await conn.execute(
                text(
                    """
                    INSERT INTO jobs (
                        tenant_id, job_id, thread_id, workflow_id, status, revision,
                        objective, wake_condition, parent_job_id, effect_reuse_policy, created_by, decision_route
                    )
                    VALUES (
                        :tid, :jid, :thid, :wfid, :status, 0,
                        :objective, 'Queued for Temporal workflow pickup', :parent_job_id,
                        :reuse_policy, :created_by, CAST(:route AS JSONB)
                    )
                    """
                ),
                {
                    "tid": tenant_id,
                    "jid": job_id,
                    "thid": thread_id,
                    "wfid": wf_id,
                    "status": JobStatus.QUEUED.value,
                    "objective": objective,
                    "parent_job_id": parent_job_id,
                    "reuse_policy": effect_reuse_policy,
                    "created_by": principal_id,
                    "route": decision_route.model_dump_json() if decision_route else None,
                },
            )

            if parent_job_id and effect_reuse_policy == "reuse_confirmed":
                # The relay must never observe a retry without its confirmed receipts.
                await self._inherit_receipts(conn, tenant_id, parent_job_id, job_id)

            initial_checkpoint = Checkpoint(
                objective=objective,
                next_step="Inspect incoming evidence and evaluate acceptance criteria.",
                last_processed_seq=thread_seq,
                wake_condition="Queued for Temporal workflow pickup",
            )
            await conn.execute(
                text(
                    """
                    INSERT INTO checkpoints (
                        tenant_id, job_id, revision, transition_id, schema_version, payload
                    )
                    VALUES (:tid, :jid, 0, :trid, 2, CAST(:payload AS JSONB))
                    """
                ),
                {
                    "tid": tenant_id,
                    "jid": job_id,
                    "trid": f"init:{event_id}",
                    "payload": initial_checkpoint.model_dump_json(),
                },
            )

            event_payload = {
                "event_id": event_id,
                "tenant_id": tenant_id,
                "thread_id": thread_id,
                "job_id": job_id,
                "thread_seq": thread_seq,
                "event_type": "job_submitted",
                "objective": objective,
                "input_payload": input_payload,
                "principal_id": principal_id,
            }

            await conn.execute(
                text(
                    """
                    INSERT INTO inbox_events (
                        tenant_id, event_id, thread_id, job_id, thread_seq,
                        idempotency_key, payload_digest, event_type, payload
                    )
                    VALUES (
                        :tid, :eid, :thid, :jid, :seq,
                        :ikey, :digest, 'job_submitted', CAST(:payload AS JSONB)
                    )
                    """
                ),
                {
                    "tid": tenant_id,
                    "eid": event_id,
                    "thid": thread_id,
                    "jid": job_id,
                    "seq": thread_seq,
                    "ikey": idempotency_key,
                    "digest": digest,
                    "payload": json.dumps(event_payload),
                },
            )

            await conn.execute(
                text(
                    """
                    INSERT INTO outbox_events (
                        tenant_id, thread_id, job_id, workflow_id, event_id,
                        thread_seq, signal_name, payload, status
                    )
                    VALUES (
                        :tid, :thid, :jid, :wfid, :eid,
                        :seq, 'thread_event', CAST(:payload AS JSONB), 'pending'
                    )
                    """
                ),
                {
                    "tid": tenant_id,
                    "thid": thread_id,
                    "jid": job_id,
                    "wfid": wf_id,
                    "eid": event_id,
                    "seq": thread_seq,
                    "payload": json.dumps(event_payload),
                },
            )

            await conn.execute(
                text(
                    """
                    INSERT INTO timeline_events (
                        tenant_id, job_id, thread_id, transition_id, event_type, summary, payload
                    )
                    VALUES (
                        :tid, :jid, :thid, :trid, 'job_queued', :summary, CAST(:payload AS JSONB)
                    )
                    """
                ),
                {
                    "tid": tenant_id,
                    "jid": job_id,
                    "thid": thread_id,
                    "trid": f"queued:{event_id}",
                    "summary": f"Job queued on thread {thread_id} (seq={thread_seq}).",
                    "payload": json.dumps(
                        {
                            "event_id": event_id,
                            "thread_seq": thread_seq,
                            "decision_route": decision_route.model_dump()
                            if decision_route
                            else None,
                        }
                    ),
                },
            )

            await conn.execute(
                text("SELECT pg_notify('threadkeep_outbox', :wfid)"),
                {"wfid": wf_id},
            )
            await conn.execute(
                text("SELECT pg_notify('threadkeep_timeline', :jid)"),
                {"jid": job_id},
            )

            return IngressResult(
                tenant_id=tenant_id,
                thread_id=thread_id,
                job_id=job_id,
                workflow_id=wf_id,
                event_id=event_id,
                thread_seq=thread_seq,
                replayed=False,
            )

    async def enqueue_thread_event(
        self,
        *,
        tenant_id: str,
        thread_id: str,
        job_id: str,
        event_type: str,
        idempotency_key: str,
        payload: dict[str, Any],
    ) -> IngressResult:
        """Atomically append a follow-up event (input, approval, cancel, feed) to inbox + outbox."""
        wf_id = workflow_id_for_thread(tenant_id, thread_id)
        digest = payload_digest({"job_id": job_id, "event_type": event_type, "payload": payload})

        async with self._db.tenant_tx(tenant_id) as conn:
            await lock_request(conn, tenant_id, idempotency_key)
            existing = (
                (
                    await conn.execute(
                        text(
                            """
                        SELECT event_id, thread_id, job_id, thread_seq, payload_digest
                        FROM inbox_events
                        WHERE tenant_id = :tid AND idempotency_key = :ikey
                        """
                        ),
                        {"tid": tenant_id, "ikey": idempotency_key},
                    )
                )
                .mappings()
                .first()
            )
            if existing is not None:
                if existing["payload_digest"] != digest:
                    raise IdempotencyConflictError(
                        f"Idempotency key '{idempotency_key}' already used with a different payload."
                    )
                return IngressResult(
                    tenant_id=tenant_id,
                    thread_id=str(existing["thread_id"]),
                    job_id=str(existing["job_id"]),
                    workflow_id=wf_id,
                    event_id=str(existing["event_id"]),
                    thread_seq=int(existing["thread_seq"]),
                    replayed=True,
                )

            seq_row = (
                (
                    await conn.execute(
                        text(
                            """
                        UPDATE threads
                        SET next_seq = next_seq + 1, updated_at = NOW()
                        WHERE tenant_id = :tid AND thread_id = :thid
                        RETURNING next_seq
                        """
                        ),
                        {"tid": tenant_id, "thid": thread_id},
                    )
                )
                .mappings()
                .one()
            )
            thread_seq = int(seq_row["next_seq"])
            event_id = new_id("evt")

            envelope = {
                "event_id": event_id,
                "tenant_id": tenant_id,
                "thread_id": thread_id,
                "job_id": job_id,
                "thread_seq": thread_seq,
                "event_type": event_type,
                "payload": payload,
            }

            await conn.execute(
                text(
                    """
                    INSERT INTO inbox_events (
                        tenant_id, event_id, thread_id, job_id, thread_seq,
                        idempotency_key, payload_digest, event_type, payload
                    )
                    VALUES (
                        :tid, :eid, :thid, :jid, :seq,
                        :ikey, :digest, :etype, CAST(:payload AS JSONB)
                    )
                    """
                ),
                {
                    "tid": tenant_id,
                    "eid": event_id,
                    "thid": thread_id,
                    "jid": job_id,
                    "seq": thread_seq,
                    "ikey": idempotency_key,
                    "digest": digest,
                    "etype": event_type,
                    "payload": json.dumps(envelope),
                },
            )

            await conn.execute(
                text(
                    """
                    INSERT INTO outbox_events (
                        tenant_id, thread_id, job_id, workflow_id, event_id,
                        thread_seq, signal_name, payload, status
                    )
                    VALUES (
                        :tid, :thid, :jid, :wfid, :eid,
                        :seq, 'thread_event', CAST(:payload AS JSONB), 'pending'
                    )
                    """
                ),
                {
                    "tid": tenant_id,
                    "thid": thread_id,
                    "jid": job_id,
                    "wfid": wf_id,
                    "eid": event_id,
                    "seq": thread_seq,
                    "payload": json.dumps(envelope),
                },
            )

            await conn.execute(
                text("SELECT pg_notify('threadkeep_outbox', :wfid)"),
                {"wfid": wf_id},
            )
            await conn.execute(
                text("SELECT pg_notify('threadkeep_timeline', :jid)"),
                {"jid": job_id},
            )

            return IngressResult(
                tenant_id=tenant_id,
                thread_id=thread_id,
                job_id=job_id,
                workflow_id=wf_id,
                event_id=event_id,
                thread_seq=thread_seq,
                replayed=False,
            )

    # ---- Outbox Relay Operations ----

    async def claim_outbox_batch(
        self,
        *,
        worker_id: str,
        batch_size: int = 20,
        lease_seconds: int = 15,
    ) -> list[ClaimedOutboxRow]:
        """Claim due outbox rows with SKIP LOCKED and commit before any network I/O."""
        async with self._db.relay_tx() as conn:
            rows = (
                (
                    await conn.execute(
                        text(
                            """
                        WITH due AS (
                            SELECT outbox_id
                            FROM outbox_events
                            WHERE (status = 'pending' AND next_attempt_at <= NOW())
                               OR (status = 'leased' AND leased_until <= NOW())
                            ORDER BY outbox_id
                            LIMIT :batch_size
                            FOR UPDATE SKIP LOCKED
                        )
                        UPDATE outbox_events o
                        SET status = 'leased',
                            lease_owner = :worker_id,
                            leased_until = NOW() + make_interval(secs => :lease_secs),
                            attempts = o.attempts + 1
                        FROM due
                        WHERE o.outbox_id = due.outbox_id
                        RETURNING
                            o.outbox_id, o.tenant_id, o.thread_id, o.job_id,
                            o.workflow_id, o.event_id, o.thread_seq, o.signal_name,
                            o.payload, o.attempts, o.max_attempts
                        """
                        ),
                        {
                            "batch_size": batch_size,
                            "worker_id": worker_id,
                            "lease_secs": lease_seconds,
                        },
                    )
                )
                .mappings()
                .all()
            )

        return [
            ClaimedOutboxRow(
                outbox_id=int(r["outbox_id"]),
                tenant_id=str(r["tenant_id"]),
                thread_id=str(r["thread_id"]),
                job_id=str(r["job_id"]),
                workflow_id=str(r["workflow_id"]),
                event_id=str(r["event_id"]),
                thread_seq=int(r["thread_seq"]),
                signal_name=str(r["signal_name"]),
                payload=dict(r["payload"]),
                attempts=int(r["attempts"]),
                max_attempts=int(r["max_attempts"]),
            )
            for r in rows
        ]

    async def ack_outbox(self, outbox_id: int) -> None:
        async with self._db.relay_tx() as conn:
            await conn.execute(
                text(
                    """
                    UPDATE outbox_events
                    SET status = 'delivered', delivered_at = NOW(), leased_until = NULL
                    WHERE outbox_id = :oid
                    """
                ),
                {"oid": outbox_id},
            )

    async def fail_outbox(
        self, outbox_id: int, error: str, attempts: int, max_attempts: int
    ) -> str:
        """Apply bounded exponential backoff or quarantine poison record."""
        if attempts >= max_attempts:
            new_status = "quarantined"
            backoff_secs = 0
        else:
            new_status = "pending"
            backoff_secs = min(60, 2 ** min(attempts, 6))

        async with self._db.relay_tx() as conn:
            await conn.execute(
                text(
                    """
                    UPDATE outbox_events
                    SET status = :status,
                        last_error = :err,
                        leased_until = NULL,
                        next_attempt_at = NOW() + make_interval(secs => :backoff)
                    WHERE outbox_id = :oid
                    """
                ),
                {
                    "oid": outbox_id,
                    "status": new_status,
                    "err": error[:500],
                    "backoff": backoff_secs,
                },
            )
        return new_status

    async def redeliver_quarantined_outbox(
        self, *, tenant_id: str, outbox_id: int, principal_id: str
    ) -> bool:
        async with self._db.tenant_tx(tenant_id) as conn:
            res = await conn.execute(
                text(
                    """
                    UPDATE outbox_events
                    SET status = 'pending', attempts = 0, next_attempt_at = NOW(), last_error = NULL
                    WHERE tenant_id = :tid AND outbox_id = :oid AND status = 'quarantined'
                    RETURNING outbox_id
                    """
                ),
                {"tid": tenant_id, "oid": outbox_id},
            )
            found = res.first() is not None
            if found:
                await conn.execute(
                    text(
                        """
                        INSERT INTO audit_log (tenant_id, principal_id, action, resource_type, resource_id, outcome)
                        VALUES (:tid, :pid, 'outbox.redeliver', 'outbox_event', :rid, 'accepted')
                        """
                    ),
                    {"tid": tenant_id, "pid": principal_id, "rid": str(outbox_id)},
                )
            return found

    # ---- Jobs, Checkpoints, Decisions, Timeline ----

    async def get_job(self, *, tenant_id: str, job_id: str) -> JobRecord | None:
        async with self._db.tenant_tx(tenant_id) as conn:
            row = (
                (
                    await conn.execute(
                        text("SELECT * FROM jobs WHERE tenant_id = :tid AND job_id = :jid"),
                        {"tid": tenant_id, "jid": job_id},
                    )
                )
                .mappings()
                .first()
            )
        if row is None:
            return None
        return self._row_to_job(row)

    async def change_decision_route(
        self,
        *,
        tenant_id: str,
        principal_id: str,
        job_id: str,
        route: DecisionRoute,
        expected_revision: int,
        expected_route_revision: int,
    ) -> JobRecord:
        """Only the submitter may redirect future prompts, while the model worker is idle."""
        args = {
            "tid": tenant_id,
            "pid": principal_id,
            "jid": job_id,
            "revision": expected_revision,
            "version": expected_route_revision,
            "route": route.model_dump_json(),
        }
        async with self._db.tenant_tx(tenant_id) as conn:
            row = (
                (
                    await conn.execute(
                        text("""
                UPDATE jobs SET decision_route=CAST(:route AS JSONB), route_revision=route_revision+1,
                    updated_at=NOW()
                WHERE tenant_id=:tid AND job_id=:jid AND created_by=:pid
                    AND status IN ('queued','waiting_user','sleeping')
                    AND revision=:revision AND route_revision=:version
                RETURNING *
            """),
                        args,
                    )
                )
                .mappings()
                .first()
            )
            if not row:
                raise OptimisticConcurrencyError(
                    "Only the owner of a queued, sleeping or input-paused job can change its current route. Refresh the job."
                )
            result = self._row_to_job(row)
            summary = "Next decision: " + " → ".join(
                t.name + (f" ({t.thinking})" if t.thinking else "") for t in route.targets
            )
            await conn.execute(
                text("""
                INSERT INTO timeline_events (tenant_id,job_id,thread_id,event_type,summary,payload)
                VALUES (:tid,:jid,:thread,'decision_route_changed',:summary,CAST(:payload AS JSONB))
            """),
                {
                    **args,
                    "thread": result.thread_id,
                    "summary": summary,
                    "payload": json.dumps(
                        {
                            "decision_route": route.model_dump(),
                            "route_revision": result.route_revision,
                        }
                    ),
                },
            )
            await conn.execute(
                text("""
                INSERT INTO audit_log (tenant_id,principal_id,action,resource_type,resource_id,outcome)
                VALUES (:tid,:pid,'job.change_decision_route','job',:jid,'updated')
            """),
                args,
            )
            await conn.execute(text("SELECT pg_notify('threadkeep_timeline',:jid)"), args)
            return result

    async def get_latest_checkpoint(self, *, tenant_id: str, job_id: str) -> Checkpoint | None:
        async with self._db.tenant_tx(tenant_id) as conn:
            row = (
                (
                    await conn.execute(
                        text(
                            """
                        SELECT payload
                        FROM checkpoints
                        WHERE tenant_id = :tid AND job_id = :jid
                        ORDER BY revision DESC
                        LIMIT 1
                        """
                        ),
                        {"tid": tenant_id, "jid": job_id},
                    )
                )
                .mappings()
                .first()
            )
        if row is None:
            return None
        return migrate_checkpoint(dict(row["payload"]))

    async def commit_transition(
        self,
        *,
        tenant_id: str,
        job_id: str,
        transition_id: str,
        expected_revision: int,
        event: TransitionEvent,
        checkpoint: Checkpoint,
        summary: str,
        temporal_run_id: str | None = None,
        wake_condition: str | None = None,
        has_verified_evidence: bool = False,
        timeline_payload: dict[str, Any] | None = None,
    ) -> tuple[JobStatus, int]:
        """Transactionally commit a job transition + checkpoint + timeline event.

        Retries with the same `transition_id` return the prior committed result idempotently.
        """
        async with self._db.tenant_tx(tenant_id) as conn:
            prior = (
                (
                    await conn.execute(
                        text(
                            """
                        SELECT c.revision, j.status
                        FROM checkpoints c
                        JOIN jobs j ON j.tenant_id = c.tenant_id AND j.job_id = c.job_id
                        WHERE c.tenant_id = :tid AND c.job_id = :jid AND c.transition_id = :trid
                        """
                        ),
                        {"tid": tenant_id, "jid": job_id, "trid": transition_id},
                    )
                )
                .mappings()
                .first()
            )
            if prior is not None:
                return JobStatus(prior["status"]), int(prior["revision"])

            job_row = (
                (
                    await conn.execute(
                        text(
                            """
                        SELECT status, revision, thread_id
                        FROM jobs
                        WHERE tenant_id = :tid AND job_id = :jid
                        FOR UPDATE
                        """
                        ),
                        {"tid": tenant_id, "jid": job_id},
                    )
                )
                .mappings()
                .first()
            )
            if job_row is None:
                raise ValueError(f"Job not found: {tenant_id}/{job_id}")

            current_rev = int(job_row["revision"])
            if current_rev != expected_revision:
                raise OptimisticConcurrencyError(
                    f"Revision mismatch for {job_id}: expected {expected_revision}, actual {current_rev}"
                )

            rule = apply_transition(
                JobStatus(job_row["status"]),
                event,
                wake_condition=wake_condition,
                has_verified_evidence=has_verified_evidence,
            )
            new_rev = current_rev + 1

            await conn.execute(
                text(
                    """
                    UPDATE jobs
                    SET status = :status,
                        revision = :rev,
                        wake_condition = :wake,
                        temporal_run_id = COALESCE(:run_id, temporal_run_id),
                        updated_at = NOW()
                    WHERE tenant_id = :tid AND job_id = :jid
                    """
                ),
                {
                    "tid": tenant_id,
                    "jid": job_id,
                    "status": rule.target.value,
                    "rev": new_rev,
                    "wake": wake_condition,
                    "run_id": temporal_run_id,
                },
            )

            if rule.target in TERMINAL_JOB_STATUSES or event == TransitionEvent.APPROVAL_EXPIRED:
                # Expiring the review and closing unclaimed writes belongs to the
                # same transaction as the job state. Keep unknown receipts intact.
                await conn.execute(
                    text("""
                    UPDATE approvals SET status = 'expired', decided_at = NOW()
                    WHERE tenant_id = :tid AND job_id = :jid AND status = 'pending'
                """),
                    {"tid": tenant_id, "jid": job_id},
                )
                await conn.execute(
                    text("""
                    UPDATE operations SET status = 'rejected', updated_at = NOW()
                    WHERE tenant_id = :tid AND job_id = :jid AND status IN ('proposed', 'authorized')
                """),
                    {"tid": tenant_id, "jid": job_id},
                )

            updated_cp = checkpoint.model_copy(update={"wake_condition": wake_condition})
            await conn.execute(
                text(
                    """
                    INSERT INTO checkpoints (
                        tenant_id, job_id, revision, transition_id, schema_version, payload
                    )
                    VALUES (:tid, :jid, :rev, :trid, 2, CAST(:payload AS JSONB))
                    """
                ),
                {
                    "tid": tenant_id,
                    "jid": job_id,
                    "rev": new_rev,
                    "trid": transition_id,
                    "payload": updated_cp.model_dump_json(),
                },
            )

            await conn.execute(
                text(
                    """
                    INSERT INTO timeline_events (
                        tenant_id, job_id, thread_id, transition_id, event_type, summary, payload
                    )
                    VALUES (
                        :tid, :jid, :thid, :trid, :etype, :summary, CAST(:payload AS JSONB)
                    )
                    """
                ),
                {
                    "tid": tenant_id,
                    "jid": job_id,
                    "thid": str(job_row["thread_id"]),
                    "trid": transition_id,
                    "etype": f"job_{rule.target.value}",
                    "summary": summary,
                    "payload": json.dumps(timeline_payload or {}),
                },
            )
            await conn.execute(
                text("SELECT pg_notify('threadkeep_timeline', :jid)"),
                {"jid": job_id},
            )
            return rule.target, new_rev

    async def save_immutable_decision(
        self,
        *,
        tenant_id: str,
        job_id: str,
        decision_id: str,
        step_index: int,
        model_version: str,
        prompt_version: str,
        decision: Decision,
        input_tokens: int,
        output_tokens: int,
        cost_usd: Decimal,
    ) -> dict[str, Any]:
        """Persist immutable decision keyed by (tenant_id, job_id, decision_id) for replay safety."""
        async with self._db.tenant_tx(tenant_id) as conn:
            existing = (
                (
                    await conn.execute(
                        text(
                            """
                        SELECT decision_payload
                        FROM decisions
                        WHERE tenant_id = :tid AND job_id = :jid AND decision_id = :did
                        """
                        ),
                        {"tid": tenant_id, "jid": job_id, "did": decision_id},
                    )
                )
                .mappings()
                .first()
            )
            if existing is not None:
                return dict(existing["decision_payload"])

            payload = decision.model_dump(mode="json")
            await conn.execute(
                text(
                    """
                    INSERT INTO decisions (
                        tenant_id, job_id, decision_id, step_index, model_version,
                        prompt_version, decision_kind, decision_payload,
                        input_tokens, output_tokens, cost_usd
                    )
                    VALUES (
                        :tid, :jid, :did, :step, :mver,
                        :pver, :dkind, CAST(:payload AS JSONB),
                        :in_tok, :out_tok, :cost
                    )
                    """
                ),
                {
                    "tid": tenant_id,
                    "jid": job_id,
                    "did": decision_id,
                    "step": step_index,
                    "mver": model_version,
                    "pver": prompt_version,
                    "dkind": decision.kind,
                    "payload": json.dumps(payload),
                    "in_tok": input_tokens,
                    "out_tok": output_tokens,
                    "cost": cost_usd,
                },
            )
            return payload

    async def list_timeline(
        self, *, tenant_id: str, job_id: str, after_seq: int = 0, limit: int = 200
    ) -> list[dict[str, Any]]:
        async with self._db.tenant_tx(tenant_id) as conn:
            rows = (
                (
                    await conn.execute(
                        text(
                            """
                        SELECT seq, event_type, summary, payload, created_at
                        FROM timeline_events
                        WHERE tenant_id = :tid AND job_id = :jid AND seq > :after_seq
                        ORDER BY seq ASC
                        LIMIT :limit
                        """
                        ),
                        {"tid": tenant_id, "jid": job_id, "after_seq": after_seq, "limit": limit},
                    )
                )
                .mappings()
                .all()
            )
        return [
            {
                "seq": int(r["seq"]),
                "event_type": str(r["event_type"]),
                "summary": str(r["summary"]),
                "payload": dict(r["payload"]),
                "created_at": r["created_at"].isoformat(),
            }
            for r in rows
        ]

    # ---- Operation Ledger & Fencing ----

    async def propose_operation(
        self,
        *,
        tenant_id: str,
        job_id: str,
        intent: str,
        tool_name: str,
        tool_version: str,
        destination: str,
        canonical_args: dict[str, Any],
        draft_artifact_id: str | None = None,
        occurrence_key: str = "primary",
    ) -> OperationRecord:
        op_id = logical_operation_id(
            tenant_id=tenant_id,
            job_id=job_id,
            intent=intent,
            tool_name=tool_name,
            tool_version=tool_version,
            canonical_args=canonical_args,
            occurrence_key=occurrence_key,
        )
        digest = payload_digest(canonical_args)

        async with self._db.tenant_tx(tenant_id) as conn:
            existing = (
                (
                    await conn.execute(
                        text(
                            "SELECT * FROM operations WHERE tenant_id = :tid AND operation_id = :oid"
                        ),
                        {"tid": tenant_id, "oid": op_id},
                    )
                )
                .mappings()
                .first()
            )
            if existing is not None:
                return self._row_to_operation(existing)

            row = (
                (
                    await conn.execute(
                        text(
                            """
                        INSERT INTO operations (
                            tenant_id, operation_id, job_id, intent, tool_name, tool_version,
                            destination, args_digest, args_payload, draft_artifact_id,
                            provider_idempotency_key, status
                        )
                        VALUES (
                            :tid, :oid, :jid, :intent, :tname, :tver,
                            :dest, :digest, CAST(:args AS JSONB), :draft_id,
                            :ikey, :status
                        )
                        RETURNING *
                        """
                        ),
                        {
                            "tid": tenant_id,
                            "oid": op_id,
                            "jid": job_id,
                            "intent": intent,
                            "tname": tool_name,
                            "tver": tool_version,
                            "dest": destination,
                            "digest": digest,
                            "args": json.dumps(canonical_args),
                            "draft_id": draft_artifact_id,
                            "ikey": op_id,
                            "status": OperationStatus.PROPOSED.value,
                        },
                    )
                )
                .mappings()
                .one()
            )
            return self._row_to_operation(row)

    async def claim_operation_for_dispatch(
        self, *, tenant_id: str, operation_id: str, allow_reclaim: bool = False
    ) -> tuple[OperationRecord, int | None]:
        """Only a new dispatch claim earns a token. Reclaim requires provider idempotency."""
        async with self._db.tenant_tx(tenant_id) as conn:
            row = (
                (
                    await conn.execute(
                        text(
                            """
                        UPDATE operations
                        SET status = 'dispatching',
                            fencing_token = fencing_token + 1,
                            updated_at = NOW()
                        WHERE tenant_id = :tid
                          AND operation_id = :oid
                          AND (status = 'authorized' OR (:reclaim AND status = 'dispatching'))
                        RETURNING *
                        """
                        ),
                        {"tid": tenant_id, "oid": operation_id, "reclaim": allow_reclaim},
                    )
                )
                .mappings()
                .first()
            )
            if row is None:
                cur = (
                    (
                        await conn.execute(
                            text(
                                "SELECT * FROM operations WHERE tenant_id = :tid AND operation_id = :oid"
                            ),
                            {"tid": tenant_id, "oid": operation_id},
                        )
                    )
                    .mappings()
                    .first()
                )
                if cur is None:
                    raise ValueError(f"Operation not found: {operation_id}")
                return self._row_to_operation(cur), None

            fencing = int(row["fencing_token"])
            attempt_count_row = (
                (
                    await conn.execute(
                        text(
                            """
                        SELECT COALESCE(MAX(attempt_number), 0) + 1 AS next_attempt
                        FROM operation_attempts
                        WHERE tenant_id = :tid AND operation_id = :oid
                        """
                        ),
                        {"tid": tenant_id, "oid": operation_id},
                    )
                )
                .mappings()
                .one()
            )
            await conn.execute(
                text(
                    """
                    INSERT INTO operation_attempts (
                        tenant_id, operation_id, attempt_number, fencing_token, status
                    )
                    VALUES (:tid, :oid, :anum, :ftok, 'dispatching')
                    """
                ),
                {
                    "tid": tenant_id,
                    "oid": operation_id,
                    "anum": int(attempt_count_row["next_attempt"]),
                    "ftok": fencing,
                },
            )
            return self._row_to_operation(row), fencing

    async def record_operation_outcome(
        self,
        *,
        tenant_id: str,
        operation_id: str,
        fencing_token: int,
        status: OperationStatus,
        provider_receipt_id: str | None = None,
        error_message: str | None = None,
    ) -> OperationRecord:
        """Commit outcome only if fencing_token matches (prevents stale worker overwrite)."""
        async with self._db.tenant_tx(tenant_id) as conn:
            row = (
                (
                    await conn.execute(
                        text(
                            """
                        UPDATE operations
                        SET status = :status,
                            provider_receipt_id = COALESCE(:receipt, provider_receipt_id),
                            error_message = :err,
                            updated_at = NOW()
                        WHERE tenant_id = :tid
                          AND operation_id = :oid
                          AND fencing_token = :ftok
                          AND status = 'dispatching'
                        RETURNING *
                        """
                        ),
                        {
                            "tid": tenant_id,
                            "oid": operation_id,
                            "ftok": fencing_token,
                            "status": status.value,
                            "receipt": provider_receipt_id,
                            "err": error_message,
                        },
                    )
                )
                .mappings()
                .first()
            )
            if row is None:
                raise OptimisticConcurrencyError(
                    f"Stale fencing_token={fencing_token} for operation {operation_id}"
                )

            await conn.execute(
                text(
                    """
                    UPDATE operation_attempts
                    SET status = :status,
                        provider_receipt_id = COALESCE(:receipt, provider_receipt_id),
                        error_message = :err,
                        finished_at = NOW()
                    WHERE tenant_id = :tid
                      AND operation_id = :oid
                      AND fencing_token = :ftok
                    """
                ),
                {
                    "tid": tenant_id,
                    "oid": operation_id,
                    "ftok": fencing_token,
                    "status": status.value,
                    "receipt": provider_receipt_id,
                    "err": error_message,
                },
            )
            return self._row_to_operation(row)

    async def get_operation(self, *, tenant_id: str, operation_id: str) -> OperationRecord | None:
        async with self._db.tenant_tx(tenant_id) as conn:
            row = (
                (
                    await conn.execute(
                        text(
                            "SELECT * FROM operations WHERE tenant_id = :tid AND operation_id = :oid"
                        ),
                        {"tid": tenant_id, "oid": operation_id},
                    )
                )
                .mappings()
                .first()
            )
        return self._row_to_operation(row) if row else None

    async def list_operations_for_job(
        self, *, tenant_id: str, job_id: str
    ) -> list[OperationRecord]:
        async with self._db.tenant_tx(tenant_id) as conn:
            rows = (
                (
                    await conn.execute(
                        text(
                            """
                        SELECT * FROM operations
                        WHERE tenant_id = :tid AND job_id = :jid
                        ORDER BY created_at ASC
                        """
                        ),
                        {"tid": tenant_id, "jid": job_id},
                    )
                )
                .mappings()
                .all()
            )
        return [self._row_to_operation(r) for r in rows]

    # ---- Approvals ----

    async def create_approval(
        self,
        *,
        tenant_id: str,
        job_id: str,
        operation_id: str,
        tool_name: str,
        destination: str,
        payload_digest_str: str,
        redacted_preview: str,
        rationale: str,
        decline_consequences: str,
        policy_version: str,
        ttl_seconds: int = 86400,
    ) -> ApprovalRecord:
        approval_id = new_id("appr")
        async with self._db.tenant_tx(tenant_id) as conn:
            existing = (
                (
                    await conn.execute(
                        text(
                            """
                        SELECT * FROM approvals
                        WHERE tenant_id = :tid AND operation_id = :oid AND status = 'pending'
                        """
                        ),
                        {"tid": tenant_id, "oid": operation_id},
                    )
                )
                .mappings()
                .first()
            )
            if existing is not None:
                return self._row_to_approval(existing)

            row = (
                (
                    await conn.execute(
                        text(
                            """
                        INSERT INTO approvals (
                            tenant_id, approval_id, job_id, operation_id, tool_name,
                            destination, payload_digest, redacted_preview, rationale,
                            decline_consequences, policy_version, status, expires_at
                        )
                        VALUES (
                            :tid, :aid, :jid, :oid, :tname,
                            :dest, :digest, :preview, :rationale,
                            :decline, :pver, 'pending', NOW() + :ttl * INTERVAL '1 second'
                        )
                        RETURNING *
                        """
                        ),
                        {
                            "tid": tenant_id,
                            "aid": approval_id,
                            "jid": job_id,
                            "oid": operation_id,
                            "tname": tool_name,
                            "dest": destination,
                            "digest": payload_digest_str,
                            "preview": redacted_preview,
                            "rationale": rationale,
                            "decline": decline_consequences,
                            "pver": policy_version,
                            "ttl": ttl_seconds,
                        },
                    )
                )
                .mappings()
                .one()
            )
            return self._row_to_approval(row)

    async def decide_approval(
        self,
        *,
        tenant_id: str,
        approval_id: str,
        reviewer_id: str,
        decision: ApprovalStatus,
        expected_payload_digest: str | None = None,
        note: str | None = None,
    ) -> ApprovalRecord:
        """Atomically consume an approval using database NOW() to resolve expiry races."""
        if decision not in {ApprovalStatus.APPROVED, ApprovalStatus.DENIED}:
            raise ValueError("Decision must be 'approved' or 'denied'")

        async with self._db.tenant_tx(tenant_id) as conn:
            result = await self._decide_approval(
                conn,
                tenant_id=tenant_id,
                approval_id=approval_id,
                reviewer_id=reviewer_id,
                decision=decision,
                expected_payload_digest=expected_payload_digest,
                note=note,
            )
        if result.status == ApprovalStatus.EXPIRED:
            # Report the conflict after commit so the expired state survives.
            raise ApprovalConflictError(f"Approval {approval_id} expired at database time.")
        return result

    async def _decide_approval(
        self,
        conn: AsyncConnection,
        *,
        tenant_id: str,
        approval_id: str,
        reviewer_id: str,
        decision: ApprovalStatus,
        expected_payload_digest: str | None,
        note: str | None,
    ) -> ApprovalRecord:
        row = (
            (
                await conn.execute(
                    text(
                        """
                    SELECT a.*, (a.expires_at <= NOW()) AS is_expired, j.thread_id
                    FROM approvals a
                    JOIN jobs j ON j.tenant_id = a.tenant_id AND j.job_id = a.job_id
                    WHERE a.tenant_id = :tid AND a.approval_id = :aid
                    FOR UPDATE OF a
                    """
                    ),
                    {"tid": tenant_id, "aid": approval_id},
                )
            )
            .mappings()
            .first()
        )
        if row is None:
            raise ApprovalConflictError(f"Approval not found: {approval_id}")

        if row["status"] != ApprovalStatus.PENDING.value:
            raise ApprovalConflictError(
                f"Approval {approval_id} already finalized with status '{row['status']}'."
            )

        if expected_payload_digest and row["payload_digest"] != expected_payload_digest:
            raise ApprovalConflictError(
                f"Payload digest mismatch for approval {approval_id}; fresh approval required."
            )

        if bool(row["is_expired"]):
            expired = await conn.execute(
                text("""
                    UPDATE approvals SET status = 'expired', decided_at = NOW()
                    WHERE tenant_id = :tid AND approval_id = :aid RETURNING *
                """),
                {"tid": tenant_id, "aid": approval_id},
            )
            return self._row_to_approval(expired.mappings().one())

        updated = (
            (
                await conn.execute(
                    text(
                        """
                    UPDATE approvals
                    SET status = :status,
                        reviewer_id = :reviewer,
                        decision_note = :note,
                        decided_at = NOW()
                    WHERE tenant_id = :tid AND approval_id = :aid
                    RETURNING *
                    """
                    ),
                    {
                        "tid": tenant_id,
                        "aid": approval_id,
                        "status": decision.value,
                        "reviewer": reviewer_id,
                        "note": note,
                    },
                )
            )
            .mappings()
            .one()
        )

        op_status = (
            OperationStatus.AUTHORIZED.value
            if decision == ApprovalStatus.APPROVED
            else OperationStatus.REJECTED.value
        )
        op = await conn.execute(
            text("""
                UPDATE operations SET status = :op_status, updated_at = NOW()
                WHERE tenant_id = :tid AND operation_id = :oid AND job_id = :jid
                  AND status = 'proposed' AND args_digest = :digest
                  AND tool_name = :tool AND destination = :dest
                RETURNING operation_id
                """),
            {
                "tid": tenant_id,
                "oid": row["operation_id"],
                "jid": row["job_id"],
                "op_status": op_status,
                "digest": row["payload_digest"],
                "tool": row["tool_name"],
                "dest": row["destination"],
            },
        )
        if op.scalar_one_or_none() is None:
            raise ApprovalConflictError("Operation changed. A new approval is required.")

        await self._queue_review_event(
            conn,
            tenant_id=tenant_id,
            thread_id=row["thread_id"],
            job_id=row["job_id"],
            event_type=(
                "approval_approved" if decision == ApprovalStatus.APPROVED else "approval_denied"
            ),
            payload={
                "approval_id": approval_id,
                "operation_id": row["operation_id"],
                "reviewer_id": reviewer_id,
                "decision": decision.value,
            },
        )
        await conn.execute(
            text(
                """
                INSERT INTO audit_log (
                    tenant_id, principal_id, action, resource_type, resource_id, outcome, metadata
                )
                VALUES (
                    :tid, :pid, :action, 'approval', :rid, :outcome, CAST(:meta AS JSONB)
                )
                """
            ),
            {
                "tid": tenant_id,
                "pid": reviewer_id,
                "action": f"approval.{decision.value}",
                "rid": approval_id,
                "outcome": decision.value,
                "meta": json.dumps({"operation_id": str(row["operation_id"])}),
            },
        )
        return self._row_to_approval(updated)

    @staticmethod
    async def _queue_review_event(
        conn: AsyncConnection,
        *,
        tenant_id: str,
        thread_id: str,
        job_id: str,
        event_type: str,
        payload: dict[str, Any],
    ) -> None:
        """Persist each wake with the decision, its sequence and a matching relay envelope."""
        seq = (
            await conn.execute(
                text("""
            UPDATE threads SET next_seq = next_seq + 1, updated_at = NOW()
            WHERE tenant_id = :tid AND thread_id = :thid RETURNING next_seq
        """),
                {"tid": tenant_id, "thid": thread_id},
            )
        ).scalar_one()
        envelope = {
            "event_id": new_id("evt"),
            "tenant_id": tenant_id,
            "thread_id": thread_id,
            "job_id": job_id,
            "thread_seq": seq,
            "event_type": event_type,
            "payload": payload,
        }
        values = {
            **envelope,
            "workflow_id": workflow_id_for_thread(tenant_id, thread_id),
            "digest": payload_digest(envelope),
            "payload": json.dumps(envelope),
        }
        await conn.execute(
            text("""
            INSERT INTO inbox_events (
                tenant_id, event_id, thread_id, job_id, thread_seq,
                idempotency_key, payload_digest, event_type, payload
            ) VALUES (
                :tenant_id, :event_id, :thread_id, :job_id, :thread_seq,
                :event_id, :digest, :event_type, CAST(:payload AS JSONB)
            )
        """),
            values,
        )
        await conn.execute(
            text("""
            INSERT INTO outbox_events (
                tenant_id, thread_id, job_id, workflow_id, event_id,
                thread_seq, signal_name, payload, status
            ) VALUES (
                :tenant_id, :thread_id, :job_id, :workflow_id, :event_id,
                :thread_seq, 'thread_event', CAST(:payload AS JSONB), 'pending'
            )
        """),
            values,
        )
        await conn.execute(text("SELECT pg_notify('threadkeep_outbox', :workflow_id)"), values)

    async def get_approval(self, *, tenant_id: str, approval_id: str) -> ApprovalRecord | None:
        async with self._db.tenant_tx(tenant_id) as conn:
            row = (
                (
                    await conn.execute(
                        text(
                            "SELECT * FROM approvals WHERE tenant_id = :tid AND approval_id = :aid"
                        ),
                        {"tid": tenant_id, "aid": approval_id},
                    )
                )
                .mappings()
                .first()
            )
        return self._row_to_approval(row) if row else None

    async def list_approvals_for_job(self, *, tenant_id: str, job_id: str) -> list[ApprovalRecord]:
        async with self._db.tenant_tx(tenant_id) as conn:
            rows = (
                (
                    await conn.execute(
                        text(
                            """
                        SELECT * FROM approvals
                        WHERE tenant_id = :tid AND job_id = :jid
                        ORDER BY created_at ASC
                        """
                        ),
                        {"tid": tenant_id, "jid": job_id},
                    )
                )
                .mappings()
                .all()
            )
        return [self._row_to_approval(r) for r in rows]

    # ---- Memory (PostgreSQL FTS default + optional pgvector RRF) ----

    async def add_memory(self, record: MemoryRecord) -> None:
        emb = _text_to_embedding_16(record.content)
        async with self._db.tenant_tx(record.tenant_id) as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO memory_entries (
                        tenant_id, memory_id, thread_id, kind, owner_principal_id,
                        scope, content, embedding, source_event_id, confidence,
                        corroborated, valid_from, valid_until, expires_at,
                        superseded_by, executable
                    )
                    VALUES (
                        :tid, :mid, :thid, :kind, :owner,
                        :scope, :content, CAST(:emb AS vector), :src, :conf,
                        :corr, :vfrom, :vuntil, :exp,
                        :sup, FALSE
                    )
                    ON CONFLICT (tenant_id, memory_id) DO NOTHING
                    """
                ),
                {
                    "tid": record.tenant_id,
                    "mid": record.memory_id,
                    "thid": record.thread_id,
                    "kind": record.kind.value,
                    "owner": record.owner_principal_id,
                    "scope": record.scope,
                    "content": record.content,
                    "emb": emb,
                    "src": record.source_event_id,
                    "conf": record.confidence,
                    "corr": record.corroborated,
                    "vfrom": record.valid_from,
                    "vuntil": record.valid_until,
                    "exp": record.expires_at,
                    "sup": record.superseded_by,
                },
            )

    async def search_memories(
        self,
        *,
        tenant_id: str,
        principal_id: str,
        query: str,
        kinds: tuple[MemoryKind, ...] | None = None,
        limit: int = 10,
        use_vector_rrf: bool = False,
        include_uncorroborated: bool = False,
        shared_only: bool = False,
        memory_ids: list[str] | None = None,
        exclude_hidden: bool = False,
    ) -> list[MemoryRecord]:
        """One visibility predicate for browsing, recall, vector search and revalidation."""
        query = query.replace("\x00", "").strip()[:512]
        params: dict[str, Any] = {
            "tid": tenant_id,
            "pid": principal_id,
            "shared": shared_only,
            "exclude_hidden": exclude_hidden and not shared_only,
            "q": query,
            "inc_uncorr": include_uncorroborated,
            "kinds": [k.value for k in kinds] if kinds else None,
            "ids": memory_ids,
            "lim": limit * 2 if use_vector_rrf and query else limit,
        }
        # All variable data is bound. Invalid legacy scopes are invisible by default.
        visible = (
            _VISIBLE_NOTE
            + """
            AND (NOT :exclude_hidden OR NOT EXISTS (
                SELECT 1 FROM memory_preferences p
                WHERE p.tenant_id=m.tenant_id AND p.principal_id=:pid
                  AND p.memory_id=m.memory_id AND p.preference='hide'
            ))
            AND (CAST(:kinds AS TEXT[]) IS NULL OR kind = ANY(CAST(:kinds AS TEXT[])))
            AND (CAST(:ids AS TEXT[]) IS NULL OR memory_id = ANY(CAST(:ids AS TEXT[])))
        """
        )
        # Build an OR of normalized, quoted lexemes. Natural questions rarely contain
        # exactly the words in a saved preference. No raw query syntax is accepted.
        search = f"""
            WITH terms AS (
                SELECT CAST(string_agg(quote_literal(word), ' | ') AS tsquery) AS phrase
                FROM unnest(tsvector_to_array(to_tsvector('english', :q))) AS words(word)
            )
            SELECT m.* FROM memory_entries m CROSS JOIN terms
            WHERE {visible} AND m.content_tsv @@ phrase
            ORDER BY ts_rank_cd(m.content_tsv, phrase) DESC, created_at DESC, memory_id
            LIMIT :lim
        """
        recent = f"""
            SELECT m.* FROM memory_entries m WHERE {visible}
            ORDER BY created_at DESC, memory_id LIMIT :lim
        """
        async with self._db.tenant_tx(tenant_id) as conn:
            rows = (await conn.execute(text(search if query else recent), params)).mappings()
            hits = {str(row["memory_id"]): self._row_to_memory(row) for row in rows}
            if not use_vector_rrf or not query:
                return list(hits.values())[:limit]

            lexical = list(hits)
            vector_search = f"""
                SELECT m.* FROM memory_entries m WHERE {visible} AND embedding IS NOT NULL
                ORDER BY embedding <=> CAST(:qemb AS vector), created_at DESC, memory_id
                LIMIT :lim
            """
            rows = (
                await conn.execute(
                    text(vector_search), {**params, "qemb": _text_to_embedding_16(query)}
                )
            ).mappings()
            vector_ids = []
            for row in rows:
                key = str(row["memory_id"])
                hits.setdefault(key, self._row_to_memory(row))
                vector_ids.append(key)
            return [hits[mid] for mid, _ in reciprocal_rank_fusion(lexical, vector_ids)[:limit]]

    async def memory_preferences(
        self,
        *,
        tenant_id: str,
        principal_id: str,
        memory_ids: list[str],
    ) -> dict[str, Preference]:
        """Map visible IDs to this reader's choice, omitting erased and ineligible records."""
        if not memory_ids:
            return {}
        async with self._db.tenant_tx(tenant_id) as conn:
            rows = await conn.execute(
                text(f"""
                SELECT m.memory_id, COALESCE(p.preference,'normal')
                FROM memory_entries m LEFT JOIN memory_preferences p
                  ON p.tenant_id=m.tenant_id AND p.memory_id=m.memory_id AND p.principal_id=:pid
                WHERE {_VISIBLE_NOTE} AND m.memory_id=ANY(CAST(:ids AS TEXT[]))
            """),
                {
                    "tid": tenant_id,
                    "pid": principal_id,
                    "shared": False,
                    "inc_uncorr": False,
                    "ids": memory_ids,
                },
            )
            return {row[0]: row[1] for row in rows}

    async def set_memory_preference(
        self,
        *,
        tenant_id: str,
        principal_id: str,
        memory_id: str,
        preference: Preference,
    ) -> bool:
        """Serialize a reader's preference with deletion. Normal removes the override."""
        params = {
            "tid": tenant_id,
            "pid": principal_id,
            "mid": memory_id,
            "pref": preference,
            "shared": False,
            "inc_uncorr": False,
        }
        async with self._db.tenant_tx(tenant_id) as conn:
            found = await conn.scalar(
                text(f"""
                SELECT 1 FROM memory_entries m WHERE {_VISIBLE_NOTE} AND m.memory_id=:mid FOR UPDATE
            """),
                params,
            )
            if not found:
                return False
            if preference == "normal":
                await conn.execute(
                    text("""
                    DELETE FROM memory_preferences
                    WHERE tenant_id=:tid AND principal_id=:pid AND memory_id=:mid
                """),
                    params,
                )
            else:
                await conn.execute(
                    text("""
                    INSERT INTO memory_preferences(tenant_id,principal_id,memory_id,preference)
                    VALUES (:tid,:pid,:mid,:pref)
                    ON CONFLICT (tenant_id,principal_id,memory_id) DO UPDATE
                    SET preference=excluded.preference, updated_at=NOW()
                    WHERE memory_preferences.preference<>excluded.preference
                """),
                    params,
                )
            return True

    async def delete_memory(self, *, tenant_id: str, memory_id: str, principal_id: str) -> bool:
        """Delete memory and scrub derived FTS/vector content while preserving audit metadata."""
        async with self._db.tenant_tx(tenant_id) as conn:
            res = await conn.execute(
                text(
                    """
                    UPDATE memory_entries
                    SET content = '',
                        embedding = NULL,
                        deleted_at = NOW()
                    WHERE tenant_id = :tid AND memory_id = :mid AND deleted_at IS NULL
                      AND owner_principal_id = :pid
                    RETURNING memory_id
                    """
                ),
                {"tid": tenant_id, "mid": memory_id, "pid": principal_id},
            )
            deleted = res.first() is not None
            if deleted:
                await conn.execute(
                    text("DELETE FROM memory_preferences WHERE tenant_id=:tid AND memory_id=:mid"),
                    {"tid": tenant_id, "mid": memory_id},
                )
                await conn.execute(
                    text(
                        """
                        INSERT INTO audit_log (tenant_id, principal_id, action, resource_type, resource_id, outcome)
                        VALUES (:tid, :pid, 'memory.delete', 'memory', :mid, 'deleted')
                        """
                    ),
                    {"tid": tenant_id, "pid": principal_id, "mid": memory_id},
                )
            return deleted

    # ---- Budgets ----

    async def reserve_budget(
        self,
        *,
        tenant_id: str,
        job_id: str,
        decision_id: str,
        amount_usd: Decimal,
        daily_limit_usd: Decimal,
    ) -> str:
        """Atomically reserve spend before inference, enforcing daily tenant cap."""
        async with self._db.tenant_tx(tenant_id) as conn:
            return await self.reserve_in_transaction(
                conn,
                tenant_id=tenant_id,
                job_id=job_id,
                decision_id=decision_id,
                amount_usd=amount_usd,
                daily_limit_usd=daily_limit_usd,
            )

    @staticmethod
    async def reserve_in_transaction(
        conn: AsyncConnection,
        *,
        tenant_id: str,
        job_id: str,
        decision_id: str,
        amount_usd: Decimal,
        daily_limit_usd: Decimal | None = None,
    ) -> str:
        # Serialize the cap check and insert across every worker sharing this tenant.
        if amount_usd < 0:
            raise ValueError("A reservation cannot be negative.")
        configured = (
            await conn.execute(
                text(
                    "SELECT daily_spend_limit_usd FROM tenants WHERE tenant_id=:tid FOR NO KEY UPDATE"
                ),
                {"tid": tenant_id},
            )
        ).scalar_one()
        daily_limit_usd = (
            configured if daily_limit_usd is None else min(configured, daily_limit_usd)
        )
        existing = (
            (
                await conn.execute(
                    text(
                        """
                    SELECT reservation_id
                    FROM budget_reservations
                    WHERE tenant_id = :tid AND job_id = :jid AND decision_id = :did
                    """
                    ),
                    {"tid": tenant_id, "jid": job_id, "did": decision_id},
                )
            )
            .mappings()
            .first()
        )
        if existing is not None:
            return str(existing["reservation_id"])

        spent_row = (
            (
                await conn.execute(
                    text(
                        """
                    SELECT COALESCE(SUM(COALESCE(actual_usd, reserved_usd)), 0) AS total_usd
                    FROM budget_reservations
                    WHERE tenant_id = :tid AND created_at >= date_trunc('day', NOW())
                    """
                    ),
                    {"tid": tenant_id},
                )
            )
            .mappings()
            .one()
        )
        total_today = Decimal(str(spent_row["total_usd"]))
        if total_today + amount_usd > daily_limit_usd:
            raise ValueError(
                f"Daily tenant spend limit exceeded ({total_today + amount_usd} > {daily_limit_usd})"
            )

        res_id = new_id("bud")
        await conn.execute(
            text(
                """
                INSERT INTO budget_reservations (
                    tenant_id, reservation_id, job_id, decision_id, reserved_usd, status
                )
                VALUES (:tid, :rid, :jid, :did, :amt, 'reserved')
                """
            ),
            {
                "tid": tenant_id,
                "rid": res_id,
                "jid": job_id,
                "did": decision_id,
                "amt": amount_usd,
            },
        )
        return res_id

    async def reconcile_budget(
        self, *, tenant_id: str, reservation_id: str, actual_usd: Decimal | None
    ) -> None:
        status = "reconciled" if actual_usd is not None else "unknown"
        async with self._db.tenant_tx(tenant_id) as conn:
            await conn.execute(
                text(
                    """
                    UPDATE budget_reservations
                    SET actual_usd = :actual, status = :status, reconciled_at = NOW()
                    WHERE tenant_id = :tid AND reservation_id = :rid
                    """
                ),
                {"tid": tenant_id, "rid": reservation_id, "actual": actual_usd, "status": status},
            )

    # ---- Schedules ----

    async def create_schedule(
        self,
        *,
        tenant_id: str,
        schedule_id: str,
        thread_id: str,
        cron_expression: str,
        timezone: str,
        overlap_policy: str,
        catchup_window_seconds: int,
        objective: str,
    ) -> dict[str, Any]:
        async with self._db.tenant_tx(tenant_id) as conn:
            row = (
                (
                    await conn.execute(
                        text(
                            """
                        INSERT INTO schedules (
                            tenant_id, schedule_id, thread_id, cron_expression, timezone,
                            overlap_policy, catchup_window_seconds, objective
                        )
                        VALUES (:tid, :sid, :thid, :cron, :tz, :ov, :cw, :obj)
                        RETURNING *
                        """
                        ),
                        {
                            "tid": tenant_id,
                            "sid": schedule_id,
                            "thid": thread_id,
                            "cron": cron_expression,
                            "tz": timezone,
                            "ov": overlap_policy,
                            "cw": catchup_window_seconds,
                            "obj": objective,
                        },
                    )
                )
                .mappings()
                .one()
            )
        return {
            "schedule_id": str(row["schedule_id"]),
            "thread_id": str(row["thread_id"]),
            "cron_expression": str(row["cron_expression"]),
            "timezone": str(row["timezone"]),
            "overlap_policy": str(row["overlap_policy"]),
            "catchup_window_seconds": int(row["catchup_window_seconds"]),
            "objective": str(row["objective"]),
            "active": bool(row["active"]),
        }

    async def list_jobs(self, *, tenant_id: str, limit: int = 50) -> list[JobRecord]:
        async with self._db.tenant_tx(tenant_id) as conn:
            rows = (
                (
                    await conn.execute(
                        text(
                            """
                            SELECT * FROM jobs
                            WHERE tenant_id = :tid
                            ORDER BY created_at DESC
                            LIMIT :lim
                            """
                        ),
                        {"tid": tenant_id, "lim": limit},
                    )
                )
                .mappings()
                .all()
            )
        return [self._row_to_job(r) for r in rows]

    async def list_approvals(
        self, *, tenant_id: str, status_filter: str | None = None, limit: int = 50
    ) -> list[ApprovalRecord]:
        async with self._db.tenant_tx(tenant_id) as conn:
            rows = (
                (
                    await conn.execute(
                        text(
                            """
                            SELECT * FROM approvals
                            WHERE tenant_id = :tid
                              AND (CAST(:st AS TEXT) IS NULL OR status = CAST(:st AS TEXT))
                            ORDER BY created_at DESC
                            LIMIT :lim
                            """
                        ),
                        {"tid": tenant_id, "st": status_filter, "lim": limit},
                    )
                )
                .mappings()
                .all()
            )
        return [self._row_to_approval(r) for r in rows]

    async def get_decision(
        self, *, tenant_id: str, job_id: str, decision_id: str
    ) -> dict[str, Any] | None:
        """Return an immutable persisted decision for zero-cost cache hit before LLM calls."""
        async with self._db.tenant_tx(tenant_id) as conn:
            row = (
                (
                    await conn.execute(
                        text(
                            """
                            SELECT decision_payload, model_version, input_tokens, output_tokens, cost_usd
                            FROM decisions
                            WHERE tenant_id = :tid AND job_id = :jid AND decision_id = :did
                            """
                        ),
                        {"tid": tenant_id, "jid": job_id, "did": decision_id},
                    )
                )
                .mappings()
                .first()
            )
        if row is None:
            return None
        return {
            "decision": dict(row["decision_payload"]),
            "model_version": str(row["model_version"]),
            "input_tokens": int(row["input_tokens"]),
            "output_tokens": int(row["output_tokens"]),
            "cost_usd": str(row["cost_usd"]),
        }

    async def get_job_bundle(self, *, tenant_id: str, job_id: str) -> dict[str, Any] | None:
        """Fetch job, checkpoint, operations, approvals, decisions, and timeline in ONE RLS transaction."""
        async with self._db.tenant_tx(tenant_id) as conn:
            job_row = (
                (
                    await conn.execute(
                        text("SELECT * FROM jobs WHERE tenant_id = :tid AND job_id = :jid"),
                        {"tid": tenant_id, "jid": job_id},
                    )
                )
                .mappings()
                .first()
            )
            if job_row is None:
                return None

            cp_row = (
                (
                    await conn.execute(
                        text(
                            """
                            SELECT payload FROM checkpoints
                            WHERE tenant_id = :tid AND job_id = :jid
                            ORDER BY revision DESC LIMIT 1
                            """
                        ),
                        {"tid": tenant_id, "jid": job_id},
                    )
                )
                .mappings()
                .first()
            )
            op_rows = (
                (
                    await conn.execute(
                        text(
                            """
                            SELECT * FROM operations
                            WHERE tenant_id = :tid AND job_id = :jid
                            ORDER BY created_at ASC
                            """
                        ),
                        {"tid": tenant_id, "jid": job_id},
                    )
                )
                .mappings()
                .all()
            )
            appr_rows = (
                (
                    await conn.execute(
                        text(
                            """
                            SELECT * FROM approvals
                            WHERE tenant_id = :tid AND job_id = :jid
                            ORDER BY created_at ASC
                            """
                        ),
                        {"tid": tenant_id, "jid": job_id},
                    )
                )
                .mappings()
                .all()
            )
            dec_rows = (
                (
                    await conn.execute(
                        text(
                            """
                            SELECT decision_id, step_index, model_version, prompt_version,
                                   decision_kind, input_tokens, output_tokens, cost_usd, created_at,
                                   decision_source, memory_count
                            FROM decisions
                            WHERE tenant_id = :tid AND job_id = :jid
                            ORDER BY step_index ASC, created_at ASC
                            """
                        ),
                        {"tid": tenant_id, "jid": job_id},
                    )
                )
                .mappings()
                .all()
            )
            attempts = (
                (
                    await conn.execute(
                        text("""
                SELECT decision_ref,attempt_number,decision_target,attempt_outcome,status,
                    reserved_usd,actual_usd,input_tokens,output_tokens FROM budget_reservations
                WHERE tenant_id=:tid AND job_id=:jid AND decision_ref IS NOT NULL
                ORDER BY created_at,attempt_number
            """),
                        {"tid": tenant_id, "jid": job_id},
                    )
                )
                .mappings()
                .all()
            )
            tl_rows = (
                (
                    await conn.execute(
                        text(
                            """
                            SELECT seq, event_type, summary, payload, created_at
                            FROM timeline_events
                            WHERE tenant_id = :tid AND job_id = :jid
                            ORDER BY seq ASC
                            LIMIT 500
                            """
                        ),
                        {"tid": tenant_id, "jid": job_id},
                    )
                )
                .mappings()
                .all()
            )

        job = self._row_to_job(job_row)
        cp = migrate_checkpoint(dict(cp_row["payload"])) if cp_row else None
        # Accepted usage is present in decisions once. Count any discarded replies too.
        discarded = [a for a in attempts if a["attempt_outcome"] != "accepted"]
        total_in = sum(int(d["input_tokens"]) for d in dec_rows) + sum(
            a["input_tokens"] or 0 for a in discarded
        )
        total_out = sum(int(d["output_tokens"]) for d in dec_rows) + sum(
            a["output_tokens"] or 0 for a in discarded
        )
        total_cost = sum((Decimal(str(d["cost_usd"])) for d in dec_rows), Decimal("0"))

        return {
            "job": job.model_dump(mode="json"),
            "comparison_ref": next(
                (
                    ref
                    for ref in reversed(cp.evidence_refs)
                    if ref == f"comparison_{job_id}" or ref.startswith(f"comparison_{job_id}_")
                ),
                None,
            )
            if cp
            else None,
            "checkpoint": cp.model_dump(mode="json") if cp else None,
            "operations": [self._row_to_operation(r).model_dump(mode="json") for r in op_rows],
            "approvals": [self._row_to_approval(r).model_dump(mode="json") for r in appr_rows],
            "decisions": [
                {
                    "decision_id": str(d["decision_id"]),
                    "step_index": int(d["step_index"]),
                    "model_version": str(d["model_version"]),
                    "prompt_version": str(d["prompt_version"]),
                    "decision_kind": str(d["decision_kind"]),
                    "source": str(d["decision_source"]),
                    "memory_count": int(d["memory_count"]),
                    "input_tokens": int(d["input_tokens"]),
                    "output_tokens": int(d["output_tokens"]),
                    "cost_usd": str(d["cost_usd"]),
                    "created_at": d["created_at"].isoformat(),
                }
                for d in dec_rows
            ],
            "decision_attempts": [
                {
                    "decision_id": a["decision_ref"],
                    "number": a["attempt_number"],
                    "target": a["decision_target"],
                    "input_tokens": a["input_tokens"],
                    "output_tokens": a["output_tokens"],
                    "outcome": a["attempt_outcome"],
                    "status": a["status"],
                    "reserved_usd": str(a["reserved_usd"]),
                    "actual_usd": str(a["actual_usd"]) if a["actual_usd"] is not None else None,
                }
                for a in attempts
            ],
            "usage_summary": {
                "total_input_tokens": total_in,
                "total_output_tokens": total_out,
                "total_cost_usd": str(
                    total_cost
                    + sum(
                        (a["actual_usd"] for a in discarded if a["actual_usd"] is not None),
                        Decimal(0),
                    )
                ),
                "unknown_usd": str(
                    sum(
                        (a["reserved_usd"] for a in attempts if a["status"] == "unknown"),
                        Decimal(0),
                    )
                ),
                "local_decisions": sum(1 for d in dec_rows if d["decision_source"] == "local"),
                "provider_attempts": len(attempts),
                "decision_count": len(dec_rows),
            },
            "timeline": [
                {
                    "seq": int(r["seq"]),
                    "event_type": str(r["event_type"]),
                    "summary": str(r["summary"]),
                    "payload": dict(r["payload"]),
                    "created_at": r["created_at"].isoformat(),
                }
                for r in tl_rows
            ],
        }

    @staticmethod
    async def _inherit_receipts(
        conn: AsyncConnection, tenant_id: str, parent_job_id: str, job_id: str
    ) -> None:
        confirmed_ops = (
            (
                await conn.execute(
                    text(
                        """
                        SELECT * FROM operations
                        WHERE tenant_id = :tid AND job_id = :pjid AND status = 'confirmed' AND provider_receipt_id IS NOT NULL
                        """
                    ),
                    {"tid": tenant_id, "pjid": parent_job_id},
                )
            )
            .mappings()
            .all()
        )
        for op in confirmed_ops:
            new_op_id = logical_operation_id(
                tenant_id=tenant_id,
                job_id=job_id,
                intent=str(op["intent"]),
                tool_name=str(op["tool_name"]),
                tool_version=str(op["tool_version"]),
                canonical_args=dict(op["args_payload"]),
            )
            await conn.execute(
                text(
                    """
                    INSERT INTO operations (
                        tenant_id, operation_id, job_id, intent, tool_name, tool_version,
                        destination, args_digest, args_payload, draft_artifact_id,
                        provider_idempotency_key, provider_receipt_id, fencing_token, status
                    )
                    VALUES (
                        :tid, :oid, :jid, :intent, :tname, :tver,
                        :dest, :digest, CAST(:args AS JSONB), :draft_id,
                        :ikey, :rcpt, 1, 'confirmed'
                    )
                    ON CONFLICT (tenant_id, operation_id) DO NOTHING
                    """
                ),
                {
                    "tid": tenant_id,
                    "oid": new_op_id,
                    "jid": job_id,
                    "intent": str(op["intent"]),
                    "tname": str(op["tool_name"]),
                    "tver": str(op["tool_version"]),
                    "dest": str(op["destination"]),
                    "digest": str(op["args_digest"]),
                    "args": json.dumps(dict(op["args_payload"])),
                    "draft_id": op["draft_artifact_id"],
                    "ikey": op["provider_idempotency_key"],
                    "rcpt": op["provider_receipt_id"],
                },
            )

    async def create_retry_job(
        self,
        *,
        tenant_id: str,
        principal_id: str,
        parent_job_id: str,
        idempotency_key: str,
        effect_reuse_policy: str = "reuse_confirmed",
        decision_route: DecisionRoute | None = None,
        implicit_route: bool = False,
    ) -> IngressResult:
        """Create a linked retry job from a terminal job, optionally reusing confirmed effects."""
        if effect_reuse_policy not in {"reuse_confirmed", "none"}:
            raise ValueError("effect_reuse_policy must be 'reuse_confirmed' or 'none'")

        async with self._db.tenant_tx(tenant_id) as conn:
            parent_row = (
                (
                    await conn.execute(
                        text("SELECT * FROM jobs WHERE tenant_id = :tid AND job_id = :jid"),
                        {"tid": tenant_id, "jid": parent_job_id},
                    )
                )
                .mappings()
                .first()
            )
            if parent_row is None:
                raise ValueError(f"Parent job not found: {parent_job_id}")
            if JobStatus(parent_row["status"]) not in TERMINAL_JOB_STATUSES:
                raise ValueError(
                    f"Only terminal jobs can be retried; job {parent_job_id} is '{parent_row['status']}'."
                )

            inbox_row = (
                (
                    await conn.execute(
                        text(
                            """
                            SELECT payload FROM inbox_events
                            WHERE tenant_id = :tid AND job_id = :jid AND event_type = 'job_submitted'
                            ORDER BY thread_seq ASC LIMIT 1
                            """
                        ),
                        {"tid": tenant_id, "jid": parent_job_id},
                    )
                )
                .mappings()
                .first()
            )
            orig_payload = dict(inbox_row["payload"]).get("input_payload", {}) if inbox_row else {}

        return await self.submit_job_ingress(
            tenant_id=tenant_id,
            principal_id=principal_id,
            thread_id=str(parent_row["thread_id"]),
            objective=str(parent_row["objective"]),
            idempotency_key=idempotency_key,
            input_payload=dict(orig_payload),
            parent_job_id=parent_job_id,
            effect_reuse_policy=effect_reuse_policy,
            decision_route=decision_route or self._row_to_job(parent_row).decision_route,
            implicit_route=implicit_route or decision_route is None,
        )

    async def reconcile_operation_and_wake(
        self,
        *,
        tenant_id: str,
        operation_id: str,
        status: OperationStatus,
        provider_receipt_id: str | None,
        note: str,
        principal_id: str,
    ) -> OperationRecord:
        """Atomically reconcile an unknown operation, write audit log, and wake workflow via outbox."""
        async with self._db.tenant_tx(tenant_id) as conn:
            op_row = (
                (
                    await conn.execute(
                        text(
                            """
                            SELECT o.*, j.thread_id, j.workflow_id
                            FROM operations o
                            JOIN jobs j ON j.tenant_id = o.tenant_id AND j.job_id = o.job_id
                            WHERE o.tenant_id = :tid AND o.operation_id = :oid
                            FOR UPDATE OF o
                            """
                        ),
                        {"tid": tenant_id, "oid": operation_id},
                    )
                )
                .mappings()
                .first()
            )
            if op_row is None:
                raise ValueError(f"Operation not found: {operation_id}")

            if op_row["status"] != OperationStatus.UNKNOWN.value:
                raise ReconciliationConflictError("Only an unknown delivery can be reconciled.")
            if (
                status not in {OperationStatus.CONFIRMED, OperationStatus.FAILED}
                or not note.strip()
            ):
                raise ReconciliationConflictError(
                    "Choose confirmed or failed and document the evidence."
                )
            # The mock inbox is the authoritative provider log. Match the exact approved report,
            # including its job ID. A receipt from a different write cannot satisfy this operation.
            receipts = (
                (
                    await conn.execute(
                        text("""
                    SELECT i.receipt_id FROM mock_inbox_items i JOIN operations o
                    ON i.tenant_id = o.tenant_id AND i.destination = o.destination
                        AND i.payload = o.args_payload->'report' AND i.payload->>'job_id' = o.job_id
                    WHERE o.tenant_id=:tid AND o.operation_id=:oid
                """),
                        {"tid": tenant_id, "oid": operation_id},
                    )
                )
                .scalars()
                .all()
            )
            if status == OperationStatus.CONFIRMED and provider_receipt_id not in receipts:
                raise ReconciliationConflictError(
                    "A matching inbox receipt is required to confirm delivery."
                )
            if status == OperationStatus.FAILED and (receipts or provider_receipt_id is not None):
                raise ReconciliationConflictError(
                    "A delivery with a receipt cannot be marked failed."
                )

            updated = (
                (
                    await conn.execute(
                        text(
                            """
                            UPDATE operations
                            SET status = :status,
                                provider_receipt_id = COALESCE(:rcpt, provider_receipt_id),
                                error_message = :err,
                                updated_at = NOW()
                            WHERE tenant_id = :tid AND operation_id = :oid AND fencing_token = :ftok
                            RETURNING *
                            """
                        ),
                        {
                            "tid": tenant_id,
                            "oid": operation_id,
                            "ftok": int(op_row["fencing_token"]),
                            "status": status.value,
                            "rcpt": provider_receipt_id,
                            "err": note if status != OperationStatus.CONFIRMED else None,
                        },
                    )
                )
                .mappings()
                .one()
            )

            await conn.execute(
                text(
                    """
                    UPDATE operation_attempts
                    SET status = :status,
                        provider_receipt_id = COALESCE(:rcpt, provider_receipt_id),
                        error_message = :err,
                        finished_at = NOW()
                    WHERE tenant_id = :tid AND operation_id = :oid AND fencing_token = :ftok
                    """
                ),
                {
                    "tid": tenant_id,
                    "oid": operation_id,
                    "ftok": int(op_row["fencing_token"]),
                    "status": status.value,
                    "rcpt": provider_receipt_id,
                    "err": note if status != OperationStatus.CONFIRMED else None,
                },
            )

            await conn.execute(
                text(
                    """
                    INSERT INTO audit_log (
                        tenant_id, principal_id, action, resource_type, resource_id, outcome, metadata
                    )
                    VALUES (
                        :tid, :pid, 'operation.reconcile', 'operation', :oid, :outcome, CAST(:meta AS JSONB)
                    )
                    """
                ),
                {
                    "tid": tenant_id,
                    "pid": principal_id,
                    "oid": operation_id,
                    "outcome": status.value,
                    "meta": json.dumps({"receipt_id": provider_receipt_id, "note": note}),
                },
            )

            await self._queue_review_event(
                conn,
                tenant_id=tenant_id,
                thread_id=op_row["thread_id"],
                job_id=op_row["job_id"],
                event_type="operation_reconciled",
                payload={
                    "operation_id": operation_id,
                    "status": status.value,
                    "provider_receipt_id": provider_receipt_id or updated["provider_receipt_id"],
                    "note": note,
                    "reconciled_by": principal_id,
                },
            )
            return self._row_to_operation(updated)

    async def list_schedules(self, *, tenant_id: str, limit: int = 50) -> list[dict[str, Any]]:
        async with self._db.tenant_tx(tenant_id) as conn:
            rows = (
                (
                    await conn.execute(
                        text(
                            """
                            SELECT * FROM schedules
                            WHERE tenant_id = :tid
                            ORDER BY created_at DESC
                            LIMIT :lim
                            """
                        ),
                        {"tid": tenant_id, "lim": limit},
                    )
                )
                .mappings()
                .all()
            )
        return [
            {
                "schedule_id": str(r["schedule_id"]),
                "thread_id": str(r["thread_id"]),
                "cron_expression": str(r["cron_expression"]),
                "timezone": str(r["timezone"]),
                "overlap_policy": str(r["overlap_policy"]),
                "catchup_window_seconds": int(r["catchup_window_seconds"]),
                "objective": str(r["objective"]),
                "active": bool(r["active"]),
                "created_at": r["created_at"].isoformat(),
            }
            for r in rows
        ]

    async def delete_schedule(self, *, tenant_id: str, schedule_id: str) -> bool:
        async with self._db.tenant_tx(tenant_id) as conn:
            res = await conn.execute(
                text(
                    "DELETE FROM schedules WHERE tenant_id = :tid AND schedule_id = :sid RETURNING schedule_id"
                ),
                {"tid": tenant_id, "sid": schedule_id},
            )
            return res.first() is not None

    async def get_budget_summary(self, *, tenant_id: str) -> dict[str, Any]:
        async with self._db.admin_tx() as conn:
            t_row = (
                (
                    await conn.execute(
                        text(
                            "SELECT daily_spend_limit_usd, max_concurrent_jobs FROM tenants WHERE tenant_id = :tid"
                        ),
                        {"tid": tenant_id},
                    )
                )
                .mappings()
                .first()
            )
        daily_limit = Decimal(str(t_row["daily_spend_limit_usd"])) if t_row else Decimal("10.0000")
        max_concurrent = int(t_row["max_concurrent_jobs"]) if t_row else 10

        async with self._db.tenant_tx(tenant_id) as conn:
            b_row = (
                (
                    await conn.execute(
                        text(
                            """
                            SELECT
                                COALESCE(SUM(CASE WHEN status = 'reconciled' THEN actual_usd ELSE 0 END), 0) AS actual_usd,
                                COALESCE(SUM(CASE WHEN status = 'reserved' THEN reserved_usd ELSE 0 END), 0) AS reserved_usd,
                                COALESCE(SUM(CASE WHEN status = 'unknown' THEN reserved_usd ELSE 0 END), 0) AS unknown_usd,
                                COUNT(*) AS reservation_count,
                                COALESCE(SUM(input_tokens) FILTER (WHERE attempt_outcome != 'accepted'),0) AS discarded_inputs,
                                COALESCE(SUM(output_tokens) FILTER (WHERE attempt_outcome != 'accepted'),0) AS discarded_outputs
                            FROM budget_reservations
                            WHERE tenant_id = :tid AND created_at >= date_trunc('day', NOW())
                            """
                        ),
                        {"tid": tenant_id},
                    )
                )
                .mappings()
                .one()
            )
            d_row = (
                (
                    await conn.execute(
                        text(
                            """
                            SELECT COUNT(*) AS decision_count,
                                   COALESCE(SUM(input_tokens), 0) AS input_tokens,
                                   COALESCE(SUM(output_tokens), 0) AS output_tokens
                            FROM decisions
                            WHERE tenant_id = :tid AND created_at >= date_trunc('day', NOW())
                            """
                        ),
                        {"tid": tenant_id},
                    )
                )
                .mappings()
                .one()
            )
            chat = (
                (
                    await conn.execute(
                        text("""
                SELECT COUNT(*) AS turns, COALESCE(SUM(input_tokens),0) AS inputs,
                       COALESCE(SUM(output_tokens),0) AS outputs
                FROM chat_turns WHERE tenant_id=:tid AND created_at >= date_trunc('day', NOW())
                    AND status='completed'
            """),
                        {"tid": tenant_id},
                    )
                )
                .mappings()
                .one()
            )
        actual = Decimal(str(b_row["actual_usd"]))
        reserved = Decimal(str(b_row["reserved_usd"]))
        unknown = Decimal(str(b_row["unknown_usd"]))
        return {
            "tenant_id": tenant_id,
            "daily_limit_usd": str(daily_limit),
            "actual_usd": str(actual),
            "reserved_usd": str(reserved),
            "unknown_usd": str(unknown),
            "remaining_usd": str(max(Decimal("0"), daily_limit - actual - reserved - unknown)),
            "max_concurrent_jobs": max_concurrent,
            "decision_count": int(d_row["decision_count"]),
            "chat_turn_count": int(chat["turns"]),
            "reservation_count": int(b_row["reservation_count"]),
            "input_tokens": int(d_row["input_tokens"])
            + int(chat["inputs"])
            + int(b_row["discarded_inputs"]),
            "output_tokens": int(d_row["output_tokens"])
            + int(chat["outputs"])
            + int(b_row["discarded_outputs"]),
        }

    async def list_quarantined_outbox(
        self, *, tenant_id: str, limit: int = 50
    ) -> list[dict[str, Any]]:
        async with self._db.tenant_tx(tenant_id) as conn:
            rows = (
                (
                    await conn.execute(
                        text(
                            """
                            SELECT outbox_id, thread_id, job_id, event_id, thread_seq,
                                   attempts, max_attempts, last_error, created_at
                            FROM outbox_events
                            WHERE tenant_id = :tid AND status = 'quarantined'
                            ORDER BY outbox_id DESC
                            LIMIT :lim
                            """
                        ),
                        {"tid": tenant_id, "lim": limit},
                    )
                )
                .mappings()
                .all()
            )
        return [
            {
                "outbox_id": int(r["outbox_id"]),
                "thread_id": str(r["thread_id"]),
                "job_id": str(r["job_id"]),
                "event_id": str(r["event_id"]),
                "thread_seq": int(r["thread_seq"]),
                "attempts": int(r["attempts"]),
                "max_attempts": int(r["max_attempts"]),
                "last_error": r["last_error"],
                "created_at": r["created_at"].isoformat(),
            }
            for r in rows
        ]

    async def get_runtime_metrics_snapshot(self) -> dict[str, float]:
        """Compute low-cardinality Prometheus gauge values for outbox lag and pending approvals."""
        async with self._db.relay_tx() as conn:
            lag_val = (
                await conn.execute(
                    text(
                        """
                        SELECT COALESCE(
                            EXTRACT(EPOCH FROM (NOW() - MIN(created_at))), 0
                        )::FLOAT8
                        FROM outbox_events
                        WHERE status IN ('pending', 'leased')
                        """
                    )
                )
            ).scalar_one()
        async with self._db.admin_tx() as conn:
            appr_cnt = (
                await conn.execute(text("SELECT COUNT(*) FROM approvals WHERE status = 'pending'"))
            ).scalar_one()
        return {
            "outbox_lag_seconds": float(lag_val or 0.0),
            "pending_approvals": float(appr_cnt or 0),
        }

    # ---- Helpers ----

    @staticmethod
    def _row_to_job(row: Any) -> JobRecord:
        return JobRecord(
            job_id=str(row["job_id"]),
            tenant_id=str(row["tenant_id"]),
            thread_id=str(row["thread_id"]),
            workflow_id=str(row["workflow_id"]),
            temporal_run_id=row["temporal_run_id"],
            status=JobStatus(row["status"]),
            revision=int(row["revision"]),
            objective=str(row["objective"]),
            wake_condition=row["wake_condition"],
            parent_job_id=row["parent_job_id"],
            effect_reuse_policy=row["effect_reuse_policy"],
            decision_route=DecisionRoute.model_validate(row["decision_route"])
            if row["decision_route"]
            else None,
            route_revision=int(row["route_revision"]),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _row_to_operation(row: Any) -> OperationRecord:
        return OperationRecord(
            operation_id=str(row["operation_id"]),
            tenant_id=str(row["tenant_id"]),
            job_id=str(row["job_id"]),
            intent=str(row["intent"]),
            tool_name=str(row["tool_name"]),
            tool_version=str(row["tool_version"]),
            destination=str(row["destination"]),
            args_digest=str(row["args_digest"]),
            draft_artifact_id=row["draft_artifact_id"],
            provider_idempotency_key=row["provider_idempotency_key"],
            provider_receipt_id=row["provider_receipt_id"],
            fencing_token=int(row["fencing_token"]),
            status=OperationStatus(row["status"]),
            error_message=row["error_message"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _row_to_approval(row: Any) -> ApprovalRecord:
        return ApprovalRecord(
            approval_id=str(row["approval_id"]),
            tenant_id=str(row["tenant_id"]),
            job_id=str(row["job_id"]),
            operation_id=str(row["operation_id"]),
            tool_name=str(row["tool_name"]),
            destination=str(row["destination"]),
            payload_digest=str(row["payload_digest"]),
            redacted_preview=str(row["redacted_preview"]),
            rationale=str(row["rationale"]),
            decline_consequences=str(row["decline_consequences"]),
            policy_version=str(row["policy_version"]),
            status=ApprovalStatus(row["status"]),
            reviewer_id=row["reviewer_id"],
            decision_note=row["decision_note"],
            expires_at=row["expires_at"],
            created_at=row["created_at"],
            decided_at=row["decided_at"],
        )

    @staticmethod
    def _row_to_memory(row: Any) -> MemoryRecord:
        return MemoryRecord(
            memory_id=str(row["memory_id"]),
            tenant_id=str(row["tenant_id"]),
            thread_id=row["thread_id"],
            kind=MemoryKind(row["kind"]),
            owner_principal_id=str(row["owner_principal_id"]),
            scope=str(row["scope"]),
            content=str(row["content"]),
            source_event_id=str(row["source_event_id"]),
            confidence=Decimal(str(row["confidence"])),
            corroborated=bool(row["corroborated"]),
            valid_from=row["valid_from"],
            valid_until=row["valid_until"],
            expires_at=row["expires_at"],
            superseded_by=row["superseded_by"],
            created_at=row["created_at"],
        )
