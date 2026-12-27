"""Temporal workflow replay, time-skipping, and Continue-As-New mid-rotation signal tests."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any

import pytest
from temporalio import activity
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Replayer, Worker

from threadkeep_worker.workflows import ThreadWorkflow, ThreadWorkflowState


@pytest.mark.replay
async def test_recorded_history_replay_and_continue_as_new_with_signals() -> None:
    """Uses Temporal time-skipping test server (no live providers) to verify:
    1. Continue-As-New rotates cleanly while draining concurrent signals without loss
    2. Recorded workflow history replays deterministically via Temporal Replayer
    """
    completed_jobs: list[str] = []

    @activity.defn(name="commit_transition")
    async def mock_commit(args: dict[str, Any]) -> dict[str, Any]:
        if args["event"] == "complete":
            completed_jobs.append(str(args["job_id"]))
        return {"status": "ok", "revision": 1}

    @activity.defn(name="prepare_experiment_evidence")
    async def mock_prepare(args: dict[str, Any]) -> dict[str, Any]:
        return {
            "comparison": {
                "comparable": True,
                "should_report": False,
                "macro_f1_drop": "0.010",
                "reason": "Below threshold",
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
        return {
            "decision": {
                "kind": "complete",
                "summary": f"Completed {args['job_id']}",
                "evidence_refs": ["comparison"],
                "unresolved_items": [],
                "reason": "Done",
            },
            "model_version": "fixture-replay-v1",
            "compacted": False,
        }

    @activity.defn(name="consolidate_memory")
    async def mock_consolidate(args: dict[str, Any]) -> dict[str, Any]:
        _ = args
        return {"memory_id": "mem_mock"}

    async with await WorkflowEnvironment.start_time_skipping() as env:
        wf_queue = "replay-wf-q"
        async with Worker(
            env.client,
            task_queue=wf_queue,
            workflows=[ThreadWorkflow],
            activities=[mock_commit, mock_prepare, mock_decide, mock_consolidate],
        ):
            handle = await env.client.start_workflow(
                ThreadWorkflow.run,
                ThreadWorkflowState(
                    tenant_id="t_replay",
                    thread_id="th_replay",
                    continue_as_new_threshold=2,  # Force Continue-As-New after 2 events
                    model_task_queue=wf_queue,
                    privileged_tools_task_queue=wf_queue,
                ),
                id="thread:t_replay:th_replay",
                task_queue=wf_queue,
            )

            # Send 4 sequential signals (forces Continue-As-New between event 2 and 3, plus a duplicate!)
            for seq in (1, 2, 2, 3, 4):
                await handle.signal(
                    ThreadWorkflow.on_thread_event,
                    {
                        "event_id": f"evt_seq_{seq}",
                        "tenant_id": "t_replay",
                        "thread_id": "th_replay",
                        "job_id": f"job_{seq}",
                        "thread_seq": seq,
                        "event_type": "job_submitted",
                        "input_payload": {},
                    },
                )

            # Wait for all 4 distinct jobs to finish across Continue-As-New rotation
            for _ in range(50):
                if len(completed_jobs) == 4:
                    break
                await asyncio.sleep(0.05)

            assert completed_jobs == ["job_1", "job_2", "job_3", "job_4"]

            # Advance time past 24h idle timeout using Temporal time skipping so workflow closes cleanly
            await env.sleep(timedelta(hours=25))
            result = await handle.result()
            assert result["last_processed_seq"] == 4

            # Fetch recorded history and replay through Temporal Replayer (zero live calls)
            history = await handle.fetch_history()
            replayer = Replayer(workflows=[ThreadWorkflow])
            await replayer.replay_workflow(history)
