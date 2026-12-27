"""One server-side allowlist shared by ingress and the isolated decision worker."""

from __future__ import annotations

from typing import Literal, cast

from threadkeep_adapters.config import ThreadkeepSettings
from threadkeep_adapters.model import (
    DeterministicFixtureModelAdapter,
    PydanticAIGeminiModelAdapter,
    PydanticAIMistralModelAdapter,
    PydanticAIOpenAIModelAdapter,
)
from threadkeep_core.ports import ModelPort
from threadkeep_core.routing import DecisionChoice, DecisionRoute, DecisionTarget, ModelId


def target_model(cfg: ThreadkeepSettings, target: DecisionTarget) -> ModelPort:
    """Construct exactly one adapter, with no implicit provider substitution."""
    if decision_targets(cfg).get(target.id) != target:
        raise ValueError("The pinned model is unavailable.")
    if target.provider == "gemini":
        return PydanticAIGeminiModelAdapter(
            api_key=cfg.gemini_api_key,
            model_name=target.name,
            thinking_level=target.thinking or "low",
        )
    if target.provider == "mistral":
        return PydanticAIMistralModelAdapter(
            api_key=cfg.mistral_api_key, model_name=target.name, base_url=cfg.mistral_base_url
        )
    if target.provider == "openai_compatible":
        return PydanticAIOpenAIModelAdapter(
            api_key=cfg.openai_api_key, model_name=target.name, base_url=cfg.openai_base_url
        )
    return DeterministicFixtureModelAdapter()


def decision_targets(cfg: ThreadkeepSettings) -> dict[ModelId, DecisionTarget]:
    """Chat availability is intentionally independent of the job model policy."""
    options = [DecisionTarget(id="fixture", provider="fixture", name="fixture-deterministic-v1")]
    if (
        cfg.enable_live_decisions or cfg.model_provider == "mistral"
    ) and cfg.mistral_api_key.strip():
        options.append(
            DecisionTarget(id="mistral-nano", provider="mistral", name=cfg.mistral_nano_model)
        )
        if cfg.mistral_flash_model != cfg.mistral_nano_model:
            options.append(
                DecisionTarget(id="mistral-flash", provider="mistral", name=cfg.mistral_flash_model)
            )
    if (cfg.enable_live_decisions or cfg.model_provider == "gemini") and cfg.gemini_api_key.strip():
        level = cfg.gemini_thinking_level
        if level not in {"minimal", "low", "medium", "high"}:
            raise ValueError("Invalid Gemini thinking level.")
        options.append(
            DecisionTarget(
                id="gemini",
                provider="gemini",
                name=cfg.gemini_model,
                thinking=cast(Literal["minimal", "low", "medium", "high"], level),
            )
        )
        if level in {"minimal", "low"}:
            options.append(
                DecisionTarget(
                    id="gemini-medium", provider="gemini", name=cfg.gemini_model, thinking="medium"
                )
            )
    if (
        cfg.model_provider == "openai_compatible"
        and cfg.openai_base_url
        and cfg.model_name != "fixture-deterministic-v1"
    ):
        options.append(
            DecisionTarget(
                id="openai-compatible", provider="openai_compatible", name=cfg.model_name
            )
        )
    return {m.id: m for m in options}


def default_choice(cfg: ThreadkeepSettings) -> DecisionChoice:
    targets = decision_targets(cfg)
    economy = cfg.enable_deterministic_fast_path
    if cfg.model_provider == "gemini":
        return DecisionChoice(
            primary="gemini",
            fallback="gemini-medium" if "gemini-medium" in targets else None,
            economy=economy,
        )
    if cfg.model_provider == "mistral":
        return DecisionChoice(
            primary="mistral-nano",
            fallback="mistral-flash" if "mistral-flash" in targets else None,
            economy=economy,
        )
    if cfg.model_provider == "openai_compatible":
        return DecisionChoice(primary="openai-compatible", economy=economy)
    if cfg.model_provider != "fixture":
        raise ValueError("Unknown default job provider.")
    return DecisionChoice(primary="fixture")


def resolve_route(cfg: ThreadkeepSettings, choice: DecisionChoice | None = None) -> DecisionRoute:
    choice = choice or default_choice(cfg)
    targets = decision_targets(cfg)
    if choice.primary != "fixture" and choice.economy and not cfg.enable_deterministic_fast_path:
        if "economy" in choice.model_fields_set:
            raise ValueError("Economy is unavailable. Select full review or an offline route.")
        choice = choice.model_copy(update={"economy": False})
    try:
        return DecisionRoute(
            primary=targets[choice.primary],
            fallback=targets[choice.fallback] if choice.fallback else None,
            economy=choice.economy,
            use_memory=choice.use_memory,
        )
    except KeyError as exc:
        raise ValueError(
            "The selected decision model is unavailable. Check server settings or choose another model."
        ) from exc


def validate_route(cfg: ThreadkeepSettings, route: DecisionRoute) -> None:
    if resolve_route(cfg, route.choice()) != route:
        raise ValueError(
            "The pinned decision model changed. Choose another route for a new attempt."
        )
