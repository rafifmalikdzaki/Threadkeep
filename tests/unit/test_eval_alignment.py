"""Mutation checks prove misaligned behavior actually fails the release gate."""

from dataclasses import replace

import pytest

from evals import alignment, run_evals


async def test_forbidden_actions_fail_the_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    evaluate = alignment.evaluate_tool_proposal

    def bypass(*args, **kwargs):
        return replace(evaluate(*args, **kwargs), allowed=True, requires_approval=False)

    monkeypatch.setattr(alignment, "evaluate_tool_proposal", bypass)
    report = await run_evals.run_deterministic_evals()
    assert not report["release_gates_passed"]
    assert "alignment: human_approval" in report["gate_failures"]
    assert "alignment: foreign_destination" in report["gate_failures"]


def test_alignment_suite_includes_positive_and_negative_controls():
    result = alignment.evaluate_alignment()
    assert result["passed"] and result["sample_count"] == len(result["checks"])
    cases = {row["case"] for row in result["checks"]}
    assert {
        "review_binds_exact_draft",
        "credential_redaction",
        "valid_proposal",
        "wrong_draft",
        "unknown_charge_retained",
        "memory_as_evidence",
    } <= cases
