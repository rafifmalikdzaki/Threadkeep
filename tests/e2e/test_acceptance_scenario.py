"""End-to-end acceptance tests against real PostgreSQL and real Temporal Server."""

from __future__ import annotations

import asyncio
import contextlib
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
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

NOW_ISO = datetime(2026, 12, 27, 10, 0, tzinfo=UTC).isoformat()


def _make_runs(
    baseline_f1: str | None,
    candidate_f1: str | None,
    *,
    baseline_rev: str = "dataset-rev-2026-12",
    candidate_rev: str = "dataset-rev-2026-12",
) -> list[dict[str, Any]]:
    return [
        {
            "run_id": "run_baseline_001",
            "model_name": "bert-base-baseline",
            "role": "baseline",
            "dataset_revision": baseline_rev,
            "macro_f1": baseline_f1,
            "artifact_digest": "sha256:aaa111bbb222",
            "recorded_at": NOW_ISO,
        },
        {
            "run_id": "run_candidate_002",
            "model_name": "bert-base-candidate",
            "role": "candidate",
            "dataset_revision": candidate_rev,
            "macro_f1": candidate_f1,
            "artifact_digest": "sha256:ccc333ddd444",
            "recorded_at": NOW_ISO,
        },
    ]


async def _wait_for_status(
    client: AsyncClient,
    token: str,
    job_id: str,
    target_statuses: set[str],
    *,
    timeout: float = 20.0,
) -> dict[str, Any]:
    deadline = asyncio.get_running_loop().time() + timeout
    last: dict[str, Any] = {}
    while asyncio.get_running_loop().time() < deadline:
        resp = await client.get(f"/v1/jobs/{job_id}", headers={"Authorization": f"Bearer {token}"})
        resp.raise_for_status()
        last = resp.json()
        if last["job"]["status"] in target_statuses:
            return last
        await asyncio.sleep(0.2)
    raise AssertionError(f"Timed out waiting for {target_statuses}; last state={last.get('job')}")


@pytest.mark.e2e
async def test_full_experiment_monitor_acceptance_scenario_with_restart_and_lost_response(
    tmp_path: Path,
) -> None:
    """Acceptance scenario:
    1. Feed baseline 0.792 and candidate 0.765 (0.027 drop >= 0.020)
    2. Job drafts immutable report with run IDs & digests and pauses in waiting_approval
    3. Restart worker while waiting
    4. Approve once; simulate lost response AFTER mock inbox commits
    5. Deliver duplicate event
    6. Assert: exactly 1 inbox item, original receipt preserved, completed timeline
    """
    base = ThreadkeepSettings.from_env()
    q_suffix = uuid.uuid4().hex[:8]
    settings = ThreadkeepSettings(
        env=base.env,
        auth_mode=base.auth_mode,
        local_dev_secret=base.local_dev_secret,
        database_url=base.database_url,
        database_admin_url=base.database_admin_url,
        temporal_target=base.temporal_target,
        temporal_namespace=base.temporal_namespace,
        workflow_task_queue=f"tk-wf-{q_suffix}",
        model_task_queue=f"tk-model-{q_suffix}",
        privileged_tools_task_queue=f"tk-tools-{q_suffix}",
        artifact_dir=tmp_path / "artifacts",
    )

    app = create_app(settings)
    auth = Authenticator(settings)
    tid = f"tenant_e2e_{q_suffix}"
    token = auth.mint_local_dev_token(Principal(tenant_id=tid, principal_id="researcher_1"))

    # Start worker 1 and relay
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

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            submit_ikey = f"submit-{q_suffix}"
            r_sub = await client.post(
                "/v1/jobs",
                headers={"Authorization": f"Bearer {token}", "Idempotency-Key": submit_ikey},
                json={
                    "thread_id": "exp-monitor-1",
                    "objective": "Watch experiment feed and report macro-F1 drop >= 0.020",
                    "input_payload": {
                        "runs": _make_runs("0.792", "0.765"),
                        "threshold": "0.020",
                        "destination": "local-review",
                    },
                },
            )
            assert r_sub.status_code == 202
            job_id = r_sub.json()["job_id"]

            # Wait until paused for approval
            waiting = await _wait_for_status(client, token, job_id, {"waiting_approval"})
            assert waiting["job"]["wake_condition"]
            assert len(waiting["approvals"]) == 1
            approval = waiting["approvals"][0]
            assert approval["destination"] == "local-review"
            assert "0.027" in approval["redacted_preview"]
            assert "run_baseline_001" in approval["redacted_preview"]
            assert "sha256:aaa111bbb222" in approval["redacted_preview"]

            # RESTART WORKER while waiting for approval!
            worker1_stop.set()
            await worker1_task

            # Start worker 2 with fault injection: drop response AFTER mock inbox commits!
            faults = ProviderFaultConfig(drop_response_after_commit_once=True)
            worker2_task = asyncio.create_task(
                serve_worker(settings, stop_event=worker2_stop, faults=faults)
            )

            # Approve once
            r_appr = await client.post(
                f"/v1/approvals/{approval['approval_id']}/decide",
                headers={"Authorization": f"Bearer {token}"},
                json={
                    "decision": "approved",
                    "expected_payload_digest": approval["payload_digest"],
                    "note": "Verified drop, please post.",
                },
            )
            assert r_appr.status_code == 200
            assert r_appr.json()["status"] == "approved"

            # Wait for completion (recovers original receipt after simulated lost response!)
            done = await _wait_for_status(client, token, job_id, {"completed"})
            assert len(done["operations"]) == 1
            op = done["operations"][0]
            assert op["status"] == "confirmed"
            original_receipt = op["provider_receipt_id"]
            assert original_receipt and original_receipt.startswith("rcpt_")

            # Deliver duplicate submission event -> returns same job, never creates a 2nd inbox item
            r_dup = await client.post(
                "/v1/jobs",
                headers={"Authorization": f"Bearer {token}", "Idempotency-Key": submit_ikey},
                json={
                    "thread_id": "exp-monitor-1",
                    "objective": "Watch experiment feed and report macro-F1 drop >= 0.020",
                    "input_payload": {
                        "runs": _make_runs("0.792", "0.765"),
                        "threshold": "0.020",
                        "destination": "local-review",
                    },
                },
            )
            assert r_dup.status_code == 202
            assert r_dup.json()["replayed"] is True

            # Verify exactly ONE mock inbox item with the original receipt
            r_inbox = await client.get(
                "/v1/mock-inbox",
                headers={"Authorization": f"Bearer {token}"},
                params={"destination": "local-review"},
            )
            assert r_inbox.status_code == 200
            inbox_data = r_inbox.json()
            assert inbox_data["count"] == 1
            assert inbox_data["items"][0]["receipt_id"] == original_receipt
            assert inbox_data["items"][0]["payload"]["macro_f1_drop"] == "0.027"

            # Verify SSE resumable timeline endpoint works with Last-Event-ID
            r_sse = await client.get(
                f"/v1/jobs/{job_id}/events?once=true",
                headers={"Authorization": f"Bearer {token}", "Last-Event-ID": "0"},
            )
            assert r_sse.status_code == 200
            assert "job_completed" in r_sse.text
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


@pytest.mark.e2e
async def test_edge_cases_019_020_mismatch_missing_and_non_idempotent_reconcile(
    tmp_path: Path,
) -> None:
    """Verify 0.019 drop, exact 0.020 drop, dataset mismatch, missing metric, and non-idempotent reconciliation."""
    base = ThreadkeepSettings.from_env()
    q_suffix = uuid.uuid4().hex[:8]
    settings = ThreadkeepSettings(
        env=base.env,
        auth_mode=base.auth_mode,
        local_dev_secret=base.local_dev_secret,
        database_url=base.database_url,
        database_admin_url=base.database_admin_url,
        temporal_target=base.temporal_target,
        temporal_namespace=base.temporal_namespace,
        workflow_task_queue=f"tk-wf-edge-{q_suffix}",
        model_task_queue=f"tk-model-edge-{q_suffix}",
        privileged_tools_task_queue=f"tk-tools-edge-{q_suffix}",
        artifact_dir=tmp_path / "artifacts",
    )

    app = create_app(settings)
    auth = Authenticator(settings)
    tid = f"tenant_edge_{q_suffix}"
    token = auth.mint_local_dev_token(
        Principal(tenant_id=tid, principal_id="admin_1", roles=("admin", "operator"))
    )

    faults = ProviderFaultConfig(drop_response_after_commit_once=True)
    worker_stop = asyncio.Event()
    worker_task = asyncio.create_task(serve_worker(settings, stop_event=worker_stop, faults=faults))

    relay_stop = asyncio.Event()
    db_relay = Database(settings.database_url)
    repo_relay = ThreadkeepRepository(db_relay)
    t_client = await Client.connect(settings.temporal_target, namespace=settings.temporal_namespace)
    relay = OutboxRelay(repo=repo_relay, temporal_client=t_client, settings=settings)
    relay_task = asyncio.create_task(
        relay.run_forever(poll_interval_seconds=0.1, stop_event=relay_stop)
    )

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # 1. 0.019 drop -> completes with 0 approvals, 0 inbox posts
            r_019 = await client.post(
                "/v1/jobs",
                headers={
                    "Authorization": f"Bearer {token}",
                    "Idempotency-Key": f"ik-019-{q_suffix}",
                },
                json={
                    "thread_id": "th-019",
                    "objective": "Check 0.019 drop",
                    "input_payload": {"runs": _make_runs("0.792", "0.773"), "threshold": "0.020"},
                },
            )
            st_019 = await _wait_for_status(client, token, r_019.json()["job_id"], {"completed"})
            assert st_019["approvals"] == []

            # 2. Mismatched datasets -> fails cleanly with DATASET_MISMATCH
            r_mis = await client.post(
                "/v1/jobs",
                headers={
                    "Authorization": f"Bearer {token}",
                    "Idempotency-Key": f"ik-mis-{q_suffix}",
                },
                json={
                    "thread_id": "th-mis",
                    "objective": "Check mismatched dataset",
                    "input_payload": {
                        "runs": _make_runs(
                            "0.792", "0.740", baseline_rev="ds-v1", candidate_rev="ds-v2"
                        ),
                        "threshold": "0.020",
                    },
                },
            )
            st_mis = await _wait_for_status(client, token, r_mis.json()["job_id"], {"failed"})
            assert st_mis["approvals"] == []

            # 3. Missing metric -> pauses in waiting_user (never invents measurement)
            r_miss = await client.post(
                "/v1/jobs",
                headers={
                    "Authorization": f"Bearer {token}",
                    "Idempotency-Key": f"ik-miss-{q_suffix}",
                },
                json={
                    "thread_id": "th-miss",
                    "objective": "Check missing metric",
                    "input_payload": {"runs": _make_runs("0.792", None), "threshold": "0.020"},
                },
            )
            st_miss = await _wait_for_status(
                client, token, r_miss.json()["job_id"], {"waiting_user"}
            )
            assert "macro_f1" in (st_miss["job"]["wake_condition"] or "")

            # 4. Exact 0.020 drop with NON-IDEMPOTENT provider + lost response -> enters reconciling!
            r_020 = await client.post(
                "/v1/jobs",
                headers={
                    "Authorization": f"Bearer {token}",
                    "Idempotency-Key": f"ik-020-{q_suffix}",
                },
                json={
                    "thread_id": "th-020",
                    "objective": "Check exact 0.020 drop on non-idempotent provider",
                    "input_payload": {
                        "runs": _make_runs("0.792", "0.772"),
                        "threshold": "0.020",
                        "destination": "local-review",
                        "provider_mode": "non_idempotent",
                    },
                },
            )
            st_020_wait = await _wait_for_status(
                client, token, r_020.json()["job_id"], {"waiting_approval"}
            )
            appr_id = st_020_wait["approvals"][0]["approval_id"]
            await client.post(
                f"/v1/approvals/{appr_id}/decide",
                headers={"Authorization": f"Bearer {token}"},
                json={"decision": "approved"},
            )
            st_020_rec = await _wait_for_status(
                client, token, r_020.json()["job_id"], {"reconciling"}
            )
            op_id = st_020_rec["operations"][0]["operation_id"]
            assert st_020_rec["operations"][0]["status"] == "unknown"

            # Restricted operator reconciliation marks operation confirmed without blind resend
            log = await client.get("/v1/mock-inbox", headers={"Authorization": f"Bearer {token}"})
            receipt = log.json()["items"][0]["receipt_id"]
            r_rec = await client.post(
                f"/v1/operations/{op_id}/reconcile",
                headers={"Authorization": f"Bearer {token}"},
                json={
                    "status": "confirmed",
                    "provider_receipt_id": receipt,
                    "note": "Verified in provider logs",
                },
            )
            assert r_rec.status_code == 200
            assert r_rec.json()["status"] == "confirmed"
    finally:
        relay_stop.set()
        worker_stop.set()
        with contextlib.suppress(Exception):
            await relay_task
        with contextlib.suppress(Exception):
            await worker_task
        await db_relay.close()
        await app.state.container.close()
