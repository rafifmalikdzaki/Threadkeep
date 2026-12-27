"""Unit tests for TieredModelRouter, pricing calculations, and extended CLI commands."""

from __future__ import annotations

from decimal import Decimal

import pytest
from typer.testing import CliRunner

from threadkeep_adapters import TieredModelRouter, estimate_model_cost
from threadkeep_cli.main import app as cli_app
from threadkeep_core import CompleteDecision
from threadkeep_core.ports import ModelTurnRequest, ModelTurnResponse


class _FakeModel:
    def __init__(self, name: str, *, fail: bool = False) -> None:
        self.name = name
        self.fail = fail
        self.calls = 0

    async def decide(self, request: ModelTurnRequest) -> ModelTurnResponse:
        _ = request
        self.calls += 1
        if self.fail:
            raise RuntimeError(f"{self.name} simulated failure")
        return ModelTurnResponse(
            decision=CompleteDecision(
                summary=f"ok from {self.name}",
                evidence_refs=["comparison"],
                reason="fake ok",
            ),
            input_tokens=100,
            output_tokens=20,
            estimated_cost_usd=estimate_model_cost(self.name, 100, 20),
            model_version=self.name,
        )


def _req(ctx: str) -> ModelTurnRequest:
    return ModelTurnRequest(
        tenant_id="t1",
        job_id="j1",
        decision_id="d1",
        system_prompt="You are Threadkeep.",
        user_context=ctx,
        max_output_tokens=256,
        model_name="router",
        prompt_version="decision-v1",
    )


@pytest.mark.unit
async def test_tiered_router_tier0_fast_path_costs_zero() -> None:
    t1 = _FakeModel("mistral-5-nano")
    t2 = _FakeModel("mistral-5-flash")
    router = TieredModelRouter(primary=t1, escalation=t2, enable_fast_path=True)

    ctx = (
        "[CHECKPOINT_AND_ANCHORS]\noperations:\n"
        "- op_0123456789abcdef tool=inbox.post dest=local-review status=confirmed receipt=rcpt_abc123\n"
    )
    resp = await router.decide(_req(ctx))
    assert resp.model_version == "tier0-deterministic-fast-path"
    assert resp.estimated_cost_usd == Decimal("0.000000")
    assert resp.input_tokens == 0
    assert resp.output_tokens == 0
    assert t1.calls == 0
    assert t2.calls == 0


@pytest.mark.unit
async def test_tiered_router_uses_tier1_and_escalates_to_tier2_on_failure() -> None:
    t1_ok = _FakeModel("mistral-5-nano", fail=False)
    t2 = _FakeModel("mistral-5-flash", fail=False)
    router_ok = TieredModelRouter(primary=t1_ok, escalation=t2, enable_fast_path=True)

    r1 = await router_ok.decide(_req("should_report=True"))
    assert r1.model_version == "mistral-5-nano"
    assert t1_ok.calls == 1
    assert t2.calls == 0

    t1_fail = _FakeModel("mistral-5-nano", fail=True)
    router_esc = TieredModelRouter(primary=t1_fail, escalation=t2, enable_fast_path=True)
    r2 = await router_esc.decide(_req("should_report=True"))
    assert r2.model_version == "mistral-5-flash"
    assert r2.raw_repair_attempts == 1
    assert t1_fail.calls == 1
    assert t2.calls == 1


@pytest.mark.unit
def test_estimate_model_cost_pricing_table() -> None:
    nano_cost = estimate_model_cost("mistral-5-nano", 1_000_000, 1_000_000)
    flash_cost = estimate_model_cost("mistral-5-flash", 1_000_000, 1_000_000)
    gemini_cost = estimate_model_cost("gemini-3-flash-preview", 1_000_000, 1_000_000)
    assert nano_cost == Decimal("0.750000")
    assert flash_cost == Decimal("1.500000")
    assert gemini_cost == Decimal("3.500000")
    assert nano_cost < flash_cost < gemini_cost


@pytest.mark.unit
def test_cli_exposes_all_operator_commands() -> None:
    runner = CliRunner()
    res = runner.invoke(cli_app, ["--help"])
    assert res.exit_code == 0
    for cmd in (
        "submit",
        "jobs",
        "inspect",
        "events",
        "input",
        "retry",
        "approve",
        "cancel",
        "inbox",
        "reconcile",
        "memory-search",
        "memory-add",
        "memory-delete",
        "schedules-list",
        "schedules-create",
        "schedules-delete",
        "budget",
        "outbox-quarantined",
        "outbox-redeliver",
    ):
        assert cmd in res.output, f"Missing CLI command: {cmd}"
