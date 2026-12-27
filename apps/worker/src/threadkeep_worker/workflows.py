"""Deterministic Temporal ThreadWorkflow with sequential jobs, gap handling, and Continue-As-New."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError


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
    - Executes bounded multi-step jobs sequentially without occupying worker slots during durable waits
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
        self._reconciliations: dict[str, dict[str, Any]] = {}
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
        if event_type == "operation_reconciled":
            self._reconciliations[job_id] = event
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
            if not self._pending_by_seq:
                try:
                    await workflow.wait_condition(
                        lambda: bool(self._pending_by_seq),
                        timeout=timedelta(hours=24),
                    )
                except TimeoutError:
                    await workflow.wait_condition(workflow.all_handlers_finished)
                    if not self._pending_by_seq:
                        return {
                            "tenant_id": state.tenant_id,
                            "thread_id": state.thread_id,
                            "last_processed_seq": self._last_processed_seq,
                        }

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
                if workflow.patched("v2-full-decision-loop"):
                    await self._execute_job_v2(
                        event=event,
                        run_id=run_id,
                        model_queue=state.model_task_queue,
                        tools_queue=state.privileged_tools_task_queue,
                        retry_policy=bounded_retry,
                    )
                else:
                    await self._execute_job_v1(
                        event=event,
                        run_id=run_id,
                        model_queue=state.model_task_queue,
                        tools_queue=state.privileged_tools_task_queue,
                        retry_policy=bounded_retry,
                    )

            elif event.get("event_type") == "chat_turn":
                ref = {
                    "tenant_id": state.tenant_id,
                    "thread_id": state.thread_id,
                    "turn_id": str(event["job_id"]),
                }
                try:
                    await workflow.execute_activity(
                        "reply_to_chat",
                        ref,
                        task_queue=state.model_task_queue,
                        start_to_close_timeout=timedelta(seconds=120),
                        retry_policy=bounded_retry,
                    )
                except ActivityError:
                    # A timeout must not leave the conversation blocked or kill its next turn.
                    await workflow.execute_activity(
                        "interrupt_chat",
                        ref,
                        start_to_close_timeout=timedelta(seconds=30),
                    )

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

    @staticmethod
    def _merge_user_input_into_payload(
        input_payload: dict[str, Any], user_data: dict[str, Any]
    ) -> dict[str, Any]:
        merged = dict(input_payload)
        if "runs" in user_data and isinstance(user_data["runs"], list):
            merged["runs"] = user_data["runs"]
        scores = {
            "candidate": user_data.get("candidate_macro_f1", user_data.get("macro_f1")),
            "baseline": user_data.get("baseline_macro_f1"),
        }
        updated_runs = []
        for raw in merged.get("runs", []):
            row = dict(raw)
            score = scores.get(str(row.get("role")))
            if row.get("macro_f1") is None and score is not None:
                row["macro_f1"] = str(score)
            updated_runs.append(row)
        merged["runs"] = updated_runs
        return merged

    async def _execute_job_v2(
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
        max_steps = int(input_payload.get("max_steps_per_wake", 12))
        max_active_seconds = float(input_payload.get("max_active_seconds", 120.0))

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

        # Optional test/job-level sleep_until before evaluation
        active_elapsed = 0.0
        clarification: dict[str, str] | None = None
        step = 0
        while step < max_steps:
            step += 1
            step_start = workflow.now()

            if job_id in self._cancelled_jobs:
                await workflow.execute_activity(
                    "commit_transition",
                    {
                        "tenant_id": tenant_id,
                        "job_id": job_id,
                        "transition_id": f"{job_id}:cancel_step_{step}",
                        "event": "cancel",
                        "summary": "Job cancelled by operator.",
                    },
                    start_to_close_timeout=timedelta(seconds=30),
                    retry_policy=retry_policy,
                )
                return

            # 1. Deterministic Decimal experiment comparison & immutable draft snapshot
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

            # Explicit durable timer requested via payload (exercises sleep_until cleanly in tests)
            sleep_at_raw = input_payload.pop("sleep_until", None)
            if sleep_at_raw:
                wake_dt = datetime.fromisoformat(str(sleep_at_raw).replace("Z", "+00:00"))
                if wake_dt.tzinfo is None:
                    wake_dt = wake_dt.replace(tzinfo=UTC)
                delta = max(timedelta(seconds=0), wake_dt - workflow.now())
                await workflow.execute_activity(
                    "commit_transition",
                    {
                        "tenant_id": tenant_id,
                        "job_id": job_id,
                        "transition_id": f"{job_id}:sleep_{step}",
                        "event": "enter_sleep",
                        "summary": f"Sleeping until {wake_dt.isoformat()}.",
                        "wake_condition": f"Durable timer until {wake_dt.isoformat()} or cancellation.",
                    },
                    start_to_close_timeout=timedelta(seconds=30),
                    retry_policy=retry_policy,
                )
                active_elapsed += (workflow.now() - step_start).total_seconds()

                def _sleep_cancelled(jid: str = job_id) -> bool:
                    return jid in self._cancelled_jobs

                try:
                    await workflow.wait_condition(
                        _sleep_cancelled,
                        timeout=delta,
                    )
                except TimeoutError:
                    await workflow.execute_activity(
                        "commit_transition",
                        {
                            "tenant_id": tenant_id,
                            "job_id": job_id,
                            "transition_id": f"{job_id}:timer_fired_{step}",
                            "event": "timer_fired",
                            "summary": "Durable sleep timer elapsed; resuming execution.",
                        },
                        start_to_close_timeout=timedelta(seconds=30),
                        retry_policy=retry_policy,
                    )
                    continue
                if job_id in self._cancelled_jobs:
                    await workflow.execute_activity(
                        "commit_transition",
                        {
                            "tenant_id": tenant_id,
                            "job_id": job_id,
                            "transition_id": f"{job_id}:cancel_sleep_{step}",
                            "event": "cancel",
                            "summary": "Job cancelled during durable sleep.",
                        },
                        start_to_close_timeout=timedelta(seconds=30),
                        retry_policy=retry_policy,
                    )
                    return

            # A replay of an older job retains its original activity inputs.
            facts = {}
            if workflow.patched("v3-typed-comparison"):
                facts = {
                    "comparison": comp,
                    "draft_ref": prep.get("draft_ref"),
                    "destination": prep["destination"],
                }
                if clarification and workflow.patched("v4-review-clarification"):
                    facts["clarification"] = clarification

            # 2. A single bounded decision on the dedicated model task queue.
            dec_resp = await workflow.execute_activity(
                "decide_step",
                {
                    "tenant_id": tenant_id,
                    "job_id": job_id,
                    "principal_id": principal_id,
                    "decision_id": f"{job_id}:step{step}",
                    "step_index": step,
                    "evidence_summary": evidence_summary,
                    **facts,
                },
                task_queue=model_queue,
                start_to_close_timeout=timedelta(seconds=60),
                retry_policy=retry_policy,
            )
            decision = dec_resp["decision"]
            kind = decision["kind"]

            if kind == "sleep_until":
                wake_dt = datetime.fromisoformat(str(decision["wake_at"]).replace("Z", "+00:00"))
                if wake_dt.tzinfo is None:
                    wake_dt = wake_dt.replace(tzinfo=UTC)
                delta = max(timedelta(seconds=0), wake_dt - workflow.now())
                await workflow.execute_activity(
                    "commit_transition",
                    {
                        "tenant_id": tenant_id,
                        "job_id": job_id,
                        "transition_id": f"{job_id}:sleep_dec_{step}",
                        "event": "enter_sleep",
                        "summary": f"Sleeping until {wake_dt.isoformat()}: {decision.get('wake_reason', '')}",
                        "wake_condition": f"Durable timer until {wake_dt.isoformat()} ({decision.get('wake_reason', 'scheduled wake')}).",
                    },
                    start_to_close_timeout=timedelta(seconds=30),
                    retry_policy=retry_policy,
                )
                active_elapsed += (workflow.now() - step_start).total_seconds()

                def _sleep_cancelled(jid: str = job_id) -> bool:
                    return jid in self._cancelled_jobs

                try:
                    await workflow.wait_condition(
                        _sleep_cancelled,
                        timeout=delta,
                    )
                except TimeoutError:
                    await workflow.execute_activity(
                        "commit_transition",
                        {
                            "tenant_id": tenant_id,
                            "job_id": job_id,
                            "transition_id": f"{job_id}:timer_resumed_{step}",
                            "event": "timer_fired",
                            "summary": "Durable sleep timer elapsed; resuming execution.",
                        },
                        start_to_close_timeout=timedelta(seconds=30),
                        retry_policy=retry_policy,
                    )
                    continue
                return

            if kind == "fail":
                await workflow.execute_activity(
                    "commit_transition",
                    {
                        "tenant_id": tenant_id,
                        "job_id": job_id,
                        "transition_id": f"{job_id}:fail_{step}",
                        "event": "fail",
                        "summary": decision["summary"],
                        "evidence_adds": [prep["comparison_ref"]],
                        "timeline_payload": {
                            "error_code": decision["error_code"],
                            "comparison": comp,
                        },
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
                        "transition_id": f"{job_id}:ask_user_{step}",
                        "event": "request_user_input",
                        "summary": decision["question"],
                        "wake_condition": f"Waiting for user input: {', '.join(decision.get('missing_fields', [])) or 'clarification'}",
                        "evidence_adds": [prep["comparison_ref"]],
                        "timeline_payload": {
                            "question": decision["question"],
                            "missing_fields": decision.get("missing_fields", []),
                        },
                    },
                    start_to_close_timeout=timedelta(seconds=30),
                    retry_policy=retry_policy,
                )
                active_elapsed += (workflow.now() - step_start).total_seconds()

                def _has_input_or_cancelled(jid: str = job_id) -> bool:
                    return bool(self._user_inputs.get(jid)) or jid in self._cancelled_jobs

                # Durable wait (excluded from active execution time budget!)
                await workflow.wait_condition(_has_input_or_cancelled)
                if job_id in self._cancelled_jobs:
                    await workflow.execute_activity(
                        "commit_transition",
                        {
                            "tenant_id": tenant_id,
                            "job_id": job_id,
                            "transition_id": f"{job_id}:cancel_wait_user_{step}",
                            "event": "cancel",
                            "summary": "Job cancelled while waiting for user input.",
                        },
                        start_to_close_timeout=timedelta(seconds=30),
                        retry_policy=retry_policy,
                    )
                    return

                user_evt = self._user_inputs[job_id].pop(0)
                user_payload = dict(user_evt.get("payload", {}))
                user_data = dict(user_payload.get("data", {}))
                # Only a live review can request a clarification about complete evidence.
                # Numeric inputs still travel through the verified comparison path.
                if comp.get("comparable"):
                    clarification = {
                        "question": str(decision["question"]),
                        "answer": str(user_payload.get("message", "")),
                    }
                input_payload = self._merge_user_input_into_payload(input_payload, user_data)
                await workflow.execute_activity(
                    "commit_transition",
                    {
                        "tenant_id": tenant_id,
                        "job_id": job_id,
                        "transition_id": f"{job_id}:user_input_received_{step}",
                        "event": "user_input_received",
                        "summary": f"Received user input: {user_payload.get('message', '')}",
                        "completed_step": f"user_input_step_{step}",
                        "timeline_payload": user_payload,
                    },
                    start_to_close_timeout=timedelta(seconds=30),
                    retry_policy=retry_policy,
                )
                continue

            if kind == "complete":
                await workflow.execute_activity(
                    "commit_transition",
                    {
                        "tenant_id": tenant_id,
                        "job_id": job_id,
                        "transition_id": f"{job_id}:complete_step_{step}",
                        "event": "complete",
                        "summary": decision["summary"],
                        "has_verified_evidence": True,
                        "evidence_adds": list(
                            dict.fromkeys(
                                [prep["comparison_ref"], *decision.get("evidence_refs", [])]
                            )
                        ),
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
                            "transition_id": f"{job_id}:policy_denied_{step}",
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
                            "transition_id": f"{job_id}:wait_approval_{step}",
                            "event": "request_approval",
                            "summary": f"Awaiting approval {approval_id} to post report to {proposal['destination']}.",
                            "wake_condition": f"Approval decision on {approval_id} (operation {op_id}) or 24h expiry.",
                            "completed_step": "draft_created",
                            "entity_updates": {
                                "operation_id": op_id,
                                "approval_id": approval_id,
                                "draft_ref": str(prep.get("draft_ref", "")),
                            },
                            "evidence_adds": [
                                prep["comparison_ref"],
                                str(prep.get("draft_ref", "")),
                            ],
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
                    active_elapsed += (workflow.now() - step_start).total_seconds()

                    def _has_approval_or_cancelled(jid: str = job_id) -> bool:
                        return jid in self._approval_decisions or jid in self._cancelled_jobs

                    # Durable approval wait (excluded from active execution time budget!)
                    try:
                        await workflow.wait_condition(
                            _has_approval_or_cancelled,
                            timeout=timedelta(hours=24),
                        )
                    except TimeoutError:
                        await workflow.execute_activity(
                            "commit_transition",
                            {
                                "tenant_id": tenant_id,
                                "job_id": job_id,
                                "transition_id": f"{job_id}:approval_expired_{step}",
                                "event": "approval_expired",
                                "summary": f"Approval {approval_id} expired; fresh approval required.",
                            },
                            start_to_close_timeout=timedelta(seconds=30),
                            retry_policy=retry_policy,
                        )
                        return

                    step_start = workflow.now()
                    if job_id in self._cancelled_jobs:
                        await workflow.execute_activity(
                            "commit_transition",
                            {
                                "tenant_id": tenant_id,
                                "job_id": job_id,
                                "transition_id": f"{job_id}:cancel_wait_approval_{step}",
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
                                "transition_id": f"{job_id}:approval_denied_{step}",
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
                                "transition_id": f"{job_id}:complete_denied_{step}",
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
                            "transition_id": f"{job_id}:approval_approved_{step}",
                            "event": "approval_approved",
                            "summary": f"Approval {approval_id} granted; dispatching operation {op_id}.",
                            "completed_step": "approval_granted",
                        },
                        start_to_close_timeout=timedelta(seconds=30),
                        retry_policy=retry_policy,
                    )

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
                    retry_policy=retry_policy
                    if workflow.patched("fenced-dispatch-recovery")
                    else RetryPolicy(maximum_attempts=1),
                )

                if exec_res["status"] == "unknown":
                    await workflow.execute_activity(
                        "commit_transition",
                        {
                            "tenant_id": tenant_id,
                            "job_id": job_id,
                            "transition_id": f"{job_id}:reconciling_{step}",
                            "event": "effect_unknown",
                            "summary": f"External write {op_id} has unknown outcome; entering reconciling state.",
                            "wake_condition": f"Operator reconciliation or receipt confirmation for {op_id}.",
                            "timeline_payload": exec_res,
                        },
                        start_to_close_timeout=timedelta(seconds=30),
                        retry_policy=retry_policy,
                    )
                    active_elapsed += (workflow.now() - step_start).total_seconds()

                    def _has_reconcile_or_cancelled(jid: str = job_id) -> bool:
                        return jid in self._reconciliations or jid in self._cancelled_jobs

                    # Durably wait for restricted operator reconciliation or cancellation
                    await workflow.wait_condition(_has_reconcile_or_cancelled)
                    if job_id in self._cancelled_jobs:
                        await workflow.execute_activity(
                            "commit_transition",
                            {
                                "tenant_id": tenant_id,
                                "job_id": job_id,
                                "transition_id": f"{job_id}:cancel_reconcile_{step}",
                                "event": "cancel",
                                "summary": f"Job cancelled while reconciling {op_id}; effect remains audited.",
                            },
                            start_to_close_timeout=timedelta(seconds=30),
                            retry_policy=retry_policy,
                        )
                        return

                    rec_evt = self._reconciliations.pop(job_id)
                    rec_payload = dict(rec_evt.get("payload", {}))
                    if rec_payload.get("status") != "confirmed":
                        await workflow.execute_activity(
                            "commit_transition",
                            {
                                "tenant_id": tenant_id,
                                "job_id": job_id,
                                "transition_id": f"{job_id}:reconciled_failed_{step}",
                                "event": "reconciled_failed",
                                "summary": f"Operation {op_id} reconciled as {rec_payload.get('status')}: {rec_payload.get('note', '')}",
                                "timeline_payload": rec_payload,
                            },
                            start_to_close_timeout=timedelta(seconds=30),
                            retry_policy=retry_policy,
                        )
                        return

                    receipt_id = str(rec_payload.get("provider_receipt_id") or "reconciled")
                    await workflow.execute_activity(
                        "commit_transition",
                        {
                            "tenant_id": tenant_id,
                            "job_id": job_id,
                            "transition_id": f"{job_id}:reconciled_confirmed_{step}",
                            "event": "reconciled_confirmed",
                            "summary": f"Operation {op_id} reconciled as confirmed (receipt={receipt_id}).",
                            "completed_step": "reconciled_confirmed",
                            "entity_updates": {"receipt_id": receipt_id, "operation_id": op_id},
                            "evidence_adds": [op_id, receipt_id],
                            "timeline_payload": rec_payload,
                        },
                        start_to_close_timeout=timedelta(seconds=30),
                        retry_policy=retry_policy,
                    )
                    await workflow.execute_activity(
                        "commit_transition",
                        {
                            "tenant_id": tenant_id,
                            "job_id": job_id,
                            "transition_id": f"{job_id}:complete_reconciled_{step}",
                            "event": "complete",
                            "summary": f"Completed after reconciliation (operation={op_id}, receipt={receipt_id}).",
                            "has_verified_evidence": True,
                            "completed_step": "inbox_posted",
                            "entity_updates": {"receipt_id": receipt_id, "operation_id": op_id},
                            "evidence_adds": [op_id, receipt_id],
                        },
                        start_to_close_timeout=timedelta(seconds=30),
                        retry_policy=retry_policy,
                    )
                    await self._safe_consolidate_memory(
                        tenant_id=tenant_id,
                        thread_id=thread_id,
                        principal_id=principal_id,
                        source_event_id=str(event["event_id"]),
                        summary=f"Completed job {job_id} after reconciliation (receipt={receipt_id})",
                        retry_policy=retry_policy,
                    )
                    return

                if exec_res["status"] != "confirmed":
                    await workflow.execute_activity(
                        "commit_transition",
                        {
                            "tenant_id": tenant_id,
                            "job_id": job_id,
                            "transition_id": f"{job_id}:write_failed_{step}",
                            "event": "fail",
                            "summary": f"External write {op_id} failed: {exec_res.get('reason', 'unknown error')}",
                            "timeline_payload": exec_res,
                        },
                        start_to_close_timeout=timedelta(seconds=30),
                        retry_policy=retry_policy,
                    )
                    return

                receipt_id = str(exec_res["receipt_id"])
                dec_final = await workflow.execute_activity(
                    "decide_step",
                    {
                        "tenant_id": tenant_id,
                        "job_id": job_id,
                        "principal_id": principal_id,
                        "decision_id": f"{job_id}:step{step}_confirm",
                        "step_index": step + 1,
                        "evidence_summary": evidence_summary,
                        **facts,
                    },
                    task_queue=model_queue,
                    start_to_close_timeout=timedelta(seconds=60),
                    retry_policy=retry_policy,
                )
                final_dec = dec_final["decision"]
                await workflow.execute_activity(
                    "commit_transition",
                    {
                        "tenant_id": tenant_id,
                        "job_id": job_id,
                        "transition_id": f"{job_id}:complete_posted_{step}",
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
                return

            active_elapsed += (workflow.now() - step_start).total_seconds()
            if active_elapsed >= max_active_seconds:
                await workflow.execute_activity(
                    "commit_transition",
                    {
                        "tenant_id": tenant_id,
                        "job_id": job_id,
                        "transition_id": f"{job_id}:wall_time_exhausted",
                        "event": "fail",
                        "summary": f"Active execution wall-time budget exceeded ({active_elapsed:.1f}s >= {max_active_seconds:.1f}s).",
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
                "transition_id": f"{job_id}:step_budget_exhausted",
                "event": "fail",
                "summary": f"Per-wake step budget exhausted ({max_steps} steps).",
            },
            start_to_close_timeout=timedelta(seconds=30),
            retry_policy=retry_policy,
        )

    async def _execute_job_v1(
        self,
        *,
        event: dict[str, Any],
        run_id: str,
        model_queue: str,
        tools_queue: str,
        retry_policy: RetryPolicy,
    ) -> None:
        """Retained strictly for deterministic replay of pre-v2 recorded histories."""
        tenant_id = str(event["tenant_id"])
        thread_id = str(event["thread_id"])
        job_id = str(event["job_id"])
        principal_id = str(event.get("principal_id", "system"))
        input_payload = dict(event.get("input_payload", {}))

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
        prep = await workflow.execute_activity(
            "prepare_experiment_evidence",
            {"tenant_id": tenant_id, "job_id": job_id, "input_payload": input_payload},
            start_to_close_timeout=timedelta(seconds=30),
            retry_policy=retry_policy,
        )
        comp = prep["comparison"]
        dec1_resp = await workflow.execute_activity(
            "decide_step",
            {
                "tenant_id": tenant_id,
                "job_id": job_id,
                "decision_id": f"{job_id}:step1",
                "step_index": 1,
                "evidence_summary": {
                    "comparison": (
                        f"comparable={comp['comparable']} should_report={comp['should_report']} "
                        f"drop={comp.get('macro_f1_drop')} error_code={comp.get('error_code')} "
                        f"reason={comp['reason']}"
                    ),
                    "destination": f"destination={prep['destination']}",
                },
            },
            task_queue=model_queue,
            start_to_close_timeout=timedelta(seconds=60),
            retry_policy=retry_policy,
        )
        decision = dec1_resp["decision"]
        if decision["kind"] == "complete":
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
        _ = tools_queue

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


@workflow.defn(name="ModelProbe")
class ModelProbe:
    """A user-initiated, bounded capability check on the dedicated model queue."""

    @workflow.run
    async def run(self, ref: dict[str, str]) -> dict[str, Any]:
        result: dict[str, Any] = await workflow.execute_activity(
            "probe_model",
            ref,
            task_queue=ref["model_queue"],
            start_to_close_timeout=timedelta(seconds=40),
            retry_policy=RetryPolicy(maximum_attempts=1),
        )
        return result
