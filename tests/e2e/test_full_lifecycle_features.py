"""E2E tests for complete lifecycle: waiting_user resume, reconcile wake, retry, signed artifacts, readyz, schedules, budget, and sleep_until."""

from __future__ import annotations

import asyncio
import contextlib
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from temporalio import activity
from temporalio.client import Client
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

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
from threadkeep_worker.workflows import ThreadWorkflow, ThreadWorkflowState

NOW_ISO = datetime(2026, 12, 27, 10, 0, tzinfo=UTC).isoformat()


def _runs(baseline_f1: str | None, candidate_f1: str | None) -> list[dict[str, Any]]:
    return [
        {
            "run_id": "run_b_lc",
            "model_name": "base",
            "role": "baseline",
            "dataset_revision": "ds-lc-v1",
            "macro_f1": baseline_f1,
            "artifact_digest": "sha256:base_lc",
            "recorded_at": NOW_ISO,
        },
        {
            "run_id": "run_c_lc",
            "model_name": "cand",
            "role": "candidate",
            "dataset_revision": "ds-lc-v1",
            "macro_f1": candidate_f1,
            "artifact_digest": "sha256:cand_lc",
            "recorded_at": NOW_ISO,
        },
    ]


async def _wait_for_status(
    client: AsyncClient, token: str, job_id: str, targets: set[str], timeout: float = 25.0
) -> dict[str, Any]:
    deadline = asyncio.get_running_loop().time() + timeout
    last: dict[str, Any] = {}
    while asyncio.get_running_loop().time() < deadline:
        resp = await client.get(f"/v1/jobs/{job_id}", headers={"Authorization": f"Bearer {token}"})
        resp.raise_for_status()
        last = resp.json()
        if last["job"]["status"] in targets:
            return last
        await asyncio.sleep(0.15)
    raise AssertionError(f"Timed out waiting for {targets}; last={last.get('job')}")


@pytest.mark.e2e
async def test_full_lifecycle_user_input_resume_reconcile_retry_and_signed_artifacts(
    tmp_path: Path,
) -> None:
    base = ThreadkeepSettings.from_env()
    tag = uuid.uuid4().hex[:8]
    settings = ThreadkeepSettings(
        env=base.env,
        auth_mode=base.auth_mode,
        local_dev_secret=base.local_dev_secret,
        database_url=base.database_url,
        database_admin_url=base.database_admin_url,
        temporal_target=base.temporal_target,
        temporal_namespace=base.temporal_namespace,
        workflow_task_queue=f"lc-wf-{tag}",
        model_task_queue=f"lc-model-{tag}",
        privileged_tools_task_queue=f"lc-tools-{tag}",
        artifact_dir=tmp_path / "artifacts",
    )

    app = create_app(settings)
    auth = Authenticator(settings)
    tid = f"tenant_lc_{tag}"
    token = auth.mint_local_dev_token(
        Principal(tenant_id=tid, principal_id="lead_eng", roles=("admin", "operator"))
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
        relay.run_forever(poll_interval_seconds=2.0, stop_event=relay_stop)
    )

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # 1. /readyz, /metrics, /v1/budgets/summary, /v1/schedules CRUD
            r_ready = await client.get("/readyz")
            assert r_ready.status_code == 200
            assert r_ready.json()["status"] == "ready"

            r_sched = await client.post(
                "/v1/schedules",
                headers={"Authorization": f"Bearer {token}"},
                json={
                    "thread_id": f"sched-th-{tag}",
                    "cron_expression": "0 9 * * *",
                    "timezone": "UTC",
                    "objective": "Nightly watch",
                },
            )
            assert r_sched.status_code == 201
            sched_id = r_sched.json()["schedule_id"]
            r_slist = await client.get(
                "/v1/schedules", headers={"Authorization": f"Bearer {token}"}
            )
            assert any(s["schedule_id"] == sched_id for s in r_slist.json()["items"])
            r_sdel = await client.delete(
                f"/v1/schedules/{sched_id}", headers={"Authorization": f"Bearer {token}"}
            )
            assert r_sdel.status_code == 200

            # 2. Submit missing-metric job -> waiting_user -> supply macro_f1 via /input -> resumes to waiting_approval!
            r_miss = await client.post(
                "/v1/jobs",
                headers={"Authorization": f"Bearer {token}", "Idempotency-Key": f"lc-miss-{tag}"},
                json={
                    "thread_id": f"th-miss-{tag}",
                    "objective": "Compare runs and alert on drop >= 0.020",
                    "input_payload": {
                        "runs": _runs("0.792", None),
                        "threshold": "0.020",
                        "destination": "local-review",
                        "provider_mode": "non_idempotent",
                    },
                },
            )
            assert r_miss.status_code == 202
            job_id = r_miss.json()["job_id"]

            waiting_user = await _wait_for_status(client, token, job_id, {"waiting_user"})
            assert "macro_f1" in (waiting_user["job"]["wake_condition"] or "")

            first_link = waiting_user["artifact_links"][0]
            original = await client.get(
                first_link["signed_url"], headers={"Authorization": f"Bearer {token}"}
            )
            assert original.json()["error_code"] == "MISSING_METRIC"
            r_in = await client.post(
                f"/v1/jobs/{job_id}/input",
                headers={"Authorization": f"Bearer {token}", "Idempotency-Key": f"lc-in-{tag}"},
                json={"message": "Candidate scored 0.765", "data": {"macro_f1": "0.765"}},
            )
            assert r_in.status_code == 202

            waiting_appr = await _wait_for_status(client, token, job_id, {"waiting_approval"})
            assert len(waiting_appr["approvals"]) == 1
            assert len(waiting_appr["artifact_links"]) >= 1

            # 3. Signed artifact endpoint returns 200 with digest, 403 when signature tampered
            assert first_link["artifact_id"] != waiting_appr["comparison_ref"]
            earlier = await client.get(
                first_link["signed_url"], headers={"Authorization": f"Bearer {token}"}
            )
            assert earlier.content == original.content
            signed_url = next(
                item["signed_url"]
                for item in waiting_appr["artifact_links"]
                if item["artifact_id"] == waiting_appr["comparison_ref"]
            )
            r_art = await client.get(signed_url, headers={"Authorization": f"Bearer {token}"})
            assert r_art.status_code == 200
            assert r_art.json()["macro_f1_drop"] == "0.027"
            assert r_art.headers.get("X-Content-SHA256", "").startswith("sha256:")

            bad_url = signed_url.rsplit("sig=", 1)[0] + "sig=tampered"
            r_bad = await client.get(bad_url, headers={"Authorization": f"Bearer {token}"})
            assert r_bad.status_code == 403

            # 4. Approve -> non-idempotent lost response -> reconciling -> reconcile wakes workflow -> COMPLETED!
            appr = waiting_appr["approvals"][0]
            r_dec = await client.post(
                f"/v1/approvals/{appr['approval_id']}/decide",
                headers={"Authorization": f"Bearer {token}"},
                json={"decision": "approved", "expected_payload_digest": appr["payload_digest"]},
            )
            assert r_dec.status_code == 200

            rec_wait = await _wait_for_status(client, token, job_id, {"reconciling"})
            op_id = rec_wait["operations"][0]["operation_id"]

            log = await client.get("/v1/mock-inbox", headers={"Authorization": f"Bearer {token}"})
            receipt = log.json()["items"][0]["receipt_id"]
            for invalid in [
                {"status": "confirmed", "provider_receipt_id": "unrelated"},
                {"status": "confirmed"},
                {"status": "failed"},
                {"status": "authorized"},
            ]:
                refused = await client.post(
                    f"/v1/operations/{op_id}/reconcile",
                    headers={"Authorization": f"Bearer {token}"},
                    json={**invalid, "note": "Incorrect or conflicting evidence"},
                )
                assert refused.status_code == 409
            r_rec = await client.post(
                f"/v1/operations/{op_id}/reconcile",
                headers={"Authorization": f"Bearer {token}"},
                json={
                    "status": "confirmed",
                    "provider_receipt_id": receipt,
                    "note": "Verified in provider log",
                },
            )
            assert r_rec.status_code == 200
            duplicate = await client.post(
                f"/v1/operations/{op_id}/reconcile",
                headers={"Authorization": f"Bearer {token}"},
                json={"status": "confirmed", "provider_receipt_id": receipt, "note": "Duplicate"},
            )
            assert duplicate.status_code == 409

            completed = await _wait_for_status(client, token, job_id, {"completed"})
            assert completed["usage_summary"]["decision_count"] >= 2
            async with db_relay.tenant_tx(tid) as conn:
                wakes = (
                    (
                        await conn.execute(
                            text("""
                    SELECT i.event_type FROM inbox_events i JOIN outbox_events o
                    USING (tenant_id, event_id, job_id, thread_seq)
                    WHERE i.tenant_id = :tid AND i.job_id = :jid
                      AND i.event_type IN ('approval_approved', 'operation_reconciled')
                      AND i.payload = o.payload ORDER BY i.thread_seq
                """),
                            {"tid": tid, "jid": job_id},
                        )
                    )
                    .scalars()
                    .all()
                )
                assert wakes == ["approval_approved", "operation_reconciled"]

            # 5. Retry terminal job with reuse_confirmed -> linked retry inherits confirmed receipt!
            r_retry = await client.post(
                f"/v1/jobs/{job_id}/retry",
                headers={"Authorization": f"Bearer {token}", "Idempotency-Key": f"lc-retry-{tag}"},
                json={"effect_reuse_policy": "reuse_confirmed"},
            )
            assert r_retry.status_code == 202
            retry_job_id = r_retry.json()["job_id"]
            assert r_retry.json()["parent_job_id"] == job_id

            retry_done = await _wait_for_status(client, token, retry_job_id, {"completed"})
            assert any(
                o["status"] == "confirmed" and o["provider_receipt_id"] == receipt
                for o in retry_done["operations"]
            )

            # 6. Budget summary & quarantined outbox endpoints
            r_bud = await client.get(
                "/v1/budgets/summary", headers={"Authorization": f"Bearer {token}"}
            )
            assert r_bud.status_code == 200
            assert r_bud.json()["decision_count"] >= 2

            r_q = await client.get(
                "/v1/outbox/quarantined", headers={"Authorization": f"Bearer {token}"}
            )
            assert r_q.status_code == 200
            assert r_q.json()["count"] == 0

            r_metrics = await client.get("/metrics")
            assert r_metrics.status_code == 200
            assert "threadkeep_outbox_lag_seconds" in r_metrics.text
            assert "threadkeep_approvals_pending" in r_metrics.text

            # A stale review tab must lose authorization as soon as cancellation commits.
            headers = {"Authorization": f"Bearer {token}"}
            review = await client.post(
                "/v1/jobs",
                headers={**headers, "Idempotency-Key": f"lc-cancel-{tag}"},
                json={
                    "thread_id": f"th-review-{tag}",
                    "objective": "Review before posting",
                    "input_payload": {"runs": _runs("0.792", "0.765")},
                },
            )
            review_id = review.json()["job_id"]
            pending = await _wait_for_status(client, token, review_id, {"waiting_approval"})
            decide_url = f"/v1/approvals/{pending['approvals'][0]['approval_id']}/decide"
            invalid = await client.post(decide_url, headers=headers, json={"decision": "pending"})
            assert invalid.status_code == 422
            cancel = await client.post(
                f"/v1/jobs/{review_id}/cancel",
                headers={**headers, "Idempotency-Key": f"cancel-{tag}"},
            )
            assert cancel.status_code == 202
            cancelled = await _wait_for_status(client, token, review_id, {"cancelled"})
            assert cancelled["approvals"][0]["status"] == "expired"
            assert cancelled["operations"][0]["status"] == "rejected"
            stale = await client.post(decide_url, headers=headers, json={"decision": "approved"})
            assert stale.status_code == 409
    finally:
        relay_stop.set()
        worker_stop.set()
        with contextlib.suppress(Exception):
            await relay_task
        with contextlib.suppress(Exception):
            await worker_task
        await db_relay.close()
        await app.state.container.close()


@pytest.mark.replay
async def test_sleep_until_durable_timer_via_time_skipping() -> None:
    events_seen: list[str] = []

    @activity.defn(name="commit_transition")
    async def mock_commit(args: dict[str, Any]) -> dict[str, Any]:
        events_seen.append(str(args["event"]))
        return {"status": "ok", "revision": 1}

    @activity.defn(name="prepare_experiment_evidence")
    async def mock_prepare(args: dict[str, Any]) -> dict[str, Any]:
        return {
            "comparison": {
                "comparable": True,
                "should_report": False,
                "macro_f1_drop": "0.010",
                "reason": "Safe",
                "error_code": None,
            },
            "comparison_ref": f"comp_{args['job_id']}",
            "comparison_digest": "sha256:mock",
            "draft_ref": None,
            "draft_digest": None,
            "destination": "local-review",
        }

    @activity.defn(name="decide_step")
    async def mock_decide(args: dict[str, Any]) -> dict[str, Any]:
        _ = args
        return {
            "decision": {
                "kind": "complete",
                "summary": "Done after sleep",
                "evidence_refs": ["comparison"],
                "unresolved_items": [],
                "reason": "ok",
            },
            "model_version": "fixture",
            "compacted": False,
        }

    @activity.defn(name="consolidate_memory")
    async def mock_consolidate(args: dict[str, Any]) -> dict[str, Any]:
        _ = args
        return {"memory_id": "mem_1"}

    async with await WorkflowEnvironment.start_time_skipping() as env:
        wf_queue = "sleep-wf-q"
        async with Worker(
            env.client,
            task_queue=wf_queue,
            workflows=[ThreadWorkflow],
            activities=[mock_commit, mock_prepare, mock_decide, mock_consolidate],
        ):
            wake_time = (datetime.now(UTC) + timedelta(hours=6)).isoformat()
            handle = await env.client.start_workflow(
                ThreadWorkflow.run,
                ThreadWorkflowState(
                    tenant_id="t_sleep",
                    thread_id="th_sleep",
                    model_task_queue=wf_queue,
                    privileged_tools_task_queue=wf_queue,
                ),
                id="thread:t_sleep:th_sleep",
                task_queue=wf_queue,
            )
            await handle.signal(
                ThreadWorkflow.on_thread_event,
                {
                    "event_id": "evt_sleep_1",
                    "tenant_id": "t_sleep",
                    "thread_id": "th_sleep",
                    "job_id": "job_sleep_1",
                    "thread_seq": 1,
                    "event_type": "job_submitted",
                    "input_payload": {"sleep_until": wake_time},
                },
            )
            # Time-skip past 6h sleep timer cleanly
            for _ in range(40):
                if "complete" in events_seen:
                    break
                await env.sleep(timedelta(hours=1))
            assert "enter_sleep" in events_seen
            assert "timer_fired" in events_seen
            assert "complete" in events_seen
