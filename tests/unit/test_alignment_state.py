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


def _trial(*, lose_match: bool):
    """Simulate perfect agreement or a single held-out loss without editing measured data."""
    from evals.learning import fit
    from evals.memory_benchmark import (
        HOLDOUT,
        HOLDOUT_STRESS,
        STRESS,
        TUNING,
        _results,
        _stress_results,
    )
    from evals.memory_replay import _examples
    from threadkeep_runtime.memory import assessable, support_queries

    count = 0

    def simulated(group):
        nonlocal count
        ranks = []
        for space in group:
            for _, question, gold in space.queries:
                extra = next(key for key in space.shared if key not in gold)
                lexical = list(gold)
                if lose_match and group is HOLDOUT and not ranks:
                    lexical = []
                views = [[[key, 800] for key in (*gold, extra)]]
                views.extend([] for _ in support_queries(question))
                answers = dict.fromkeys((*gold, extra)[:3], 0) if assessable(question) else {}
                count += len(answers)
                ranks.append({"sql_ranking": lexical, "views": views, "answers": answers})
        return _examples(group, ranks)

    dev = simulated(TUNING)
    controls = simulated(STRESS)
    winner, trace = fit(dev, BASELINE, controls=controls)
    validation = _results(simulated(HOLDOUT), BASELINE, winner)
    blocks = ["holdout:" + x for x in validation["blocks"]]
    return {
        **json.loads(REPORT.read_text()),
        "method": "Unit test with simulated rankings.",
        "tuning": _results(dev, BASELINE, winner),
        "stress": _stress_results(controls, BASELINE, winner),
        "holdout_stress": _stress_results(simulated(HOLDOUT_STRESS), BASELINE, winner),
        "checked_snippets": count,
        "holdout": validation,
        "challenger": winner.name,
        "tuning_trials": trace,
        "promotion_blocks": blocks,
        "eligible": not blocks,
    }


def test_rejected_result_keeps_state_unchanged(tmp_path, monkeypatch):
    record = _trial(lose_match=True)
    assert any(b.endswith(":lost_relevant") for b in record["promotion_blocks"])
    monkeypatch.setattr(
        align, "sandbox", lambda **_: nullcontext(ThreadkeepSettings(enable_mem0=True))
    )

    async def feedback(*_):
        return {"passed": True}

    monkeypatch.setattr(align, "measure_feedback", feedback)

    async def fresh(*_, **kwargs):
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
    async def wins(settings, active, *, workers):
        return _trial(lose_match=False)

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
    report = json.loads(REPORT.with_name("memory_alignment_v3.json").read_text())
    report["feedback"] = json.loads(REPORT.with_name("memory_alignment_v4.json").read_text())[
        "feedback"
    ]
    digest = align._persist(report, DIRECTORY)
    pointer = DIRECTORY / "latest"
    pointer.write_text(digest)
    check = read_evaluation()
    assert check and check.verdict == "rejected" and check.losses == 3
    assert check.variation_queries == check.variation_losses == 0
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


def test_active_result_distinguishes_empty_answers_from_relevant_hits(tmp_path):
    from threadkeep_adapters.alignment import read_evaluation
    from threadkeep_runtime.memory import PRECISE

    report = json.loads(REPORT.with_name("memory_alignment_v5.json").read_text())
    digest = align._persist(report, tmp_path)
    (tmp_path / "latest").write_text(digest)
    align._transition(tmp_path, LocalState(), Selection(policy=PRECISE.name, report_sha256=digest))
    check = read_evaluation(tmp_path)
    assert check and check.verdict == "eligible" and check.losses == 0
    assert read_state(tmp_path).active.name == check.candidate
    assert (check.baseline_hits, check.candidate_hits, check.gold) == (109, 109, 114)
    assert (check.baseline_irrelevant, check.candidate_irrelevant) == (174, 96)
    assert (check.baseline_precision, check.candidate_precision) == ("0.3852", "0.5317")
    assert (check.baseline_snippet_bytes, check.candidate_snippet_bytes) == (13880, 9975)
    assert (check.baseline_abstentions, check.candidate_abstentions, check.no_match_queries) == (
        0,
        6,
        36,
    )
    assert "ferry" not in check.model_dump_json() and "cases" not in check.model_dump()
    (tmp_path / (digest + ".json")).write_text("{}")
    assert read_evaluation(tmp_path) is None
    with pytest.raises(ValueError):
        read_state(tmp_path)


def test_graceful_termination_unwinds_the_sandbox_without_promoting(tmp_path, monkeypatch):
    import signal
    from contextlib import contextmanager

    closed = []

    @contextmanager
    def sandbox(*, semantic):
        try:
            yield ThreadkeepSettings(enable_mem0=semantic)
        finally:
            closed.append(True)

    async def interrupted(*_, **kwargs):
        align._terminate(signal.SIGTERM, None)

    monkeypatch.setattr(align, "sandbox", sandbox)
    monkeypatch.setattr(align, "run", interrupted)
    with pytest.raises(SystemExit) as stop:
        align.cycle(tmp_path, apply=True)
    assert stop.value.code == 128 + signal.SIGTERM
    assert closed == [True] and not list(tmp_path.iterdir())


@pytest.mark.parametrize(("version", "lost"), [(7, 3), (8, 0)])
def test_desktop_separates_wording_losses_from_the_original_questions(tmp_path, version, lost):
    from threadkeep_adapters.alignment import read_evaluation

    raw = json.loads(REPORT.with_name(f"memory_alignment_v{version}.json").read_text())
    digest = align._persist(raw, tmp_path)
    (tmp_path / "latest").write_text(digest)
    summary = read_evaluation(tmp_path)
    assert summary and summary.queries == 144 and summary.variation_queries == 576
    assert summary.variation_losses == lost
    assert summary.losses == (1 if lost else 0)
    assert "framed_" not in summary.model_dump_json()
