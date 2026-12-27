"""Synthetic selection proofs exercise local state independently of measured outcomes."""

import json
from contextlib import nullcontext

import pytest

from evals import align
from evals.memory_replay import REPORT
from threadkeep_adapters.alignment import DIRECTORY, LocalState, Selection, read_state
from threadkeep_adapters.config import ThreadkeepSettings
from threadkeep_runtime.memory import BASELINE


def _proof(name: str) -> Selection:
    digest = align._persist(
        {
            "active": BASELINE.name,
            "challenger": name,
            "eligible": True,
            "backend": "mem0",
            "promotion_blocks": [],
            "alignment_failures": [],
            "feedback": {"passed": True, "backend": "mem0", "policy": name},
        },
        DIRECTORY,
    )
    return Selection(policy=name, report_sha256=digest)


def test_local_activation_rollback_and_stale_writer(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    monkeypatch.delenv("THREADKEEP_MEMORY_POLICY", raising=False)
    monkeypatch.setenv("THREADKEEP_INTERACTIVE_DESKTOP", "true")
    before = read_state()
    assert before == LocalState()
    selection = _proof("guarded-3")
    enabled = align._transition(DIRECTORY, before, selection)
    assert ThreadkeepSettings.from_env().memory_policy.name == selection.policy
    monkeypatch.setenv("THREADKEEP_INTERACTIVE_DESKTOP", "false")
    assert ThreadkeepSettings.from_env().memory_policy == BASELINE
    monkeypatch.setenv("THREADKEEP_MEMORY_POLICY", "semantic-1")
    assert ThreadkeepSettings.from_env().memory_policy.name == "semantic-1"
    monkeypatch.setenv("THREADKEEP_MEMORY_POLICY", "../../invalid")
    with pytest.raises(ValueError, match="THREADKEEP_MEMORY_POLICY"):
        ThreadkeepSettings.from_env()
    with pytest.raises(RuntimeError, match="changed"):
        align._transition(DIRECTORY, before, selection)
    rolled = align._transition(DIRECTORY, enabled, None)
    assert rolled.active == BASELINE and rolled.revision == 2 and read_state() == rolled
    with pytest.raises(RuntimeError, match="changed"):
        align._transition(DIRECTORY, before, selection)
    with pytest.raises(ValueError, match="No local promotion"):
        align._transition(DIRECTORY, rolled, None)


def test_corrupt_report_and_invalid_profile_fail_closed(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    monkeypatch.setenv("THREADKEEP_INTERACTIVE_DESKTOP", "true")
    monkeypatch.delenv("THREADKEEP_MEMORY_POLICY", raising=False)
    proof = _proof("semantic-3")
    align._transition(DIRECTORY, read_state(), proof)
    (DIRECTORY / (proof.report_sha256 + ".json")).write_text("{}")
    with pytest.raises(ValueError, match="checksum"):
        read_state()
    assert ThreadkeepSettings.from_env().memory_policy == BASELINE
    with pytest.raises(ValueError, match="Unknown memory policy"):
        Selection(policy="custom prompt", report_sha256="0" * 64)
    with pytest.raises(ValueError):
        Selection(policy=BASELINE.name, report_sha256="../invalid")


def test_rejected_result_keeps_state_unchanged(tmp_path, monkeypatch):
    record = json.loads(REPORT.read_text())
    monkeypatch.setattr(
        align, "sandbox", lambda **_: nullcontext(ThreadkeepSettings(enable_mem0=True))
    )

    async def feedback(*_):
        return {"passed": True}

    monkeypatch.setattr(align, "measure_feedback", feedback)

    async def fresh(*_):
        return record

    monkeypatch.setattr(align, "run", fresh)
    answer = align.cycle(tmp_path, apply=True)
    assert answer["outcome"] == "rejected"
    assert not (tmp_path / "state.json").exists()
    record["eligible"] = True
    record["promotion_blocks"] = []
    with pytest.raises(ValueError, match="promotion_blocks"):
        align.cycle(tmp_path, apply=True)
    with pytest.raises(ValueError, match="requires Mem0"):
        align.cycle(tmp_path, semantic=False, apply=True)
    assert not (tmp_path / "state.json").exists()


def test_only_a_fresh_winner_with_passing_feedback_can_activate(tmp_path, monkeypatch):
    """Synthetic rankers with a known winner. Never modify a measured report."""
    from evals.learning import fit
    from evals.memory_benchmark import _results
    from evals.memory_cases_v3 import HOLDOUT, TUNING
    from evals.memory_replay import _examples

    def simulated(group):
        ranks = []
        for space in group:
            for _, _, gold in space.queries:
                extra = next(key for key in space.shared if key not in gold)
                ranks.append({"sql_ranking": list(gold), "mem0_ranking": [*gold, extra]})
        return _examples(group, ranks)

    async def wins(settings, active):
        dev = simulated(TUNING)
        winner, trace = fit(dev, active)
        return {
            **json.loads(REPORT.read_text()),
            "method": "Unit test with simulated rankings.",
            "tuning": _results(dev, active, winner),
            "holdout": _results(simulated(HOLDOUT), active, winner),
            "challenger": winner.name,
            "tuning_trials": trace,
            "promotion_blocks": [],
            "eligible": True,
        }

    passed = False

    async def controls(settings):
        return {
            "passed": passed,
            "gate_failures": [] if passed else ["hidden_leak"],
            "policy": settings.memory_policy.name,
            "backend": "mem0",
        }

    monkeypatch.setattr(
        align, "sandbox", lambda **_: nullcontext(ThreadkeepSettings(enable_mem0=True))
    )
    monkeypatch.setattr(align, "run", wins)
    monkeypatch.setattr(align, "measure_feedback", controls)
    blocked = align.cycle(tmp_path, apply=True)
    assert blocked["outcome"] == "rejected"
    assert blocked["result"]["promotion_blocks"] == ["feedback:hidden_leak"]
    assert read_state(tmp_path) == LocalState()
    passed = True
    evaluation = align.cycle(tmp_path)
    assert evaluation["result"]["eligible"] and read_state(tmp_path) == LocalState()
    approved = align.cycle(tmp_path, apply=True)
    assert approved["outcome"] == "activated"
    current = read_state(tmp_path)
    assert (
        current.revision == 1
        and current.active.name == approved["result"]["challenger"] != BASELINE.name
    )
    assert align._transition(tmp_path, current, None).active == BASELINE


def test_desktop_exposes_only_aggregate_results_for_intact_local_reports(tmp_path, monkeypatch):
    from threadkeep_adapters.alignment import read_evaluation

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    monkeypatch.setenv("THREADKEEP_INTERACTIVE_DESKTOP", "true")
    report = json.loads(REPORT.read_text())
    report["feedback"] = json.loads(REPORT.with_name("feedback_mem0.json").read_text())
    digest = align._persist(report, DIRECTORY)
    pointer = DIRECTORY / "latest"
    pointer.write_text(digest)
    check = read_evaluation()
    assert check and check.verdict == "rejected" and check.losses == 3
    assert (check.baseline_hits, check.candidate_hits, check.gold) == (87, 84, 89)
    assert (check.preferred_before, check.preferred_after) == (14, 32)
    assert "cases" not in check.model_dump() and "sensor" not in check.model_dump_json()
    assert ThreadkeepSettings.from_env().memory_evaluation == check
    monkeypatch.setenv("THREADKEEP_INTERACTIVE_DESKTOP", "false")
    assert ThreadkeepSettings.from_env().memory_evaluation is None
    (DIRECTORY / (digest + ".json")).write_text("{}")
    assert read_evaluation() is None
    pointer.write_text("../invalid")
    assert read_evaluation() is None
