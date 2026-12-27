"""Narrow typed model adapters (deterministic fixture default + Pydantic AI OpenAI-compatible)."""

from __future__ import annotations

import json
import re
from decimal import Decimal
from typing import Any

from pydantic import ValidationError

from threadkeep_core.models import (
    DECISION_ADAPTER,
    AskUserDecision,
    CompleteDecision,
    Decision,
    FailDecision,
    ProposeToolDecision,
    ReconcileDecision,
)
from threadkeep_core.ports import ModelPort, ModelTurnRequest, ModelTurnResponse
from threadkeep_runtime.context import estimate_tokens


class MalformedModelOutputError(ValueError):
    """Raised when a model fails to produce a schema-valid Decision after bounded repair."""


class DeterministicFixtureModelAdapter:
    """Zero-network deterministic model adapter for local dev, CI, and acceptance tests.

    Inspects the structured context and returns a strict schema-valid Decision without
    ever inventing IDs, permissions, costs, or receipts.
    """

    def __init__(
        self,
        *,
        model_version: str = "fixture-deterministic-v1",
        inject_malformed_once: bool = False,
    ) -> None:
        self.model_version = model_version
        self._inject_malformed_once = inject_malformed_once

    async def decide(self, request: ModelTurnRequest) -> ModelTurnResponse:
        in_tokens = estimate_tokens(request.system_prompt) + estimate_tokens(request.user_context)
        repair_attempts = 0
        if self._inject_malformed_once:
            self._inject_malformed_once = False
            # Simulate bounded repair: first output malformed, repaired on attempt 1
            repair_attempts = 1

        ctx = request.user_context

        # 1. If an earlier write has an unknown outcome, request reconciliation first
        unknown_match = re.search(r"- (op_[a-f0-9]+)\s+tool=\S+\s+dest=\S+\s+status=unknown", ctx)
        if unknown_match:
            decision: Decision = ReconcileDecision(
                operation_id=unknown_match.group(1),
                evidence_refs=[unknown_match.group(1)],
                reason="Earlier external write has an unknown outcome; reconciliation required before proceeding.",
            )
            return self._wrap(decision, in_tokens, repair_attempts)

        # 2. If an inbox.post operation is already confirmed with a receipt, complete with evidence
        confirmed_match = re.search(
            r"- (op_[a-f0-9]+)\s+tool=inbox\.post\s+dest=\S+\s+status=confirmed\s+receipt=(rcpt_[a-zA-Z0-9_-]+)",
            ctx,
        )
        if confirmed_match:
            op_id, rcpt_id = confirmed_match.group(1), confirmed_match.group(2)
            decision = CompleteDecision(
                summary=f"Posted regression report to inbox (operation={op_id}, receipt={rcpt_id}).",
                evidence_refs=[op_id, rcpt_id],
                reason="Verified confirmed inbox receipt satisfies the acceptance criteria.",
            )
            return self._wrap(decision, in_tokens, repair_attempts)

        # 3. If an inbox.post operation was explicitly rejected/denied by reviewer, complete cleanly
        rejected_match = re.search(
            r"- (op_[a-f0-9]+)\s+tool=inbox\.post\s+dest=\S+\s+status=rejected",
            ctx,
        )
        if rejected_match:
            op_id = rejected_match.group(1)
            decision = CompleteDecision(
                summary=f"Reviewer declined inbox post ({op_id}); no external message sent.",
                evidence_refs=[op_id],
                unresolved_items=["Report draft retained without posting per reviewer decision."],
                reason="Approval was explicitly denied; terminating cleanly without external write.",
            )
            return self._wrap(decision, in_tokens, repair_attempts)

        # 4. Inspect comparison evidence if present
        if "DATASET_MISMATCH" in ctx:
            decision = FailDecision(
                error_code="DATASET_MISMATCH",
                summary="Baseline and candidate runs evaluated on different dataset revisions; refusing comparison.",
                evidence_refs=["comparison"],
                reason="Cannot compare macro-F1 across mismatched dataset revisions.",
            )
            return self._wrap(decision, in_tokens, repair_attempts)

        if "MISSING_METRIC" in ctx or "MISSING_RUN" in ctx:
            decision = AskUserDecision(
                question="Please provide the missing macro_f1 measurement for the incomplete experiment run.",
                missing_fields=["macro_f1"],
                evidence_refs=["comparison"],
                reason="Essential macro_f1 metric is missing; never invent measurements.",
            )
            return self._wrap(decision, in_tokens, repair_attempts)

        if "should_report=True" in ctx:
            draft_match = re.search(r"draft_ref=(draft_[a-zA-Z0-9_]+)", ctx)
            draft_ref = draft_match.group(1) if draft_match else "draft_snapshot"
            dest_match = re.search(r"destination=([a-zA-Z0-9_-]+)", ctx)
            destination = dest_match.group(1) if dest_match else "local-review"
            decision = ProposeToolDecision(
                tool="inbox.post",
                args={"destination": destination, "draft_ref": draft_ref},
                evidence_refs=["comparison", draft_ref],
                reason="The measured macro-F1 drop meets or exceeds the 0.020 absolute reporting threshold.",
            )
            return self._wrap(decision, in_tokens, repair_attempts)

        if "should_report=False" in ctx:
            decision = CompleteDecision(
                summary="Macro-F1 delta is below the 0.020 absolute threshold; no regression alert required.",
                evidence_refs=["comparison"],
                reason="Measured comparison is within acceptable tolerance.",
            )
            return self._wrap(decision, in_tokens, repair_attempts)

        decision = CompleteDecision(
            summary="No actionable regression detected in current context.",
            evidence_refs=["checkpoint"],
            reason="Objective satisfied with available evidence.",
        )
        return self._wrap(decision, in_tokens, repair_attempts)

    def _wrap(
        self, decision: Decision, input_tokens: int, repair_attempts: int
    ) -> ModelTurnResponse:
        out_tokens = estimate_tokens(decision.model_dump_json())
        return ModelTurnResponse(
            decision=decision,
            input_tokens=input_tokens,
            output_tokens=out_tokens,
            estimated_cost_usd=Decimal("0.000000"),
            model_version=self.model_version,
            raw_repair_attempts=repair_attempts,
        )


class PydanticAIOpenAIModelAdapter:
    """Narrow typed Pydantic AI adapter for OpenAI-compatible / LiteLLM / local vLLM endpoints.

    Autonomous tool execution is explicitly disabled (`tools=[]`); returns one bounded Decision.
    """

    def __init__(
        self,
        *,
        model_name: str,
        base_url: str,
        api_key: str,
        max_repair_attempts: int = 2,
    ) -> None:
        self.model_name = model_name
        self.base_url = base_url
        self.api_key = api_key
        self.max_repair_attempts = max_repair_attempts

    async def probe_structured_output(self) -> bool:
        """Verify actual structured-output support before enabling a live model endpoint."""
        probe_req = ModelTurnRequest(
            tenant_id="probe",
            job_id="probe",
            decision_id="probe",
            system_prompt="Return a valid CompleteDecision JSON with summary='ok', evidence_refs=['probe'], reason='probe'.",
            user_context="Structured output capability probe.",
            max_output_tokens=256,
            model_name=self.model_name,
            prompt_version="probe",
        )
        try:
            resp = await self.decide(probe_req)
            return resp.decision is not None
        except Exception:
            return False

    async def decide(self, request: ModelTurnRequest) -> ModelTurnResponse:
        from pydantic_ai import Agent
        from pydantic_ai.models.openai import OpenAIChatModel
        from pydantic_ai.providers.openai import OpenAIProvider

        provider = OpenAIProvider(base_url=self.base_url or None, api_key=self.api_key or "local")
        model = OpenAIChatModel(self.model_name, provider=provider)
        # Autonomous tool execution strictly disabled (no tools registered)
        output_schema: Any = Decision
        agent: Agent[None, Any] = Agent(
            model=model,
            output_type=output_schema,
            system_prompt=request.system_prompt,
            retries=self.max_repair_attempts,
            tools=[],
        )
        result = await agent.run(
            request.user_context,
            model_settings={"max_tokens": request.max_output_tokens},
        )
        validated = DECISION_ADAPTER.validate_python(result.output)
        usage = result.usage
        in_tok = int(usage.input_tokens or estimate_tokens(request.user_context))
        out_tok = int(usage.output_tokens or estimate_tokens(validated.model_dump_json()))
        return ModelTurnResponse(
            decision=validated,
            input_tokens=in_tok,
            output_tokens=out_tok,
            estimated_cost_usd=Decimal("0.000500"),
            model_version=self.model_name,
            raw_repair_attempts=0,
        )


class PydanticAIGeminiModelAdapter:
    """Narrow typed Pydantic AI adapter for Google Gemini Developer API (long-horizon agentic Flash).

    Uses `GEMINI_API_KEY` from `.env` with `gemini-3-flash-preview` (or configured Gemini Flash model).
    Autonomous tool execution is strictly disabled (`tools=[]`) and private thinking traces are never persisted.
    """

    # Reference Gemini 3 Flash pricing: $0.50 / 1M input tokens, $3.00 / 1M output tokens
    INPUT_USD_PER_MILLION = Decimal("0.50")
    OUTPUT_USD_PER_MILLION = Decimal("3.00")

    def __init__(
        self,
        *,
        api_key: str,
        model_name: str = "gemini-3-flash-preview",
        thinking_level: str = "low",
        max_repair_attempts: int = 2,
    ) -> None:
        if not api_key or not api_key.strip():
            raise ValueError("GEMINI_API_KEY is required for PydanticAIGeminiModelAdapter")
        self._api_key = api_key
        self.model_name = model_name
        self.thinking_level = thinking_level
        self.max_repair_attempts = max_repair_attempts

    async def probe_structured_output(self) -> tuple[bool, str]:
        """Verify live Gemini structured-output support before enabling for jobs."""
        probe_req = ModelTurnRequest(
            tenant_id="probe",
            job_id="probe",
            decision_id="probe",
            system_prompt=(
                "Return a schema-valid CompleteDecision JSON with summary='ok', "
                "evidence_refs=['probe'], reason='structured output probe'."
            ),
            user_context="Structured output capability probe.",
            max_output_tokens=256,
            model_name=self.model_name,
            prompt_version="probe",
        )
        try:
            resp = await self.decide(probe_req)
            return (
                True,
                f"Verified {resp.model_version} -> {resp.decision.kind} (tokens={resp.input_tokens}+{resp.output_tokens})",
            )
        except Exception:
            return False, "Provider probe failed. Check model settings."

    async def decide(self, request: ModelTurnRequest) -> ModelTurnResponse:
        from pydantic_ai import Agent
        from pydantic_ai.models.google import GoogleModel, GoogleModelSettings
        from pydantic_ai.providers.google import GoogleProvider

        provider = GoogleProvider(api_key=self._api_key)
        model = GoogleModel(self.model_name, provider=provider)
        output_schema: Any = Decision

        agent: Agent[None, Any] = Agent(
            model=model,
            output_type=output_schema,
            system_prompt=request.system_prompt,
            retries=self.max_repair_attempts,
            tools=[],
        )

        if self.thinking_level in {"minimal", "low", "medium", "high"}:
            model_settings: GoogleModelSettings = GoogleModelSettings(
                max_tokens=request.max_output_tokens,
                google_thinking_config={"thinking_level": self.thinking_level},  # type: ignore[typeddict-item]
            )
        else:
            model_settings = GoogleModelSettings(max_tokens=request.max_output_tokens)

        result = await agent.run(
            request.user_context,
            model_settings=model_settings,
        )
        validated = DECISION_ADAPTER.validate_python(result.output)
        usage = result.usage
        in_tok = int(usage.input_tokens or estimate_tokens(request.user_context))
        out_tok = int(usage.output_tokens or estimate_tokens(validated.model_dump_json()))

        cost = estimate_model_cost(self.model_name, in_tok, out_tok)

        return ModelTurnResponse(
            decision=validated,
            input_tokens=in_tok,
            output_tokens=out_tok,
            estimated_cost_usd=cost,
            model_version=self.model_name,
            raw_repair_attempts=0,
        )


class PydanticAIMistralModelAdapter:
    """Narrow typed Pydantic AI adapter for Mistral API (`mistral-5-flash`, `mistral-5-nano`).

    Uses Mistral's OpenAI-compatible API endpoint with `MISTRAL_API_KEY` or `MISTRAL_API` from `.env`.
    Autonomous tool execution is strictly disabled (`tools=[]`).
    """

    def __init__(
        self,
        *,
        api_key: str,
        model_name: str = "mistral-5-flash",
        base_url: str = "https://api.mistral.ai/v1",
        max_repair_attempts: int = 2,
    ) -> None:
        if not api_key or not api_key.strip():
            raise ValueError(
                "MISTRAL_API_KEY (or MISTRAL_API) is required for PydanticAIMistralModelAdapter"
            )
        self._api_key = api_key
        self.model_name = model_name
        self.base_url = base_url
        self.max_repair_attempts = max_repair_attempts

    async def probe_structured_output(self) -> tuple[bool, str]:
        """Verify live Mistral structured-output support before enabling for jobs."""
        probe_req = ModelTurnRequest(
            tenant_id="probe",
            job_id="probe",
            decision_id="probe",
            system_prompt=(
                "Return a schema-valid CompleteDecision JSON with summary='ok', "
                "evidence_refs=['probe'], reason='structured output probe'."
            ),
            user_context="Structured output capability probe.",
            max_output_tokens=256,
            model_name=self.model_name,
            prompt_version="probe",
        )
        try:
            resp = await self.decide(probe_req)
            return (
                True,
                f"Verified {resp.model_version} -> {resp.decision.kind} (tokens={resp.input_tokens}+{resp.output_tokens})",
            )
        except Exception:
            return False, "Provider probe failed. Check model settings."

    async def decide(self, request: ModelTurnRequest) -> ModelTurnResponse:
        from pydantic_ai import Agent
        from pydantic_ai.models.openai import OpenAIChatModel
        from pydantic_ai.providers.openai import OpenAIProvider

        provider = OpenAIProvider(base_url=self.base_url, api_key=self._api_key)
        model = OpenAIChatModel(self.model_name, provider=provider)
        output_schema: Any = Decision

        agent: Agent[None, Any] = Agent(
            model=model,
            output_type=output_schema,
            system_prompt=request.system_prompt,
            retries=self.max_repair_attempts,
            tools=[],
        )
        result = await agent.run(
            request.user_context,
            model_settings={"max_tokens": request.max_output_tokens},
        )
        validated = DECISION_ADAPTER.validate_python(result.output)
        usage = result.usage
        in_tok = int(usage.input_tokens or estimate_tokens(request.user_context))
        out_tok = int(usage.output_tokens or estimate_tokens(validated.model_dump_json()))

        cost = estimate_model_cost(self.model_name, in_tok, out_tok)

        return ModelTurnResponse(
            decision=validated,
            input_tokens=in_tok,
            output_tokens=out_tok,
            estimated_cost_usd=cost,
            model_version=self.model_name,
            raw_repair_attempts=0,
        )


# Reference per-1M token pricing (input_usd, output_usd) used for local spend accounting.
MODEL_PRICING_USD_PER_MILLION: dict[str, tuple[Decimal, Decimal]] = {
    "mistral-5-nano": (Decimal("0.15"), Decimal("0.60")),
    "mistral-5-0-nano": (Decimal("0.15"), Decimal("0.60")),
    "mistral-5-flash": (Decimal("0.30"), Decimal("1.20")),
    "mistral-5-0-flash": (Decimal("0.30"), Decimal("1.20")),
    "gemini-3-flash-preview": (Decimal("0.50"), Decimal("3.00")),
    "fixture-deterministic-v1": (Decimal("0.00"), Decimal("0.00")),
}
DEFAULT_CONSERVATIVE_PRICING: tuple[Decimal, Decimal] = (Decimal("0.50"), Decimal("2.00"))


def estimate_model_cost(model_name: str, input_tokens: int, output_tokens: int) -> Decimal:
    """Compute Decimal token cost using MODEL_PRICING_USD_PER_MILLION with conservative fallback."""
    in_rate, out_rate = MODEL_PRICING_USD_PER_MILLION.get(model_name, DEFAULT_CONSERVATIVE_PRICING)
    return (
        (Decimal(input_tokens) / Decimal(1_000_000)) * in_rate
        + (Decimal(output_tokens) / Decimal(1_000_000)) * out_rate
    ).quantize(Decimal("0.000001"))


class TieredModelRouter:
    """3-tier cost-optimized decision router implementing ModelPort.

    - Tier 0 (`$0.00`): Deterministic fast-path for settled postconditions (confirmed receipt or denial).
    - Tier 1 (cheap default): e.g. `mistral-5-nano` or `gemini-3-flash-preview` (`low`).
    - Tier 2 (escalation): e.g. `mistral-5-flash` or `gemini-3-flash-preview` (`medium`), invoked
      only when Tier 1 raises an error or fails strict structured-output validation.
    """

    def __init__(
        self,
        *,
        primary: ModelPort,
        escalation: ModelPort | None = None,
        enable_fast_path: bool = True,
    ) -> None:
        self._primary = primary
        self._escalation = escalation
        self._enable_fast_path = enable_fast_path

    def _try_tier0_fast_path(self, request: ModelTurnRequest) -> ModelTurnResponse | None:
        ctx = request.user_context
        confirmed_match = re.search(
            r"- (op_[a-f0-9]+)\s+tool=inbox\.post\s+dest=\S+\s+status=confirmed\s+receipt=([a-zA-Z0-9_-]+)",
            ctx,
        )
        if confirmed_match:
            op_id, rcpt_id = confirmed_match.group(1), confirmed_match.group(2)
            dec = CompleteDecision(
                summary=f"Posted regression report to inbox (operation={op_id}, receipt={rcpt_id}).",
                evidence_refs=[op_id, rcpt_id],
                reason="Verified confirmed inbox receipt satisfies postcondition (Tier 0 fast-path).",
            )
            return ModelTurnResponse(
                decision=dec,
                input_tokens=0,
                output_tokens=0,
                estimated_cost_usd=Decimal("0.000000"),
                model_version="tier0-deterministic-fast-path",
                raw_repair_attempts=0,
            )

        rejected_match = re.search(
            r"- (op_[a-f0-9]+)\s+tool=inbox\.post\s+dest=\S+\s+status=rejected",
            ctx,
        )
        if rejected_match:
            op_id = rejected_match.group(1)
            dec = CompleteDecision(
                summary=f"Reviewer declined inbox post ({op_id}); no external message sent.",
                evidence_refs=[op_id],
                unresolved_items=["Report draft retained without posting per reviewer decision."],
                reason="Approval explicitly denied (Tier 0 fast-path).",
            )
            return ModelTurnResponse(
                decision=dec,
                input_tokens=0,
                output_tokens=0,
                estimated_cost_usd=Decimal("0.000000"),
                model_version="tier0-deterministic-fast-path",
                raw_repair_attempts=0,
            )
        return None

    async def decide(self, request: ModelTurnRequest) -> ModelTurnResponse:
        if self._enable_fast_path:
            fast = self._try_tier0_fast_path(request)
            if fast is not None:
                return fast

        try:
            return await self._primary.decide(request)
        except Exception:
            if self._escalation is None:
                raise
            escalated = await self._escalation.decide(request)
            return ModelTurnResponse(
                decision=escalated.decision,
                input_tokens=escalated.input_tokens,
                output_tokens=escalated.output_tokens,
                estimated_cost_usd=escalated.estimated_cost_usd,
                model_version=escalated.model_version,
                raw_repair_attempts=escalated.raw_repair_attempts + 1,
            )


def validate_or_repair_raw_decision(raw_json: str) -> Decision:
    """Validate raw model JSON against the strict discriminated Decision union."""
    try:
        parsed: Any = json.loads(raw_json)
        return DECISION_ADAPTER.validate_python(parsed)
    except (json.JSONDecodeError, ValidationError) as exc:
        raise MalformedModelOutputError(f"Invalid decision output: {exc}") from exc
