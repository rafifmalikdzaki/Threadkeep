"""PostgreSQL outbox relay delivering events to Temporal via signal-with-start."""

from __future__ import annotations

import asyncio
import contextlib
import socket
import uuid
from typing import Any

from temporalio.client import Client
from temporalio.common import WorkflowIDConflictPolicy, WorkflowIDReusePolicy

from threadkeep_adapters.config import ThreadkeepSettings
from threadkeep_adapters.repositories import ClaimedOutboxRow, ThreadkeepRepository
from threadkeep_adapters.telemetry import OUTBOX_DELIVERED


class OutboxRelay:
    """Claims due SQL outbox rows with SKIP LOCKED, signals Temporal, and ACKs delivery."""

    def __init__(
        self,
        *,
        repo: ThreadkeepRepository,
        temporal_client: Client,
        settings: ThreadkeepSettings,
        worker_id: str | None = None,
    ) -> None:
        self._repo = repo
        self._client = temporal_client
        self._settings = settings
        self._worker_id = worker_id or f"{socket.gethostname()}-{uuid.uuid4().hex[:8]}"

    async def pump_once(self, *, batch_size: int = 20) -> int:
        """Claim one batch (committing lease before network I/O), signal Temporal, and ACK."""
        batch = await self._repo.claim_outbox_batch(
            worker_id=self._worker_id,
            batch_size=batch_size,
            lease_seconds=15,
        )
        delivered = 0
        for row in batch:
            try:
                await self._deliver_row(row)
                await self._repo.ack_outbox(row.outbox_id)
                OUTBOX_DELIVERED.labels(outcome="delivered").inc()
                delivered += 1
            except Exception as exc:
                new_status = await self._repo.fail_outbox(
                    row.outbox_id,
                    str(exc),
                    row.attempts,
                    row.max_attempts,
                )
                OUTBOX_DELIVERED.labels(outcome=new_status).inc()
        return delivered

    async def _deliver_row(self, row: ClaimedOutboxRow) -> None:
        init_state: dict[str, Any] = {
            "tenant_id": row.tenant_id,
            "thread_id": row.thread_id,
            "last_processed_seq": 0,
            "seen_event_ids": [],
            "pending_events": [],
            "continue_as_new_threshold": 50,
            "max_pending_events": 100,
            "model_task_queue": self._settings.model_task_queue,
            "privileged_tools_task_queue": self._settings.privileged_tools_task_queue,
        }
        await self._client.start_workflow(
            "ThreadWorkflow",
            init_state,
            id=row.workflow_id,
            task_queue=self._settings.workflow_task_queue,
            id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            id_reuse_policy=WorkflowIDReusePolicy.ALLOW_DUPLICATE,
            start_signal=row.signal_name,
            start_signal_args=[row.payload],
        )

    async def run_forever(
        self,
        *,
        poll_interval_seconds: float = 0.25,
        stop_event: asyncio.Event | None = None,
    ) -> None:
        shutdown = stop_event or asyncio.Event()
        while not shutdown.is_set():
            count = await self.pump_once()
            if count == 0:
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(shutdown.wait(), timeout=poll_interval_seconds)
