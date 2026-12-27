"""Public job routing options, provider authorization and concurrency-safe edits."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from threadkeep_adapters.config import ThreadkeepSettings
from threadkeep_adapters.model import MODEL_PRICING_USD_PER_MILLION
from threadkeep_adapters.repositories import OptimisticConcurrencyError, ThreadkeepRepository
from threadkeep_adapters.routing import (
    decision_targets,
    default_choice,
    resolve_route,
    validate_route,
)
from threadkeep_core.models import JobRecord, Principal
from threadkeep_core.routing import DecisionChoice, DecisionRoute, DecisionTarget


class RouteUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision_route: DecisionChoice
    expected_revision: int = Field(ge=0)
    expected_route_revision: int = Field(ge=0)


class ModelOption(DecisionTarget):
    input_per_million: str | None = None
    output_per_million: str | None = None


class DecisionCatalog(BaseModel):
    models: list[ModelOption]
    default: DecisionChoice
    economy_available: bool
    memory_available: bool
    memory_writable: bool


def authorize_route(
    cfg: ThreadkeepSettings,
    user: Principal,
    choice: DecisionChoice | None,
    *,
    inherited: DecisionRoute | None = None,
) -> DecisionRoute:
    try:
        if choice is None and inherited is not None:
            validate_route(cfg, inherited)
            route = inherited
        else:
            route = resolve_route(cfg, choice)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if route.live and "jobs:live" not in user.scopes:
        raise HTTPException(403, "Live decisions require jobs:live access.")
    if route.use_memory and "memory:read" not in user.scopes:
        raise HTTPException(403, "Memory requires memory:read access.")
    return route


def install_routes(
    app: FastAPI,
    cfg: ThreadkeepSettings,
    repo: ThreadkeepRepository,
    require_scope: Callable[[str], Any],
) -> None:
    @app.get("/v1/decision-models")
    async def catalog(user: Principal = Depends(require_scope("jobs:read"))) -> DecisionCatalog:
        options = []
        for target in decision_targets(cfg).values():
            if target.provider != "fixture" and "jobs:live" not in user.scopes:
                continue
            prices = MODEL_PRICING_USD_PER_MILLION.get(target.name)
            options.append(
                ModelOption(
                    **target.model_dump(),
                    input_per_million=str(prices[0]) if prices else None,
                    output_per_million=str(prices[1]) if prices else None,
                )
            )
        default = default_choice(cfg)
        if default.primary not in {m.id for m in options}:
            default = DecisionChoice(primary="fixture")
        return DecisionCatalog(
            models=options,
            default=default,
            economy_available=cfg.enable_deterministic_fast_path,
            memory_available="memory:read" in user.scopes,
            memory_writable="memory:write" in user.scopes,
        )

    @app.put("/v1/jobs/{job_id}/decision-route")
    async def change_route(
        job_id: str, body: RouteUpdate, user: Principal = Depends(require_scope("jobs:write"))
    ) -> JobRecord:
        route = authorize_route(cfg, user, body.decision_route)
        try:
            return await repo.change_decision_route(
                tenant_id=user.tenant_id,
                job_id=job_id,
                principal_id=user.principal_id,
                route=route,
                expected_revision=body.expected_revision,
                expected_route_revision=body.expected_route_revision,
            )
        except OptimisticConcurrencyError as exc:
            raise HTTPException(409, str(exc)) from exc
