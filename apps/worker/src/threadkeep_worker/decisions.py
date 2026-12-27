"""Pinned, tenant-scoped inference. Runs only inside the decide_step model activity."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from decimal import Decimal
from typing import Any

from threadkeep_adapters.attempts import DecisionLedger, Step
from threadkeep_adapters.config import ThreadkeepSettings
from threadkeep_adapters.model import MalformedModelOutputError, estimate_model_cost
from threadkeep_adapters.recall import MemoryRecall
from threadkeep_adapters.repositories import ThreadkeepRepository
from threadkeep_adapters.routing import resolve_route, target_model, validate_route
from threadkeep_core.models import (
    Decision,
    ExperimentComparisonResult,
    FailDecision,
    MemoryRecord,
    ProposeToolDecision,
)
from threadkeep_core.policy import redact_secrets
from threadkeep_core.ports import ModelTurnRequest, ModelTurnResponse, PendingReport
from threadkeep_core.routing import DecisionRoute
from threadkeep_runtime.context import assemble_context
from threadkeep_runtime.decisions import check_decision, local_decision, review_context
from threadkeep_runtime.prompts import load_prompt


def _local(decision: Decision, version: str = "tier0-deterministic-fast-path") -> ModelTurnResponse:
    return ModelTurnResponse(
        decision=decision,
        model_version=version,
        input_tokens=0,
        output_tokens=0,
        estimated_cost_usd=Decimal(0),
        raw_repair_attempts=0,
    )


def _failure(code: str, message: str) -> ModelTurnResponse:
    return _local(FailDecision(error_code=code, summary=message, reason=message), "decision-policy")


def _failure_outcome(exc: Exception) -> str:
    # Sent requests with no definite response may be billable. A lost response is never retried.
    from pydantic import ValidationError
    from pydantic_ai.exceptions import ModelHTTPError, UnexpectedModelBehavior

    if isinstance(exc, ModelHTTPError):
        if exc.status_code in {400, 401, 403, 404, 422, 429}:
            return "rejected"
        if exc.status_code >= 500:
            return "unavailable"
    if isinstance(exc, UnexpectedModelBehavior | ValidationError | MalformedModelOutputError):
        return "invalid"
    return "interrupted"


class DecisionRunner:
    def __init__(
        self,
        cfg: ThreadkeepSettings,
        repo: ThreadkeepRepository,
        recall: MemoryRecall | None = None,
    ) -> None:
        self.recall = recall or MemoryRecall(repo, cfg)
        self.cfg = cfg
        self.repo = repo
        self.ledger = DecisionLedger(repo.database)

    async def _cached(self, step: Step) -> dict[str, Any] | None:
        saved = await self.repo.get_decision(
            tenant_id=step.tenant, job_id=step.job, decision_id=step.decision
        )
        if saved:
            return {
                "decision": saved["decision"],
                "model_version": saved["model_version"],
                "cache_hit": True,
                "compacted": False,
            }
        return None

    async def _save_local(
        self, step: Step, result: ModelTurnResponse, *, source: str = "local"
    ) -> dict[str, Any]:
        row = await self.ledger.finish(
            step, result=result, source=source, prompt_version="rules-v2"
        )
        assert row
        return {**row, "cache_hit": False, "compacted": False}

    async def run(self, args: dict[str, Any]) -> dict[str, Any]:
        step = Step(
            args["tenant_id"], args["job_id"], args["decision_id"], int(args.get("step_index", 0))
        )
        if cached := await self._cached(step):
            return cached
        cp, pin, owner, ops = await self.repo.decision_state(tenant_id=step.tenant, job_id=step.job)
        comparison = (
            ExperimentComparisonResult.model_validate(args["comparison"])
            if args.get("comparison")
            else None
        )
        # Receipts are authoritative, even if credentials vanished between approval and delivery.
        if ops and (settled := local_decision(ops, comparison, economy=False)):
            return await self._save_local(step, _local(settled))
        try:
            route = pin or resolve_route(self.cfg)
            validate_route(self.cfg, route)
        except ValueError:
            return await self._save_local(
                step,
                _failure(
                    "ROUTE_UNAVAILABLE",
                    "A selected model is no longer available. Retry with a configured route.",
                ),
                source="policy",
            )
        economy = (self.cfg.enable_deterministic_fast_path and route.economy) or not route.live
        if fast := local_decision(ops, comparison, economy=economy):
            return await self._save_local(step, _local(fast))
        report = None
        if (
            comparison
            and comparison.comparable
            and comparison.should_report
            and args.get("draft_ref")
        ):
            report = PendingReport(draft_ref=args["draft_ref"], destination=args["destination"])
        if report and comparison and not route.live:
            proposal = ProposeToolDecision(
                tool="inbox.post",
                args={"destination": report.destination, "draft_ref": report.draft_ref},
                evidence_refs=["comparison", report.draft_ref],
                reason=f"The macro-F1 drop of {comparison.macro_f1_drop} meets the {comparison.threshold} threshold.",
            )
            return await self._save_local(
                step, _local(proposal, route.primary.name), source="fixture"
            )

        # Keep the durable operator input intact. Send only a filtered copy to the
        # ranker and both decision providers, before compact JSON serialization.
        if route.live:
            cp = cp.model_copy(update={"objective": redact_secrets(cp.objective)})
        memories: list[MemoryRecord] = []
        if route.use_memory and route.live:
            memories = await self.recall.for_prompt(
                tenant_id=step.tenant,
                principal_id=owner,
                shared_only=True,
                query=cp.objective,
            )
        answer = args.get("clarification")
        clarification = (
            {k: redact_secrets(str(answer[k]))[:1200] for k in ("question", "answer")}
            if answer
            else None
        )
        compact = bool(report and economy)
        if compact and report and comparison:
            context = review_context(cp, comparison, report, memories, clarification)
        else:
            context = assemble_context(
                system_prompt=load_prompt("decision", "v2"),
                policy=self.cfg.to_policy_config(),
                checkpoint=cp,
                evidence={k: str(v) for k, v in args.get("evidence_summary", {}).items()},
                recent_turns=[f"Review {k}: {v}" for k, v in (clarification or {}).items()],
                memories=memories,
                operations=ops,
                reserved_output_tokens=cp.budget_config.max_output_tokens_per_call,
            )
        request = ModelTurnRequest(
            tenant_id=step.tenant,
            job_id=step.job,
            decision_id=step.decision,
            system_prompt=context.system_prompt,
            user_context=context.user_context,
            max_output_tokens=context.reserved_output_tokens,
            model_name=route.primary.name,
            prompt_version="review-v2" if compact else "decision-v2",
            pending_report=report if compact else None,
        )
        if not route.live:
            # Compatibility with activities already scheduled before typed comparisons.
            response = await target_model(self.cfg, route.primary).decide(request)
            return await self._save_local(step, response, source="fixture")
        return await self._live(
            step,
            route,
            request,
            comparison,
            report,
            len(memories) if compact or not context.compacted else 0,
            cp.budget_config.daily_tenant_spend_usd,
        )

    async def _live(
        self,
        step: Step,
        route: DecisionRoute,
        request: ModelTurnRequest,
        comparison: ExperimentComparisonResult | None,
        report: PendingReport | None,
        memory_count: int,
        daily_limit: Decimal,
    ) -> dict[str, Any]:
        for number, target in enumerate(route.targets, 1):
            # Account for structure and thinking even when a compact review has a smaller answer.
            reserve = max(
                Decimal("0.010000"),
                estimate_model_cost(
                    target.name,
                    len(request.system_prompt.encode()) + len(request.user_context.encode()) + 4096,
                    request.max_output_tokens,
                ),
            )
            while True:
                claim = await self.ledger.claim(
                    step, number, target, daily_limit=daily_limit, reserve=reserve
                )
                if claim.outcome != "pending":
                    break
                # Only duplicate deliveries wait. The reservation is fenced at 30 seconds.
                await asyncio.sleep(0.25)
            if claim.outcome == "complete":
                saved = await self._cached(step)
                assert saved
                return saved
            if claim.outcome == "budget":
                return await self._save_local(
                    step,
                    _failure(
                        "BUDGET_EXHAUSTED",
                        "The remaining daily budget cannot cover the next request.",
                    ),
                    source="policy",
                )
            outcome = claim.outcome
            if claim.reservation_id:
                billed = None
                inputs: int | None = None
                outputs: int | None = None
                try:
                    async with asyncio.timeout(22):
                        response = await target_model(self.cfg, target).decide(
                            replace(request, model_name=target.name)
                        )
                except asyncio.CancelledError:
                    await asyncio.shield(
                        self.ledger.finish(
                            step, reservation_id=claim.reservation_id, outcome="interrupted"
                        )
                    )
                    raise
                except Exception as exc:
                    outcome = _failure_outcome(exc)
                    if outcome == "rejected":
                        billed = Decimal(0)
                    elif isinstance(exc, MalformedModelOutputError):
                        inputs, outputs = exc.input_tokens or None, exc.output_tokens or None
                        if inputs and outputs:
                            billed = estimate_model_cost(target.name, inputs, outputs)
                else:
                    inputs, outputs = response.input_tokens, response.output_tokens
                    billed = response.estimated_cost_usd if response.usage_known else None
                    try:
                        decision = check_decision(response.decision, comparison, report)
                    except ValueError:
                        outcome = "invalid"
                    else:
                        row = await self.ledger.finish(
                            step,
                            reservation_id=claim.reservation_id,
                            result=replace(response, decision=decision),
                            billed=billed,
                            source="primary" if number == 1 else "fallback",
                            prompt_version=request.prompt_version,
                            memory_count=memory_count,
                        )
                        assert row
                        return {
                            **row,
                            "cache_hit": False,
                            "compacted": request.pending_report is not None,
                        }
                await self.ledger.finish(
                    step,
                    reservation_id=claim.reservation_id,
                    outcome=outcome,
                    billed=billed,
                    input_tokens=inputs,
                    output_tokens=outputs,
                )
            if outcome not in {"invalid", "unavailable", "rejected"}:
                return await self._save_local(
                    step,
                    _failure(
                        "UNCERTAIN_INFERENCE",
                        "Model response interrupted. The charge is unknown. Check usage before retrying.",
                    ),
                    source="policy",
                )
        return await self._save_local(
            step,
            _failure(
                "NO_VALID_DECISION",
                "No selected model returned a usable decision. Inspect attempts before retrying.",
            ),
            source="policy",
        )
