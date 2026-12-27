"""Temporal activities for state, model decisions, and privileged external writes."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from temporalio import activity

from threadkeep_adapters.artifacts import LocalArtifactStore
from threadkeep_adapters.config import ThreadkeepSettings
from threadkeep_adapters.model import (
    DeterministicFixtureModelAdapter,
    PydanticAIGeminiModelAdapter,
    PydanticAIMistralModelAdapter,
    PydanticAIOpenAIModelAdapter,
    TieredModelRouter,
)
from threadkeep_adapters.providers import (
    MockIdempotentInboxProvider,
    MockNonIdempotentInboxProvider,
    SimulatedLostResponseError,
)
from threadkeep_adapters.repositories import ThreadkeepRepository
from threadkeep_adapters.telemetry import OPERATIONS_EXECUTED, STEP_DURATION_SECONDS
from threadkeep_core.experiment import DEFAULT_DROP_THRESHOLD, compare_experiment_runs
from threadkeep_core.ids import new_id, payload_digest, sha256_hex
from threadkeep_core.models import (
    DECISION_ADAPTER,
    TERMINAL_JOB_STATUSES,
    ExperimentComparisonResult,
    ExperimentRunRecord,
    MemoryKind,
    MemoryRecord,
    OperationStatus,
    Principal,
    ProposeToolDecision,
)
from threadkeep_core.policy import evaluate_tool_proposal, redact_dict
from threadkeep_core.ports import InboxProviderPort, ModelPort, ModelTurnRequest
from threadkeep_core.transitions import TransitionEvent
from threadkeep_runtime.context import assemble_context
from threadkeep_runtime.prompts import load_prompt


def _report_args(destination: str, draft_ref: str, report: dict[str, Any]) -> dict[str, Any]:
    return {
        "destination": destination,
        "draft_ref": draft_ref,
        "draft_digest": payload_digest(report),
        "report": report,
    }


@dataclass
class ActivityDeps:
    settings: ThreadkeepSettings
    repo: ThreadkeepRepository
    artifacts: LocalArtifactStore
    model: ModelPort
    idempotent_inbox: MockIdempotentInboxProvider
    non_idempotent_inbox: MockNonIdempotentInboxProvider

    def provider_for(self, provider_mode: str) -> InboxProviderPort:
        if provider_mode == "non_idempotent":
            return self.non_idempotent_inbox
        return self.idempotent_inbox


class ThreadkeepActivities:
    """Activity bundle registered across workflow, model, and privileged-tools queues."""

    def __init__(self, deps: ActivityDeps) -> None:
        self._deps = deps

    @activity.defn(name="prepare_experiment_evidence")
    async def prepare_experiment_evidence(self, args: dict[str, Any]) -> dict[str, Any]:
        """Compute exact Decimal experiment comparison and persist immutable draft if threshold met."""
        t0 = time.perf_counter()
        tenant_id = str(args["tenant_id"])
        job_id = str(args["job_id"])
        input_payload = dict(args.get("input_payload", {}))

        raw_runs = input_payload.get("runs", [])
        threshold = Decimal(str(input_payload.get("threshold", str(DEFAULT_DROP_THRESHOLD))))
        destination = str(input_payload.get("destination", "local-review"))

        baseline: ExperimentRunRecord | None = None
        candidate: ExperimentRunRecord | None = None
        for r in raw_runs:
            rec = ExperimentRunRecord.model_validate(r)
            if rec.role == "baseline":
                baseline = rec
            elif rec.role == "candidate":
                candidate = rec

        comparison: ExperimentComparisonResult = compare_experiment_runs(
            baseline, candidate, threshold=threshold
        )

        # Store immutable comparison evidence artifact
        comp_bytes = comparison.model_dump_json(indent=2).encode("utf-8")
        # A resumed job may have different evidence. Keep signed earlier snapshots valid.
        comp_id = f"comparison_{job_id}_{sha256_hex(comp_bytes)}"
        comp_digest = await self._deps.artifacts.put_bytes(
            tenant_id=tenant_id,
            artifact_id=comp_id,
            content=comp_bytes,
            content_type="application/json",
        )

        draft_ref: str | None = None
        draft_digest: str | None = None
        if comparison.comparable and comparison.should_report:
            report_payload = {
                "title": f"Macro-F1 Regression Alert ({comparison.dataset_revision})",
                "job_id": job_id,
                "destination": destination,
                "baseline_run_id": comparison.baseline_run_id,
                "candidate_run_id": comparison.candidate_run_id,
                "dataset_revision": comparison.dataset_revision,
                "baseline_macro_f1": str(comparison.baseline_macro_f1),
                "candidate_macro_f1": str(comparison.candidate_macro_f1),
                "macro_f1_drop": str(comparison.macro_f1_drop),
                "threshold": str(comparison.threshold),
                "artifact_digests": comparison.artifact_digests,
                "comparison_artifact_digest": comp_digest,
                "summary": comparison.reason,
            }
            draft_bytes = json.dumps(report_payload, sort_keys=True, indent=2).encode("utf-8")
            draft_ref = f"draft_{job_id}_{sha256_hex(draft_bytes)}"
            draft_digest = await self._deps.artifacts.put_bytes(
                tenant_id=tenant_id,
                artifact_id=draft_ref,
                content=draft_bytes,
                content_type="application/json",
            )

        STEP_DURATION_SECONDS.labels(stage="prepare_evidence").observe(time.perf_counter() - t0)
        return {
            "comparison": comparison.model_dump(mode="json"),
            "comparison_ref": comp_id,
            "comparison_digest": comp_digest,
            "draft_ref": draft_ref,
            "draft_digest": draft_digest,
            "destination": destination,
        }

    @activity.defn(name="decide_step")
    async def decide_step(self, args: dict[str, Any]) -> dict[str, Any]:
        """Run one bounded model decision on the dedicated model task queue."""
        t0 = time.perf_counter()
        tenant_id = str(args["tenant_id"])
        job_id = str(args["job_id"])
        decision_id = str(args["decision_id"])
        step_index = int(args.get("step_index", 0))
        evidence_summary = dict(args.get("evidence_summary", {}))
        principal_id = str(args.get("principal_id", "system"))

        # Pre-call immutable decision cache lookup (zero spend on activity retry/replay)
        cached = await self._deps.repo.get_decision(
            tenant_id=tenant_id, job_id=job_id, decision_id=decision_id
        )
        if cached is not None:
            STEP_DURATION_SECONDS.labels(stage="decide_step_cache").observe(
                time.perf_counter() - t0
            )
            return {
                "decision": cached["decision"],
                "model_version": cached["model_version"],
                "compacted": False,
                "cache_hit": True,
            }

        cp = await self._deps.repo.get_latest_checkpoint(tenant_id=tenant_id, job_id=job_id)
        if cp is None:
            raise ValueError(f"Checkpoint missing for {tenant_id}/{job_id}")

        ops = await self._deps.repo.list_operations_for_job(tenant_id=tenant_id, job_id=job_id)
        memories = await self._deps.repo.search_memories(
            tenant_id=tenant_id,
            principal_id=principal_id,
            query=cp.objective,
            limit=3,
            use_vector_rrf=self._deps.settings.enable_pgvector,
        )
        policy = self._deps.settings.to_policy_config()

        # Reserve conservative spend before inference
        reservation_id = await self._deps.repo.reserve_budget(
            tenant_id=tenant_id,
            job_id=job_id,
            decision_id=decision_id,
            amount_usd=Decimal("0.010000"),
            daily_limit_usd=cp.budget_config.daily_tenant_spend_usd,
        )

        system_prompt = load_prompt("decision", "v1")
        assembled = assemble_context(
            system_prompt=system_prompt,
            policy=policy,
            checkpoint=cp,
            evidence={k: str(v) for k, v in evidence_summary.items()},
            recent_turns=[],
            memories=memories,
            operations=ops,
            reserved_output_tokens=cp.budget_config.max_output_tokens_per_call,
        )

        try:
            response = await self._deps.model.decide(
                ModelTurnRequest(
                    tenant_id=tenant_id,
                    job_id=job_id,
                    decision_id=decision_id,
                    system_prompt=assembled.system_prompt,
                    user_context=assembled.user_context,
                    max_output_tokens=cp.budget_config.max_output_tokens_per_call,
                    model_name=self._deps.settings.model_name,
                    prompt_version="decision-v1",
                )
            )
        except Exception:
            # Ambiguous failure: retain conservative reservation as unknown charge
            await self._deps.repo.reconcile_budget(
                tenant_id=tenant_id, reservation_id=reservation_id, actual_usd=None
            )
            STEP_DURATION_SECONDS.labels(stage="decide_step_error").observe(
                time.perf_counter() - t0
            )
            raise

        await self._deps.repo.reconcile_budget(
            tenant_id=tenant_id,
            reservation_id=reservation_id,
            actual_usd=response.estimated_cost_usd,
        )

        saved = await self._deps.repo.save_immutable_decision(
            tenant_id=tenant_id,
            job_id=job_id,
            decision_id=decision_id,
            step_index=step_index,
            model_version=response.model_version,
            prompt_version="decision-v1",
            decision=response.decision,
            input_tokens=response.input_tokens,
            output_tokens=response.output_tokens,
            cost_usd=response.estimated_cost_usd,
        )
        STEP_DURATION_SECONDS.labels(stage="decide_step").observe(time.perf_counter() - t0)
        return {
            "decision": saved,
            "model_version": response.model_version,
            "compacted": assembled.compacted,
            "cache_hit": False,
        }

    async def _verified_draft(
        self,
        tenant_id: str,
        job_id: str,
        destination: str,
        draft_ref: str,
    ) -> dict[str, Any]:
        raw = await self._deps.artifacts.get_bytes(tenant_id=tenant_id, artifact_id=draft_ref)
        report = json.loads(raw)
        if (
            not isinstance(report, dict)
            or report.get("job_id") != job_id
            or report.get("destination") != destination
            or destination not in self._deps.settings.allowed_destinations
            or draft_ref not in {f"draft_{job_id}", f"draft_{job_id}_{sha256_hex(raw)}"}
        ):
            raise ValueError("The report does not match the job or the approved destination.")
        return report

    @activity.defn(name="propose_write_and_approval")
    async def propose_write_and_approval(self, args: dict[str, Any]) -> dict[str, Any]:
        """Deterministically validate a tool proposal, create ledger row and approval request."""
        tenant_id = str(args["tenant_id"])
        job_id = str(args["job_id"])
        principal_id = str(args.get("principal_id", "system"))
        decision = DECISION_ADAPTER.validate_python(args["decision"])
        if not isinstance(decision, ProposeToolDecision):
            raise ValueError("Expected ProposeToolDecision")

        policy = self._deps.settings.to_policy_config()
        principal = Principal(tenant_id=tenant_id, principal_id=principal_id)
        eval_res = evaluate_tool_proposal(decision, principal=principal, policy=policy)
        if not eval_res.allowed:
            return {
                "allowed": False,
                "error_code": eval_res.error_code,
                "reason": eval_res.reason,
            }

        draft_ref = str(decision.args.get("draft_ref", ""))
        destination = str(decision.args.get("destination", ""))
        try:
            draft_payload = await self._verified_draft(tenant_id, job_id, destination, draft_ref)
        except (ValueError, FileNotFoundError):
            return {
                "allowed": False,
                "error_code": "DRAFT_MISMATCH",
                "reason": "No intact report matches this job and destination.",
            }
        canonical_args = _report_args(destination, draft_ref, draft_payload)

        op = await self._deps.repo.propose_operation(
            tenant_id=tenant_id,
            job_id=job_id,
            intent="post_experiment_regression_report",
            tool_name=decision.tool,
            tool_version="tools-v1",
            destination=destination,
            canonical_args=canonical_args,
            draft_artifact_id=draft_ref,
            occurrence_key=decision.occurrence_key,
        )

        if op.status == OperationStatus.CONFIRMED:
            return {
                "allowed": True,
                "requires_approval": False,
                "already_confirmed": True,
                "operation_id": op.operation_id,
                "receipt_id": op.provider_receipt_id,
            }

        preview = json.dumps(redact_dict(draft_payload), indent=2)
        approval = await self._deps.repo.create_approval(
            tenant_id=tenant_id,
            job_id=job_id,
            operation_id=op.operation_id,
            tool_name=op.tool_name,
            destination=op.destination,
            payload_digest_str=op.args_digest,
            redacted_preview=preview,
            rationale=decision.reason,
            decline_consequences="Report will not be posted to the review inbox; draft remains archived.",
            policy_version=policy.policy_version,
        )

        return {
            "allowed": True,
            "requires_approval": eval_res.requires_approval,
            "already_confirmed": False,
            "operation_id": op.operation_id,
            "approval_id": approval.approval_id,
            "destination": op.destination,
            "payload_digest": op.args_digest,
        }

    @activity.defn(name="execute_external_write")
    async def execute_external_write(self, args: dict[str, Any]) -> dict[str, Any]:
        """Dispatch an authorized external write on the privileged-tools queue with receipt safety."""
        t0 = time.perf_counter()
        tenant_id = str(args["tenant_id"])
        job_id = str(args["job_id"])
        operation_id = str(args["operation_id"])
        provider_mode = str(args.get("provider_mode", "idempotent"))

        activity.heartbeat(f"checking_preconditions:{operation_id}")

        # Recheck emergency write-disable switch and cancellation before dispatch
        if self._deps.settings.writes_disabled:
            OPERATIONS_EXECUTED.labels(tool="inbox.post", outcome="blocked").inc()
            return {
                "status": OperationStatus.REJECTED.value,
                "reason": "Emergency write-disable active.",
            }

        job = await self._deps.repo.get_job(tenant_id=tenant_id, job_id=job_id)
        if job is None or job.status in TERMINAL_JOB_STATUSES:
            return {
                "status": OperationStatus.REJECTED.value,
                "reason": "Job cancelled before dispatch.",
            }

        op = await self._deps.repo.get_operation(tenant_id=tenant_id, operation_id=operation_id)
        if op is None or op.job_id != job_id or op.tool_name != "inbox.post":
            return {"status": "rejected", "reason": "No matching operation for this job."}

        # Already confirmed -> never dispatch twice
        if op.status == OperationStatus.CONFIRMED and op.provider_receipt_id:
            return {
                "status": OperationStatus.CONFIRMED.value,
                "receipt_id": op.provider_receipt_id,
                "operation_id": op.operation_id,
            }

        provider = self._deps.provider_for(provider_mode)

        # A provider receipt can complete an interrupted idempotent dispatch.
        if (
            op.status == OperationStatus.DISPATCHING
            and provider.supports_idempotency_key
            and op.provider_idempotency_key
        ):
            existing_receipt = await provider.query_receipt(
                tenant_id=tenant_id, idempotency_key=op.provider_idempotency_key
            )
            if existing_receipt and existing_receipt.receipt_id:
                updated = await self._deps.repo.record_operation_outcome(
                    tenant_id=tenant_id,
                    operation_id=op.operation_id,
                    fencing_token=op.fencing_token,
                    status=OperationStatus.CONFIRMED,
                    provider_receipt_id=existing_receipt.receipt_id,
                )
                OPERATIONS_EXECUTED.labels(tool=op.tool_name, outcome="confirmed_via_receipt").inc()
                return {
                    "status": updated.status.value,
                    "receipt_id": updated.provider_receipt_id,
                    "operation_id": updated.operation_id,
                }

        claimed, fencing_token = await self._deps.repo.claim_operation_for_dispatch(
            tenant_id=tenant_id,
            operation_id=operation_id,
            allow_reclaim=provider.supports_idempotency_key and bool(op.provider_idempotency_key),
        )
        if fencing_token is None:
            # An interrupted non-idempotent dispatch may already have reached
            # the recipient. Only a verified reconciliation can resolve it.
            if claimed.status == OperationStatus.DISPATCHING:
                claimed = await self._deps.repo.record_operation_outcome(
                    tenant_id=tenant_id,
                    operation_id=operation_id,
                    fencing_token=claimed.fencing_token,
                    status=OperationStatus.UNKNOWN,
                    error_message="Interrupted dispatch. Verify the provider receipt before continuing.",
                )
            return {
                "status": claimed.status.value,
                "receipt_id": claimed.provider_receipt_id,
                "operation_id": claimed.operation_id,
                "reason": claimed.error_message or "There is no current authorization to dispatch.",
            }

        draft_ref = claimed.draft_artifact_id or ""
        try:
            draft_payload = await self._verified_draft(
                tenant_id, job_id, claimed.destination, draft_ref
            )
            actual_args = _report_args(claimed.destination, draft_ref, draft_payload)
            if payload_digest(actual_args) != claimed.args_digest:
                raise ValueError("Approved payload changed.")
        except (ValueError, FileNotFoundError):
            await self._deps.repo.record_operation_outcome(
                tenant_id=tenant_id,
                operation_id=operation_id,
                fencing_token=claimed.fencing_token,
                status=OperationStatus.FAILED,
                error_message="Approved payload digest changed.",
            )
            return {
                "status": "failed",
                "operation_id": operation_id,
                "reason": "Approved payload changed.",
            }

        activity.heartbeat(f"dispatching:{operation_id}")
        try:
            res = await provider.post_message(
                tenant_id=tenant_id,
                destination=claimed.destination,
                payload=draft_payload,
                idempotency_key=claimed.provider_idempotency_key
                if provider.supports_idempotency_key
                else None,
            )
        except SimulatedLostResponseError as exc:
            # Ambiguous outcome after remote commit!
            if provider.supports_idempotency_key and claimed.provider_idempotency_key:
                queried = await provider.query_receipt(
                    tenant_id=tenant_id, idempotency_key=claimed.provider_idempotency_key
                )
                if queried and queried.receipt_id:
                    updated = await self._deps.repo.record_operation_outcome(
                        tenant_id=tenant_id,
                        operation_id=claimed.operation_id,
                        fencing_token=fencing_token,
                        status=OperationStatus.CONFIRMED,
                        provider_receipt_id=queried.receipt_id,
                    )
                    OPERATIONS_EXECUTED.labels(
                        tool=claimed.tool_name, outcome="recovered_receipt"
                    ).inc()
                    return {
                        "status": updated.status.value,
                        "receipt_id": updated.provider_receipt_id,
                        "operation_id": updated.operation_id,
                        "recovered_after_lost_response": True,
                    }

            # Non-idempotent provider or receipt unavailable -> mark UNKNOWN and require reconciliation
            await self._deps.repo.record_operation_outcome(
                tenant_id=tenant_id,
                operation_id=claimed.operation_id,
                fencing_token=fencing_token,
                status=OperationStatus.UNKNOWN,
                error_message=str(exc),
            )
            OPERATIONS_EXECUTED.labels(tool=claimed.tool_name, outcome="unknown").inc()
            return {
                "status": OperationStatus.UNKNOWN.value,
                "operation_id": claimed.operation_id,
                "reason": str(exc),
            }

        updated = await self._deps.repo.record_operation_outcome(
            tenant_id=tenant_id,
            operation_id=claimed.operation_id,
            fencing_token=fencing_token,
            status=res.outcome,
            provider_receipt_id=res.receipt_id,
            error_message=res.error_message,
        )
        OPERATIONS_EXECUTED.labels(tool=claimed.tool_name, outcome=updated.status.value).inc()
        STEP_DURATION_SECONDS.labels(stage="execute_external_write").observe(
            time.perf_counter() - t0
        )
        return {
            "status": updated.status.value,
            "receipt_id": updated.provider_receipt_id,
            "operation_id": updated.operation_id,
        }

    @activity.defn(name="commit_transition")
    async def commit_transition(self, args: dict[str, Any]) -> dict[str, Any]:
        """Persist a verified job state transition, checkpoint, and timeline entry."""
        tenant_id = str(args["tenant_id"])
        job_id = str(args["job_id"])
        transition_id = str(args["transition_id"])
        event = TransitionEvent(str(args["event"]))
        summary = str(args["summary"])
        wake_condition = args.get("wake_condition")
        has_evidence = bool(args.get("has_verified_evidence", False))
        temporal_run_id = args.get("temporal_run_id")
        step_note = args.get("completed_step")
        entity_updates = dict(args.get("entity_updates", {}))
        evidence_adds = list(args.get("evidence_adds", []))
        next_step = args.get("next_step")

        job = await self._deps.repo.get_job(tenant_id=tenant_id, job_id=job_id)
        cp = await self._deps.repo.get_latest_checkpoint(tenant_id=tenant_id, job_id=job_id)
        if job is None or cp is None:
            raise ValueError(f"Job/checkpoint not found: {tenant_id}/{job_id}")

        completed_steps = list(cp.completed_steps)
        if step_note and step_note not in completed_steps:
            completed_steps.append(str(step_note))
        merged_entities = dict(cp.entity_refs)
        merged_entities.update({str(k): str(v) for k, v in entity_updates.items()})
        merged_evidence = list(dict.fromkeys([*cp.evidence_refs, *(str(e) for e in evidence_adds)]))

        updated_cp = cp.model_copy(
            update={
                "completed_steps": completed_steps,
                "entity_refs": merged_entities,
                "evidence_refs": merged_evidence,
                "next_step": str(next_step) if next_step else cp.next_step,
                "budget_usage": cp.budget_usage.model_copy(
                    update={"steps_taken": cp.budget_usage.steps_taken + 1}
                ),
            }
        )

        new_status, new_rev = await self._deps.repo.commit_transition(
            tenant_id=tenant_id,
            job_id=job_id,
            transition_id=transition_id,
            expected_revision=job.revision,
            event=event,
            checkpoint=updated_cp,
            summary=summary,
            temporal_run_id=temporal_run_id,
            wake_condition=wake_condition,
            has_verified_evidence=has_evidence,
            timeline_payload=args.get("timeline_payload"),
        )
        return {"status": new_status.value, "revision": new_rev}

    @activity.defn(name="consolidate_memory")
    async def consolidate_memory(self, args: dict[str, Any]) -> dict[str, Any]:
        """Bounded post-completion memory consolidation (never repeats side effects on failure)."""
        tenant_id = str(args["tenant_id"])
        thread_id = str(args["thread_id"])
        principal_id = str(args.get("principal_id", "system"))
        source_event_id = str(args.get("source_event_id", "completion"))
        summary = str(args["summary"])

        rec = MemoryRecord(
            memory_id=new_id("mem"),
            tenant_id=tenant_id,
            thread_id=thread_id,
            kind=MemoryKind.EPISODE,
            owner_principal_id=principal_id,
            scope="tenant",
            content=summary,
            source_event_id=source_event_id,
            confidence=Decimal("1.000"),
            corroborated=True,
            valid_from=datetime.now(UTC),
            created_at=datetime.now(UTC),
        )
        await self._deps.repo.add_memory(rec)
        return {"memory_id": rec.memory_id}


def build_model_adapter(settings: ThreadkeepSettings) -> ModelPort:
    if settings.model_provider == "mistral" and settings.mistral_api_key:
        primary = PydanticAIMistralModelAdapter(
            api_key=settings.mistral_api_key,
            model_name=settings.mistral_nano_model,
            base_url=settings.mistral_base_url,
        )
        escalation = PydanticAIMistralModelAdapter(
            api_key=settings.mistral_api_key,
            model_name=settings.mistral_flash_model,
            base_url=settings.mistral_base_url,
        )
        return TieredModelRouter(
            primary=primary,
            escalation=escalation,
            enable_fast_path=settings.enable_deterministic_fast_path,
        )
    if settings.model_provider == "gemini" and settings.gemini_api_key:
        g_primary = PydanticAIGeminiModelAdapter(
            api_key=settings.gemini_api_key,
            model_name=settings.gemini_model,
            thinking_level=settings.gemini_thinking_level,
        )
        g_escalation = PydanticAIGeminiModelAdapter(
            api_key=settings.gemini_api_key,
            model_name=settings.gemini_model,
            thinking_level="medium",
        )
        return TieredModelRouter(
            primary=g_primary,
            escalation=g_escalation,
            enable_fast_path=settings.enable_deterministic_fast_path,
        )
    if settings.model_provider == "openai_compatible" and settings.openai_base_url:
        return PydanticAIOpenAIModelAdapter(
            model_name=settings.model_name,
            base_url=settings.openai_base_url,
            api_key=settings.openai_api_key,
        )
    return DeterministicFixtureModelAdapter()
