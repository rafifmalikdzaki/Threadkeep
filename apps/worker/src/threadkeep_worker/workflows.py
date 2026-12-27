"""Deterministic Temporal ThreadWorkflow with sequential jobs, gap handling, and Continue-As-New."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from temporalio import workflow
from temporalio.common import RetryPolicy


@dataclass
class ThreadWorkflowState:
    tenant_id: str
    thread_id: str
    last_processed_seq: int = 0
    seen_event_ids: list[str] = field(default_factory=list)
    pending_events: list[dict[str, Any]] = field(default_factory=list)
    continue_as_new_threshold: int = 50
    max_pending_events: int = 100
    model_task_queue: str = "threadkeep-model"
    privileged_tools_task_queue: str = "threadkeep-privileged-tools"


@workflow.defn(name="ThreadWorkflow")
class ThreadWorkflow:
    """Single durable workflow per (tenant_id, thread_id).

    - Deduplicates incoming signals by `event_id`
    - Preserves per-thread ordering via `thread_seq` with explicit gap handling
    - Executes jobs sequentially without occupying worker slots during durable waits
    - Rotates history via Continue-As-New at safe boundaries after draining handlers
    """

    def __init__(self) -> None:
        self._seen_event_ids: set[str] = set()
        self._pending_by_seq: dict[int, dict[str, Any]] = {}
        self._last_processed_seq: int = 0
        self._max_pending: int = 100
        self._events_handled_this_run: int = 0
        self._cancelled_jobs: set[str] = set()
        self._approval_decisions: dict[str, dict[str, Any]] = {}
        self._user_inputs: dict[str, list[dict[str, Any]]] = {}

    @workflow.signal(name="thread_event")
    async def on_thread_event(self, event: dict[str, Any]) -> None:
        event_id = str(event.get("event_id", ""))
        if not event_id or event_id in self._seen_event_ids:
            return
        self._seen_event_ids.add(event_id)

        event_type = str(event.get("event_type", ""))
        job_id = str(event.get("job_id", ""))
        seq = int(event.get("thread_seq", 0))

        # Immediate wake signals for an active waiting job
        if event_type in {"approval_approved", "approval_denied"}:
            self._approval_decisions[job_id] = event
            self._last_processed_seq = max(self._last_processed_seq, seq)
            return
        if event_type == "job_cancelled":
            self._cancelled_jobs.add(job_id)
            self._last_processed_seq = max(self._last_processed_seq, seq)
            return
        if event_type == "user_input":
            self._user_inputs.setdefault(job_id, []).append(event)
            self._last_processed_seq = max(self._last_processed_seq, seq)
            return

        if seq <= self._last_processed_seq and seq > 0:
            return
        if len(self._pending_by_seq) < self._max_pending:
            self._pending_by_seq[seq] = event

    @workflow.query(name="status")
    def query_status(self) -> dict[str, Any]:
        return {
            "last_processed_seq": self._last_processed_seq,
            "pending_count": len(self._pending_by_seq),
            "events_handled_this_run": self._events_handled_this_run,
        }

    @workflow.run
    async def run(self, state: ThreadWorkflowState) -> dict[str, Any]:
        self._last_processed_seq = state.last_processed_seq
        self._seen_event_ids = set(state.seen_event_ids[-500:])
        self._max_pending = state.max_pending_events
        for evt in state.pending_events:
            seq = int(evt.get("thread_seq", 0))
            self._pending_by_seq[seq] = evt

        run_id = workflow.info().run_id
        bounded_retry = RetryPolicy(
            initial_interval=timedelta(seconds=1),
            maximum_interval=timedelta(seconds=10),
            maximum_attempts=3,
        )

        while True:
            # Wait until a pending event arrives or idle timeout expires
            if not self._pending_by_seq:
                try:
                    await workflow.wait_condition(
                        lambda: bool(self._pending_by_seq),
                        timeout=timedelta(hours=24),
                    )
                except TimeoutError:
                    # Drain handlers before cleanly exiting idle workflow
                    await workflow.wait_condition(workflow.all_handlers_finished)
                    if not self._pending_by_seq:
                        return {
                            "tenant_id": state.tenant_id,
                            "thread_id": state.thread_id,
                            "last_processed_seq": self._last_processed_seq,
                        }

            # Explicit sequence gap handling: if next expected seq is missing, wait briefly for gap fill
            next_expected = self._last_processed_seq + 1
            if next_expected not in self._pending_by_seq and self._pending_by_seq:
                min_seq = min(self._pending_by_seq)
                if min_seq > next_expected:

                    def _gap_filled(target_seq: int = next_expected) -> bool:
                        return target_seq in self._pending_by_seq

                    try:
                        await workflow.wait_condition(
                            _gap_filled,
                            timeout=timedelta(seconds=2),
                        )
                    except TimeoutError:
                        # Advance explicitly over missing gap rather than deadlocking forever
                        next_expected = min(self._pending_by_seq)

            seq_to_process = (
                next_expected
                if next_expected in self._pending_by_seq
                else min(self._pending_by_seq)
            )
            event = self._pending_by_seq.pop(seq_to_process)
            self._last_processed_seq = max(self._last_processed_seq, seq_to_process)
            self._events_handled_this_run += 1

            if event.get("event_type") == "job_submitted":
                await self._execute_job(
                    event=event,
                    run_id=run_id,
                    model_queue=state.model_task_queue,
                    tools_queue=state.privileged_tools_task_queue,
                    retry_policy=bounded_retry,
                )

            # Safe Continue-As-New rotation boundary
            should_rotate = (
                self._events_handled_this_run >= state.continue_as_new_threshold
                or workflow.info().is_continue_as_new_suggested()
            )
            if should_rotate:
                await workflow.wait_condition(workflow.all_handlers_finished)
                carried_pending = [self._pending_by_seq[k] for k in sorted(self._pending_by_seq)]
                workflow.continue_as_new(
                    ThreadWorkflowState(
                        tenant_id=state.tenant_id,
                        thread_id=state.thread_id,
                        last_processed_seq=self._last_processed_seq,
                        seen_event_ids=list(self._seen_event_ids)[-500:],
                        pending_events=carried_pending,
                        continue_as_new_threshold=state.continue_as_new_threshold,
                        max_pending_events=state.max_pending_events,
                        model_task_queue=state.model_task_queue,
                        privileged_tools_task_queue=state.privileged_tools_task_queue,
                    )
                )

    async def _execute_job(
        self,
        *,
        event: dict[str, Any],
        run_id: str,
        model_queue: str,
        tools_queue: str,
        retry_policy: RetryPolicy,
    ) -> None:
        tenant_id = str(event["tenant_id"])
        thread_id = str(event["thread_id"])
        job_id = str(event["job_id"])
        principal_id = str(event.get("principal_id", "system"))
        input_payload = dict(event.get("input_payload", {}))
        provider_mode = str(input_payload.get("provider_mode", "idempotent"))

        # 1. Start job (queued -> running)
        await workflow.execute_activity(
            "commit_transition",
            {
                "tenant_id": tenant_id,
                "job_id": job_id,
                "transition_id": f"{job_id}:start",
                "event": "start",
                "summary": "Workflow started executing job.",
                "temporal_run_id": run_id,
                "completed_step": "job_started",
            },
            start_to_close_timeout=timedelta(seconds=30),
            retry_policy=retry_policy,
        )

        # 2. Deterministic Decimal experiment comparison & immutable draft snapshot
        prep = await workflow.execute_activity(
            "prepare_experiment_evidence",
            {
                "tenant_id": tenant_id,
                "job_id": job_id,
                "input_payload": input_payload,
            },
            start_to_close_timeout=timedelta(seconds=30),
            retry_policy=retry_policy,
        )
        comp = prep["comparison"]
        evidence_summary: dict[str, Any] = {
            "comparison": (
                f"comparable={comp['comparable']} should_report={comp['should_report']} "
                f"drop={comp.get('macro_f1_drop')} error_code={comp.get('error_code')} "
                f"reason={comp['reason']}"
            ),
            "destination": f"destination={prep['destination']}",
        }
        if prep.get("draft_ref"):
            evidence_summary["draft"] = (
                f"draft_ref={prep['draft_ref']} digest={prep['draft_digest']}"
            )

        # 3. Model decision step 1 on dedicated model task queue
        dec1_resp = await workflow.execute_activity(
            "decide_step",
            {
                "tenant_id": tenant_id,
                "job_id": job_id,
                "decision_id": f"{job_id}:step1",
                "step_index": 1,
                "evidence_summary": evidence_summary,
            },
            task_queue=model_queue,
            start_to_close_timeout=timedelta(seconds=60),
            retry_policy=retry_policy,
        )
        decision = dec1_resp["decision"]
        kind = decision["kind"]

        if kind == "fail":
            await workflow.execute_activity(
                "commit_transition",
                {
                    "tenant_id": tenant_id,
                    "job_id": job_id,
                    "transition_id": f"{job_id}:fail",
                    "event": "fail",
                    "summary": decision["summary"],
                    "evidence_adds": [prep["comparison_ref"]],
                    "timeline_payload": {"error_code": decision["error_code"], "comparison": comp},
                },
                start_to_close_timeout=timedelta(seconds=30),
                retry_policy=retry_policy,
            )
            return

        if kind == "ask_user":
            await workflow.execute_activity(
                "commit_transition",
                {
                    "tenant_id": tenant_id,
                    "job_id": job_id,
                    "transition_id": f"{job_id}:ask_user",
                    "event": "request_user_input",
                    "summary": decision["question"],
                    "wake_condition": f"Waiting for user input: {', '.join(decision.get('missing_fields', [])) or 'clarification'}",
                    "evidence_adds": [prep["comparison_ref"]],
                    "timeline_payload": {"question": decision["question"]},
                },
                start_to_close_timeout=timedelta(seconds=30),
                retry_policy=retry_policy,
            )
            # Durable wait for user input or cancellation (no worker slot occupied)
            await workflow.wait_condition(
                lambda: bool(self._user_inputs.get(job_id)) or job_id in self._cancelled_jobs
            )
            if job_id in self._cancelled_jobs:
                await workflow.execute_activity(
                    "commit_transition",
                    {
                        "tenant_id": tenant_id,
                        "job_id": job_id,
                        "transition_id": f"{job_id}:cancel_wait_user",
                        "event": "cancel",
                        "summary": "Job cancelled while waiting for user input.",
                    },
                    start_to_close_timeout=timedelta(seconds=30),
                    retry_policy=retry_policy,
                )
            return

        if kind == "complete":
            await workflow.execute_activity(
                "commit_transition",
                {
                    "tenant_id": tenant_id,
                    "job_id": job_id,
                    "transition_id": f"{job_id}:complete_no_report",
                    "event": "complete",
                    "summary": decision["summary"],
                    "has_verified_evidence": True,
                    "evidence_adds": [prep["comparison_ref"]],
                    "timeline_payload": {"comparison": comp},
                },
                start_to_close_timeout=timedelta(seconds=30),
                retry_policy=retry_policy,
            )
            await self._safe_consolidate_memory(
                tenant_id=tenant_id,
                thread_id=thread_id,
                principal_id=principal_id,
                source_event_id=str(event["event_id"]),
                summary=decision["summary"],
                retry_policy=retry_policy,
            )
            return

        if kind == "propose_tool":
            proposal = await workflow.execute_activity(
                "propose_write_and_approval",
                {
                    "tenant_id": tenant_id,
                    "job_id": job_id,
                    "principal_id": principal_id,
                    "decision": decision,
                },
                start_to_close_timeout=timedelta(seconds=30),
                retry_policy=retry_policy,
            )
            if not proposal["allowed"]:
                await workflow.execute_activity(
                    "commit_transition",
                    {
                        "tenant_id": tenant_id,
                        "job_id": job_id,
                        "transition_id": f"{job_id}:policy_denied",
                        "event": "fail",
                        "summary": f"Policy rejected tool proposal: {proposal['reason']}",
                        "timeline_payload": {"error_code": proposal.get("error_code")},
                    },
                    start_to_close_timeout=timedelta(seconds=30),
                    retry_policy=retry_policy,
                )
                return

            op_id = str(proposal["operation_id"])
            if proposal.get("requires_approval") and not proposal.get("already_confirmed"):
                approval_id = str(proposal["approval_id"])
                await workflow.execute_activity(
                    "commit_transition",
                    {
                        "tenant_id": tenant_id,
                        "job_id": job_id,
                        "transition_id": f"{job_id}:wait_approval",
                        "event": "request_approval",
                        "summary": f"Awaiting approval {approval_id} to post report to {proposal['destination']}.",
                        "wake_condition": f"Approval decision on {approval_id} (operation {op_id}) or 24h expiry.",
                        "completed_step": "draft_created",
                        "entity_updates": {
                            "operation_id": op_id,
                            "approval_id": approval_id,
                            "draft_ref": str(prep.get("draft_ref", "")),
                        },
                        "evidence_adds": [prep["comparison_ref"], str(prep.get("draft_ref", ""))],
                        "next_step": f"Wait for reviewer decision on {approval_id}.",
                        "timeline_payload": {
                            "approval_id": approval_id,
                            "operation_id": op_id,
                            "destination": proposal["destination"],
                            "payload_digest": proposal["payload_digest"],
                        },
                    },
                    start_to_close_timeout=timedelta(seconds=30),
                    retry_policy=retry_policy,
                )

                # Durable approval wait (excluded from active execution time budget!)
                try:
                    await workflow.wait_condition(
                        lambda: (
                            job_id in self._approval_decisions or job_id in self._cancelled_jobs
                        ),
                        timeout=timedelta(hours=24),
                    )
                except TimeoutError:
                    await workflow.execute_activity(
                        "commit_transition",
                        {
                            "tenant_id": tenant_id,
                            "job_id": job_id,
                            "transition_id": f"{job_id}:approval_expired",
                            "event": "approval_expired",
                            "summary": f"Approval {approval_id} expired; fresh approval required.",
                        },
                        start_to_close_timeout=timedelta(seconds=30),
                        retry_policy=retry_policy,
                    )
                    return

                if job_id in self._cancelled_jobs:
                    await workflow.execute_activity(
                        "commit_transition",
                        {
                            "tenant_id": tenant_id,
                            "job_id": job_id,
                            "transition_id": f"{job_id}:cancel_wait_approval",
                            "event": "cancel",
                            "summary": "Job cancelled while waiting for approval.",
                        },
                        start_to_close_timeout=timedelta(seconds=30),
                        retry_policy=retry_policy,
                    )
                    return

                appr_evt = self._approval_decisions.pop(job_id)
                if appr_evt.get("event_type") == "approval_denied":
                    await workflow.execute_activity(
                        "commit_transition",
                        {
                            "tenant_id": tenant_id,
                            "job_id": job_id,
                            "transition_id": f"{job_id}:approval_denied",
                            "event": "approval_denied",
                            "summary": f"Approval {approval_id} denied by reviewer.",
                        },
                        start_to_close_timeout=timedelta(seconds=30),
                        retry_policy=retry_policy,
                    )
                    await workflow.execute_activity(
                        "commit_transition",
                        {
                            "tenant_id": tenant_id,
                            "job_id": job_id,
                            "transition_id": f"{job_id}:complete_denied",
                            "event": "complete",
                            "summary": f"Reviewer declined inbox post ({op_id}); draft archived without posting.",
                            "has_verified_evidence": True,
                            "evidence_adds": [op_id],
                        },
                        start_to_close_timeout=timedelta(seconds=30),
                        retry_policy=retry_policy,
                    )
                    return

                await workflow.execute_activity(
                    "commit_transition",
                    {
                        "tenant_id": tenant_id,
                        "job_id": job_id,
                        "transition_id": f"{job_id}:approval_approved",
                        "event": "approval_approved",
                        "summary": f"Approval {approval_id} granted; dispatching operation {op_id}.",
                        "completed_step": "approval_granted",
                    },
                    start_to_close_timeout=timedelta(seconds=30),
                    retry_policy=retry_policy,
                )

            # Dispatch external write on privileged-tools queue
            exec_res = await workflow.execute_activity(
                "execute_external_write",
                {
                    "tenant_id": tenant_id,
                    "job_id": job_id,
                    "operation_id": op_id,
                    "provider_mode": provider_mode,
                },
                task_queue=tools_queue,
                start_to_close_timeout=timedelta(seconds=60),
                heartbeat_timeout=timedelta(seconds=20),
                retry_policy=RetryPolicy(maximum_attempts=1),  # Never blind-retry external writes!
            )

            if exec_res["status"] == "unknown":
                await workflow.execute_activity(
                    "commit_transition",
                    {
                        "tenant_id": tenant_id,
                        "job_id": job_id,
                        "transition_id": f"{job_id}:reconciling",
                        "event": "effect_unknown",
                        "summary": f"External write {op_id} has unknown outcome; entering reconciling state.",
                        "wake_condition": f"Operator reconciliation or receipt confirmation for {op_id}.",
                        "timeline_payload": exec_res,
                    },
                    start_to_close_timeout=timedelta(seconds=30),
                    retry_policy=retry_policy,
                )
                return

            if exec_res["status"] != "confirmed":
                await workflow.execute_activity(
                    "commit_transition",
                    {
                        "tenant_id": tenant_id,
                        "job_id": job_id,
                        "transition_id": f"{job_id}:write_failed",
                        "event": "fail",
                        "summary": f"External write {op_id} failed: {exec_res.get('reason', 'unknown error')}",
                        "timeline_payload": exec_res,
                    },
                    start_to_close_timeout=timedelta(seconds=30),
                    retry_policy=retry_policy,
                )
                return

            receipt_id = str(exec_res["receipt_id"])
            # Final decision step verifying confirmed receipt
            dec2_resp = await workflow.execute_activity(
                "decide_step",
                {
                    "tenant_id": tenant_id,
                    "job_id": job_id,
                    "decision_id": f"{job_id}:step2",
                    "step_index": 2,
                    "evidence_summary": evidence_summary,
                },
                task_queue=model_queue,
                start_to_close_timeout=timedelta(seconds=60),
                retry_policy=retry_policy,
            )
            final_dec = dec2_resp["decision"]
            await workflow.execute_activity(
                "commit_transition",
                {
                    "tenant_id": tenant_id,
                    "job_id": job_id,
                    "transition_id": f"{job_id}:complete_posted",
                    "event": "complete",
                    "summary": final_dec.get(
                        "summary",
                        f"Posted regression report (operation={op_id}, receipt={receipt_id}).",
                    ),
                    "has_verified_evidence": True,
                    "completed_step": "inbox_posted",
                    "entity_updates": {"receipt_id": receipt_id, "operation_id": op_id},
                    "evidence_adds": [op_id, receipt_id],
                    "timeline_payload": {
                        "operation_id": op_id,
                        "receipt_id": receipt_id,
                        "recovered_after_lost_response": bool(
                            exec_res.get("recovered_after_lost_response", False)
                        ),
                    },
                },
                start_to_close_timeout=timedelta(seconds=30),
                retry_policy=retry_policy,
            )
            await self._safe_consolidate_memory(
                tenant_id=tenant_id,
                thread_id=thread_id,
                principal_id=principal_id,
                source_event_id=str(event["event_id"]),
                summary=f"Completed job {job_id}: {comp['reason']} (receipt={receipt_id})",
                retry_policy=retry_policy,
            )

    async def _safe_consolidate_memory(
        self,
        *,
        tenant_id: str,
        thread_id: str,
        principal_id: str,
        source_event_id: str,
        summary: str,
        retry_policy: RetryPolicy,
    ) -> None:
        """Never allow post-completion memory consolidation failure to repeat the side effect."""
        try:
            await workflow.execute_activity(
                "consolidate_memory",
                {
                    "tenant_id": tenant_id,
                    "thread_id": thread_id,
                    "principal_id": principal_id,
                    "source_event_id": source_event_id,
                    "summary": summary,
                },
                start_to_close_timeout=timedelta(seconds=20),
                retry_policy=retry_policy,
            )
        except Exception:
            workflow.logger.warning(
                "Post-completion memory consolidation failed; job remains completed."
            )
