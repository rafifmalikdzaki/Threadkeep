"""Self-contained Experiment-Monitor acceptance scenario runner for scripts/demo."""

from __future__ import annotations

import asyncio
import contextlib
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from httpx import ASGITransport, AsyncClient
from rich.console import Console
from rich.table import Table
from temporalio.client import Client

from threadkeep_adapters import (
    Authenticator,
    Database,
    ProviderFaultConfig,
    ThreadkeepRepository,
    ThreadkeepSettings,
)
from threadkeep_api.app import create_app
from threadkeep_core import Principal
from threadkeep_relay.relay import OutboxRelay
from threadkeep_worker.main import serve_worker

console = Console()


async def _wait_status(
    client: AsyncClient, token: str, job_id: str, targets: set[str], timeout: float = 20.0
) -> dict[str, Any]:
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        r = await client.get(f"/v1/jobs/{job_id}", headers={"Authorization": f"Bearer {token}"})
        r.raise_for_status()
        data = r.json()
        if data["job"]["status"] in targets:
            return data
        await asyncio.sleep(0.2)
    raise TimeoutError(f"Timed out waiting for {targets}")


async def main() -> None:
    base = ThreadkeepSettings.from_env()
    run_tag = uuid.uuid4().hex[:8]
    settings = ThreadkeepSettings(
        env=base.env,
        auth_mode=base.auth_mode,
        local_dev_secret=base.local_dev_secret,
        database_url=base.database_url,
        database_admin_url=base.database_admin_url,
        temporal_target=base.temporal_target,
        temporal_namespace=base.temporal_namespace,
        workflow_task_queue=f"demo-wf-{run_tag}",
        model_task_queue=f"demo-model-{run_tag}",
        privileged_tools_task_queue=f"demo-tools-{run_tag}",
        artifact_dir=Path(".threadkeep-data/demo-artifacts"),
    )

    app = create_app(settings)
    auth = Authenticator(settings)
    tid = f"demo_tenant_{run_tag}"
    token = auth.mint_local_dev_token(Principal(tenant_id=tid, principal_id="research_engineer"))

    worker1_stop = asyncio.Event()
    worker1_task = asyncio.create_task(serve_worker(settings, stop_event=worker1_stop))

    relay_stop = asyncio.Event()
    db_relay = Database(settings.database_url)
    repo_relay = ThreadkeepRepository(db_relay)
    t_client = await Client.connect(settings.temporal_target, namespace=settings.temporal_namespace)
    relay = OutboxRelay(repo=repo_relay, temporal_client=t_client, settings=settings)
    relay_task = asyncio.create_task(
        relay.run_forever(poll_interval_seconds=0.1, stop_event=relay_stop)
    )

    worker2_stop = asyncio.Event()
    worker2_task: asyncio.Task[None] | None = None

    now_iso = datetime.now(UTC).isoformat()
    payload = {
        "runs": [
            {
                "run_id": "run_baseline_0792",
                "model_name": "classifier-baseline-v1",
                "role": "baseline",
                "dataset_revision": "ds-rev-2026-12",
                "macro_f1": "0.792",
                "artifact_digest": "sha256:baseline0792digest",
                "recorded_at": now_iso,
            },
            {
                "run_id": "run_candidate_0765",
                "model_name": "classifier-candidate-v2",
                "role": "candidate",
                "dataset_revision": "ds-rev-2026-12",
                "macro_f1": "0.765",
                "artifact_digest": "sha256:candidate0765digest",
                "recorded_at": now_iso,
            },
        ],
        "threshold": "0.020",
        "destination": "local-review",
    }

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://demo") as client:
            ikey = f"demo-submit-{run_tag}"
            console.print(
                "[bold cyan]1. Submitting experiment-monitor job (0.792 vs 0.765)...[/bold cyan]"
            )
            r_sub = await client.post(
                "/v1/jobs",
                headers={"Authorization": f"Bearer {token}", "Idempotency-Key": ikey},
                json={
                    "thread_id": "experiment-feed-1",
                    "objective": "Compare candidate vs baseline on ds-rev-2026-12 and draft report if macro-F1 drops >= 0.020",
                    "input_payload": payload,
                },
            )
            r_sub.raise_for_status()
            job_id = r_sub.json()["job_id"]

            waiting = await _wait_status(client, token, job_id, {"waiting_approval"})
            appr = waiting["approvals"][0]
            console.print(
                f"[bold yellow]2. Job {job_id} paused in waiting_approval[/bold yellow] "
                f"(approval={appr['approval_id']}, destination={appr['destination']})"
            )
            console.print(f"   Wake condition: {waiting['job']['wake_condition']}")

            console.print(
                "[bold magenta]3. Restarting Temporal worker while job waits for approval...[/bold magenta]"
            )
            worker1_stop.set()
            await worker1_task
            worker2_task = asyncio.create_task(
                serve_worker(
                    settings,
                    stop_event=worker2_stop,
                    faults=ProviderFaultConfig(drop_response_after_commit_once=True),
                )
            )

            console.print(
                "[bold green]4. Approving once (with simulated lost response AFTER inbox commit)...[/bold green]"
            )
            r_dec = await client.post(
                f"/v1/approvals/{appr['approval_id']}/decide",
                headers={"Authorization": f"Bearer {token}"},
                json={"decision": "approved", "expected_payload_digest": appr["payload_digest"]},
            )
            r_dec.raise_for_status()

            done = await _wait_status(client, token, job_id, {"completed"})
            receipt_id = done["operations"][0]["provider_receipt_id"]

            console.print("[bold cyan]5. Delivering duplicate submission event...[/bold cyan]")
            r_dup = await client.post(
                "/v1/jobs",
                headers={"Authorization": f"Bearer {token}", "Idempotency-Key": ikey},
                json={
                    "thread_id": "experiment-feed-1",
                    "objective": "Compare candidate vs baseline on ds-rev-2026-12 and draft report if macro-F1 drops >= 0.020",
                    "input_payload": payload,
                },
            )
            r_dup.raise_for_status()
            assert r_dup.json()["replayed"] is True

            r_inbox = await client.get(
                "/v1/mock-inbox",
                headers={"Authorization": f"Bearer {token}"},
                params={"destination": "local-review"},
            )
            r_inbox.raise_for_status()
            inbox_data = r_inbox.json()
            assert inbox_data["count"] == 1, f"Expected 1 inbox item, got {inbox_data['count']}"
            assert inbox_data["items"][0]["receipt_id"] == receipt_id
            assert inbox_data["items"][0]["payload"]["macro_f1_drop"] == "0.027"

            table = Table(title=f"Threadkeep Completed Timeline ({job_id})")
            table.add_column("Seq")
            table.add_column("Event")
            table.add_column("Summary")
            for ev in done["timeline"]:
                table.add_row(str(ev["seq"]), str(ev["event_type"]), str(ev["summary"]))
            console.print(table)
            console.print(
                f"[bold green]PASS:[/bold green] Inbox items=1, Original receipt={receipt_id}, "
                f"Computed Decimal drop=0.027, Status={done['job']['status']}"
            )
    finally:
        relay_stop.set()
        worker1_stop.set()
        worker2_stop.set()
        with contextlib.suppress(Exception):
            await relay_task
        if worker2_task is not None:
            with contextlib.suppress(Exception):
                await worker2_task
        await db_relay.close()
        await app.state.container.close()


if __name__ == "__main__":
    asyncio.run(main())
