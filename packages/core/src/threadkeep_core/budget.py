"""Deterministic budget enforcement and spend reservation accounting."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from threadkeep_core.models import BudgetConfig, BudgetUsage


@dataclass(frozen=True, slots=True)
class BudgetCheckResult:
    allowed: bool
    reason: str
    error_code: str | None = None


def check_step_budget(
    usage: BudgetUsage,
    config: BudgetConfig,
    *,
    estimated_call_usd: Decimal = Decimal("0.00"),
    tenant_daily_spent_usd: Decimal = Decimal("0.00"),
    active_tenant_jobs: int = 0,
) -> BudgetCheckResult:
    """Enforce per-wake steps, active wall time, daily spend, concurrency, and failure limits."""
    if usage.steps_taken >= config.max_steps_per_wake:
        return BudgetCheckResult(
            allowed=False,
            reason=f"Step budget exhausted ({usage.steps_taken}/{config.max_steps_per_wake}).",
            error_code="STEP_BUDGET_EXHAUSTED",
        )

    if usage.active_seconds_elapsed >= Decimal(config.max_active_seconds):
        return BudgetCheckResult(
            allowed=False,
            reason=(
                f"Active execution time budget exhausted "
                f"({usage.active_seconds_elapsed}s/{config.max_active_seconds}s)."
            ),
            error_code="WALL_TIME_EXHAUSTED",
        )

    if usage.consecutive_identical_failures > config.max_identical_transient_retries:
        return BudgetCheckResult(
            allowed=False,
            reason=(
                f"Identical transient failure limit exceeded "
                f"({usage.consecutive_identical_failures}/{config.max_identical_transient_retries})."
            ),
            error_code="TRANSIENT_FAILURE_LIMIT",
        )

    if active_tenant_jobs > config.max_concurrent_jobs:
        return BudgetCheckResult(
            allowed=False,
            reason=(
                f"Tenant concurrency limit exceeded "
                f"({active_tenant_jobs}/{config.max_concurrent_jobs})."
            ),
            error_code="CONCURRENCY_LIMIT_EXCEEDED",
        )

    projected_daily = (
        tenant_daily_spent_usd + usage.reserved_usd + usage.unknown_charge_usd + estimated_call_usd
    )
    if projected_daily > config.daily_tenant_spend_usd:
        return BudgetCheckResult(
            allowed=False,
            reason=(
                f"Daily tenant spend limit would be exceeded "
                f"({projected_daily:.4f} > {config.daily_tenant_spend_usd:.4f} USD)."
            ),
            error_code="DAILY_SPEND_EXCEEDED",
        )

    return BudgetCheckResult(allowed=True, reason="Within budget.")


def reserve_spend(usage: BudgetUsage, amount_usd: Decimal) -> BudgetUsage:
    """Atomically add a conservative spend reservation before inference."""
    return usage.model_copy(update={"reserved_usd": usage.reserved_usd + amount_usd})


def reconcile_spend(
    usage: BudgetUsage,
    *,
    reserved_usd: Decimal,
    actual_usd: Decimal | None,
) -> BudgetUsage:
    """Reconcile actual usage; retain conservative reservation as unknown charge if ambiguous."""
    remaining_reserved = max(Decimal("0"), usage.reserved_usd - reserved_usd)
    if actual_usd is None:
        return usage.model_copy(
            update={
                "reserved_usd": remaining_reserved,
                "unknown_charge_usd": usage.unknown_charge_usd + reserved_usd,
            }
        )
    return usage.model_copy(
        update={
            "reserved_usd": remaining_reserved,
            "actual_usd": usage.actual_usd + actual_usd,
        }
    )
