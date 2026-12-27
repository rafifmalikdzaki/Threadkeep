"""PostgreSQL outbox relay with instant LISTEN/NOTIFY wakeup and concurrent cross-thread dispatch."""

from __future__ import annotations

import asyncio
import contextlib
import socket
import uuid
from collections import defaultdict
from typing import Any

import psycopg
from temporalio.client import Client
from temporalio.common import WorkflowIDConflictPolicy, WorkflowIDReusePolicy

from threadkeep_adapters.config import ThreadkeepSettings
from threadkeep_adapters.db import to_psycopg_dsn
from threadkeep_adapters.repositories import ClaimedOutboxRow, ThreadkeepRepository
from threadkeep_adapters.telemetry import OUTBOX_DELIVERED, OUTBOX_LAG_SECONDS


class OutboxRelay:
    """Claims due SQL outbox rows with SKIP LOCKED, signals Temporal, and ACKs delivery.

    Uses PostgreSQL `LISTEN threadkeep_outbox` for sub-15 ms wakeup on commit,
    with a bounded fallback sweep for lease expiries and retry backoff windows.
    Rows within the same `workflow_id` are delivered strictly in ascending `thread_seq` order;
    distinct workflows are dispatched concurrently.
    """

    def __init__(
        self,
        *,
        repo: ThreadkeepRepository,
        temporal_client: Client,
        settings: ThreadkeepSettings,
        worker_id: str | None = None,
        max_concurrent_workflows: int = 16,
    ) -> None:
        self._repo = repo
        self._client = temporal_client
        self._settings = settings
        self._worker_id = worker_id or f"{socket.gethostname()}-{uuid.uuid4().hex[:8]}"
        self._max_concurrent = max_concurrent_workflows

    async def pump_once(self, *, batch_size: int = 64) -> int:
        """Claim one batch (committing lease before network I/O), signal Temporal, and ACK."""
        batch = await self._repo.claim_outbox_batch(
            worker_id=self._worker_id,
            batch_size=batch_size,
            lease_seconds=15,
        )
        if not batch:
            with contextlib.suppress(Exception):
                snap = await self._repo.get_runtime_metrics_snapshot()
                OUTBOX_LAG_SECONDS.set(snap["outbox_lag_seconds"])
            return 0

        # Preserve strict per-thread ordering while dispatching independent workflows concurrently
        by_workflow: dict[str, list[ClaimedOutboxRow]] = defaultdict(list)
        for row in batch:
            by_workflow[row.workflow_id].append(row)

        sem = asyncio.Semaphore(self._max_concurrent)

        async def _deliver_group(rows: list[ClaimedOutboxRow]) -> int:
            ordered = sorted(rows, key=lambda r: (r.thread_seq, r.outbox_id))
            count = 0
            async with sem:
                for row in ordered:
                    try:
                        await self._deliver_row(row)
                        await self._repo.ack_outbox(row.outbox_id)
                        OUTBOX_DELIVERED.labels(outcome="delivered").inc()
                        count += 1
                    except Exception as exc:
                        new_status = await self._repo.fail_outbox(
                            row.outbox_id,
                            str(exc),
                            row.attempts,
                            row.max_attempts,
                        )
                        OUTBOX_DELIVERED.labels(outcome=new_status).inc()
            return count

        results = await asyncio.gather(*(_deliver_group(rows) for rows in by_workflow.values()))
        with contextlib.suppress(Exception):
            snap = await self._repo.get_runtime_metrics_snapshot()
            OUTBOX_LAG_SECONDS.set(snap["outbox_lag_seconds"])
        return sum(results)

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

    async def _listen_loop(
        self,
        *,
        stop_event: asyncio.Event,
        wake_event: asyncio.Event,
    ) -> None:
        dsn = to_psycopg_dsn(self._settings.database_url)
        while not stop_event.is_set():
            conn: psycopg.AsyncConnection[Any] | None = None
            try:
                conn = await psycopg.AsyncConnection.connect(dsn, autocommit=True)
                await conn.execute("LISTEN threadkeep_outbox")
                # Trigger an immediate sweep after (re)connecting so no events committed during disconnect lag
                wake_event.set()
                while not stop_event.is_set():
                    gen = conn.notifies(timeout=1.0, stop_after=1)
                    async for _ in gen:
                        wake_event.set()
                        break
            except asyncio.CancelledError:
                raise
            except Exception:
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(stop_event.wait(), timeout=1.0)
            finally:
                if conn is not None:
                    with contextlib.suppress(Exception):
                        await conn.close()

    async def run_forever(
        self,
        *,
        poll_interval_seconds: float = 2.0,
        stop_event: asyncio.Event | None = None,
    ) -> None:
        shutdown = stop_event or asyncio.Event()
        wake_event = asyncio.Event()
        listener_task = asyncio.create_task(
            self._listen_loop(stop_event=shutdown, wake_event=wake_event)
        )
        try:
            while not shutdown.is_set():
                wake_event.clear()
                count = await self.pump_once()
                if count == 0 and not wake_event.is_set():
                    wait_wake = asyncio.create_task(wake_event.wait())
                    wait_stop = asyncio.create_task(shutdown.wait())
                    try:
                        await asyncio.wait(
                            {wait_wake, wait_stop},
                            timeout=poll_interval_seconds,
                            return_when=asyncio.FIRST_COMPLETED,
                        )
                    finally:
                        for task in (wait_wake, wait_stop):
                            if not task.done():
                                task.cancel()
                                with contextlib.suppress(asyncio.CancelledError):
                                    await task
        finally:
            listener_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await listener_task
