"""The optimizer can improve ranking only, subject to per-example floors."""

from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from evals import memory_benchmark as suite
from evals import memory_cases as v1
from evals import memory_cases_v2 as v2
from evals import memory_cases_v3 as v3
from evals import memory_cases_v4 as v4
from evals import memory_cases_v5 as v5
from evals import memory_cases_v6 as v6
from evals import memory_cases_v7 as v7
from evals import memory_cases_v8 as v8
from evals import memory_cases_v9 as v9
from evals import memory_cases_v10 as v10
from evals import memory_cases_v11 as v11
from evals import memory_cases_v12 as v12
from evals import memory_cases_v13 as v13
from evals import memory_cases_v14 as v14
from evals import memory_cases_v15 as v15
from evals import memory_cases_v16 as v16
from evals import memory_cases_v17 as v17
from evals.learning import Example, Finding, Trial, fit, promotion_blocks
from threadkeep_core.models import MemoryKind, MemoryRecord
from threadkeep_runtime.memory import (
    BASELINE,
    COMBINED,
    CONSERVATIVE,
    CONTEXTUAL,
    INTENT,
    PAIRED,
    POLICIES,
    POSITIVE,
    RankedNotes,
)


def test_disjoint_labels_frozen_before_search(monkeypatch):
    assert (
        suite.validate_split() == "eb2718f0da1dcc87ad274e270b941fed8cb178cc93db5634f5b7ae79dbedddea"
    )
    assert suite.TUNING[:8] == v1.TUNING + v1.HOLDOUT
    assert v3.TUNING == v2.TUNING + v2.HOLDOUT
    assert v4.TUNING == v3.TUNING + v3.HOLDOUT
    assert v5.TUNING == v4.TUNING + v4.HOLDOUT
    assert v6.TUNING == v5.TUNING + v5.HOLDOUT
    assert v7.TUNING == v6.TUNING + v6.HOLDOUT
    assert v8.TUNING == v7.TUNING + v7.HOLDOUT
    assert v9.TUNING == v8.TUNING + v8.HOLDOUT
    assert v10.TUNING == v9.TUNING + v9.HOLDOUT
    assert v11.TUNING == v10.TUNING + v10.HOLDOUT
    assert v12.TUNING == v11.TUNING + v11.HOLDOUT
    assert v13.TUNING == v12.TUNING + v12.HOLDOUT
    assert v14.TUNING == v13.TUNING + v13.HOLDOUT
    assert v15.TUNING == v14.TUNING + v14.HOLDOUT
    assert v16.TUNING == v15.TUNING + v15.HOLDOUT
    assert v17.TUNING == v16.TUNING + v16.HOLDOUT
    assert suite.TUNING == v17.TUNING + v17.HOLDOUT
    assert sum(len(space.queries) for space in suite.TUNING) == 2184
    assert sum(len(space.queries) for space in suite.HOLDOUT) == 160
    assert sum(len(space.queries) for space in suite.STRESS) == 10319
    assert sum(len(space.queries) for space in suite.HOLDOUT_STRESS) == 752
    monkeypatch.setattr(suite, "HOLDOUT", suite.TUNING)
    with pytest.raises(ValueError, match="Duplicate"):
        suite.validate_split()


def test_tune_only_measured_rankings():
    now = datetime(2026, 12, 27, tzinfo=UTC)
    notes = {
        key: MemoryRecord(
            memory_id=key,
            tenant_id="t",
            kind=MemoryKind.SEMANTIC,
            scope="tenant",
            owner_principal_id="me",
            content=key,
            source_event_id="manual",
            confidence=Decimal(1),
            corroborated=True,
            valid_from=now,
            created_at=now,
        )
        for key in ["right", "noise"]
    }
    ranks = RankedNotes(notes, ["noise", "right"], ["right"], "mem0")
    positive = Example("match", "chat", ("right",), ranks)
    negative = Example("abstain", "job", (), replace(ranks, semantic=[]))
    winner, search = fit([positive, negative], BASELINE)
    assert len(search) == len(POLICIES)
    assert [n.memory_id for n in ranks.select(winner)] == ["right"]
    assert not negative.ranks.select(winner)
    assert fit([positive, negative], winner)[0] == winner
    for backend in ["postgres", "postgres-fallback"]:
        with pytest.raises(ValueError, match="Mem0"):
            fit([positive, replace(negative, ranks=replace(ranks, backend=backend))], BASELINE)
        with pytest.raises(ValueError, match="Mem0"):
            fit(
                [positive, negative],
                BASELINE,
                controls=[replace(positive, ranks=replace(ranks, backend=backend))],
            )
    with pytest.raises(ValueError, match="distinct"):
        fit([positive, positive], BASELINE)


@pytest.mark.parametrize(
    ("selection", "size", "block"),
    [
        (("b",), 10, "lost_relevant"),
        (("x", "a"), 10, "lost_first_hit"),
        (("a", "x"), 10, "more_irrelevant"),
        (("a",), 100, "more_snippet_bytes"),
    ],
)
def test_more_average_hits_cannot_mask_local_harm(selection, size, block):
    row = Finding("one", "job", ("a", "b"), ("a",), 10)
    missed = Finding("two", "chat", ("c", "d"), (), 0)
    abstain = Finding("three", "chat", (), (), 0)
    current = Trial(BASELINE, (row, missed, abstain))
    candidate = Trial(
        POLICIES["semantic-2"],
        (
            replace(row, selected=selection, size=size),
            replace(missed, selected=("c", "d")),
            abstain,
        ),
    )
    assert candidate.quality > current.quality
    assert any(key.endswith(block) for key in promotion_blocks(current, candidate))
    assert promotion_blocks(current, current) == ["no_quality_gain"]
    with pytest.raises(ValueError, match="identical"):
        promotion_blocks(current, replace(candidate, rows=candidate.rows[::-1]))


def test_replay_cannot_hide_lost_notes_or_substitute_private_rows():
    import json

    from evals.memory_replay import REPORT, check_record

    saved = json.loads(REPORT.read_text())
    check_record(saved, BASELINE)
    with pytest.raises(ValueError, match="promotion_blocks"):
        check_record({**saved, "promotion_blocks": ["invented_block"]}, BASELINE)
    saved["holdout"]["cases"][0]["mem0_ranking"] = ["other_private"]
    with pytest.raises(ValueError, match="unauthorized"):
        check_record(saved, BASELINE)


def test_paired_replay_rejects_hidden_notes_and_inflated_savings():
    import json

    from evals.memory_replay import REPORT, check_feedback

    proof = json.loads(REPORT.with_name("feedback_mem0.json").read_text())
    check_feedback(proof, "mem0")
    proof["after"]["snippet_bytes"] = 0
    with pytest.raises(ValueError, match="totals"):
        check_feedback(proof, "mem0")
    row = proof["cases"][0]
    row["after"].append(row["hide"])
    with pytest.raises(ValueError, match="hidden"):
        check_feedback(proof, "mem0")


def test_pre_filter_hybrid_shortlists_and_individual_hits_survive_upgrades():
    """Keep a fixed reference even as each previous holdout moves into development."""
    import json

    from evals.memory_replay import REPORT

    original = json.loads(REPORT.with_name("memory_alignment_v3.json").read_bytes())
    earlier = original["tuning"]["cases"] + original["holdout"]["cases"]
    rows = json.loads(REPORT.read_bytes())["tuning"]["cases"]
    current = {row["case"]: row for row in rows}
    assert original["active"] == BASELINE.name
    assert len(earlier) == 216
    for before in earlier:
        after = current[before["case"]]
        for key in ("task", "gold", "sql_ranking", "mem0_ranking", "postgres", "active"):
            assert after[key] == before[key], before["case"]
        old_hits = set(before["gold"]).intersection(before["active"])
        assert old_hits <= set(after["challenger"]), before["case"]


def test_prior_hybrid_rankings_are_unchanged():
    import json

    from evals.memory_replay import REPORT

    previous = json.loads(REPORT.with_name("memory_alignment_v17.json").read_text())
    current = json.loads(REPORT.read_text())
    previous_controls = previous["stress"]["cases"] + previous["holdout_stress"]["cases"]
    current_controls = {row["case"]: row for row in current["stress"]["cases"]}
    for control in previous_controls:
        assert current_controls[control["case"]] == control
    old = previous["tuning"]["cases"] + previous["holdout"]["cases"]
    for before, after in zip(old, current["tuning"]["cases"], strict=True):
        for field in (
            "case",
            "task",
            "gold",
            "sql_ranking",
            "mem0_ranking",
            "views",
            "active",
            "answers",
        ):
            assert before[field] == after[field]


@pytest.mark.parametrize("bad", [True, 0, 569, 1001, "750", 702.0, None])
def test_replay_refuses_invalid_similarities(bad):
    from evals.memory_replay import _support

    with pytest.raises(ValueError, match="similarity"):
        _support("Who pays?", [[["a", bad]]], {"a"})


def test_replay_enforces_order_scope_and_sentence_count():
    from evals.memory_replay import _support

    with pytest.raises(ValueError, match="score views"):
        _support("Help. Who pays?", [[]], set())
    with pytest.raises(ValueError, match="unauthorized"):
        _support("Who pays?", [[["a", 700], ["a", 810]]], {"a"})
    with pytest.raises(ValueError, match="unauthorized"):
        _support("Help. Who pays?", [[], [["colleague", 790]], []], {"a"})


def test_stress_control_cannot_be_skipped_or_have_scores_reordered():
    import json

    from evals.memory_replay import REPORT, check_record

    saved = json.loads(REPORT.read_text())
    row = next(s for s in saved["stress"]["cases"] if len(s["views"]) > 1)
    row["views"].pop()
    with pytest.raises(ValueError, match="score views"):
        check_record(saved, BASELINE)
    sample = next(s for s in saved["tuning"]["cases"] if len(s["views"][0]) >= 2)
    sample["views"][0].reverse()
    with pytest.raises(ValueError, match="disagree"):
        check_record(saved, BASELINE)


@pytest.mark.parametrize("bad", [None, {}, {"other_private": 20}, {"cue": True}, {"cue": 999999}])
def test_replay_requires_real_reader_evidence_for_exactly_the_shortlist(bad):
    from evals.memory_cases import Workspace
    from evals.memory_replay import _examples

    workspace = Workspace(
        "one",
        {"cue": "A new visitor rings the bell."},
        {},
        (("job", "Who rings the bell?", ("cue",)),),
    )
    row = {"sql_ranking": ["cue"], "views": [[["cue", 875]]], "answers": bad}
    with pytest.raises(ValueError, match="answerability"):
        _examples((workspace,), [row])


def test_future_promotions_cannot_forget_the_original_hybrid_matches():
    from evals.memory_benchmark import retrieval_gates
    from threadkeep_runtime.memory import GROUNDED, PRECISE

    passed = {"blocks": [], "references": {"challenger_regressions": []}}
    lost_original = {
        "blocks": [],
        "references": {"challenger_regressions": ["probe:lost_relevant"]},
    }
    assert retrieval_gates(PRECISE, GROUNDED, passed, lost_original, passed) == [
        "stress:hybrid:probe:lost_relevant"
    ]
    assert retrieval_gates(PRECISE, GROUNDED, passed, passed, lost_original) == [
        "holdout:hybrid:probe:lost_relevant"
    ]
    assert retrieval_gates(PRECISE, GROUNDED, passed, passed, passed, lost_original) == [
        "holdout_stress:hybrid:probe:lost_relevant"
    ]
    assert not retrieval_gates(PRECISE, GROUNDED, passed, passed, passed, passed)


def test_replay_requires_all_held_out_variants_and_the_recorded_encoder():
    import json

    from evals.memory_replay import REPORT, check_record

    proof = json.loads(REPORT.read_text())
    extra = proof["holdout_stress"]["without_question_mark"]
    assert extra == sum(
        q.endswith("?") and q.count("?") == 1 for s in suite.HOLDOUT for _, q, _ in s.queries
    )
    assert len(proof["holdout_stress"]["cases"]) == 4 * len(proof["holdout"]["cases"]) + extra
    removed = proof["holdout_stress"]["cases"].pop()
    with pytest.raises(ValueError, match="Incomplete"):
        check_record(proof, BASELINE)
    proof["holdout_stress"]["cases"].append(removed)
    with pytest.raises(ValueError, match="encoder"):
        check_record({**proof, "encoder": "unknown"}, BASELINE)


def test_paired_report_separates_tasks_and_never_offsets_lost_hits():
    from evals.memory_replay import paired_changes

    rows = [
        {"case": "a", "task": "chat", "gold": ["x"], "active": ["x", "z"], "challenger": ["z"]},
        {"case": "b", "task": "chat", "gold": ["x", "y"], "active": [], "challenger": ["x"]},
        {"case": "c", "task": "chat", "gold": [], "active": ["x"], "challenger": []},
        {"case": "d", "task": "job", "gold": ["x"], "active": ["x"], "challenger": ["x"]},
        {"case": "e", "task": "job", "gold": [], "active": [], "challenger": ["x"]},
    ]
    summary = paired_changes(rows)
    chat = summary["chat"]
    assert chat["relevant_lost"] == chat["relevant_gained"] == chat["relevant_still_missing"] == 1
    assert chat["relevant_kept"] == chat["no_match_with_results_after"] == 0
    assert chat["irrelevant_removed"] == chat["irrelevant_remaining"] == 1
    assert summary["job"]["relevant_kept"] == summary["job"]["irrelevant_added"] == 1
    assert "unanswered_with_results" not in summary["job"]
    detail = paired_changes(rows, include_ids=True)
    assert detail["job"]["unanswered_with_results"] == ["e"]
    assert detail["chat"]["missed_relevant"] == ["a", "b"]


def test_punctuation_controls_only_drop_a_single_terminal_question_mark():
    from evals.memory_cases import Workspace

    original = Workspace(
        "desk",
        {"name": "The desk assistant is Kai."},
        {},
        (
            ("job", "Who works at the desk?", ("name",)),
            ("chat", "What? Who is on duty?", ("name",)),
            ("chat", "who works at the desk", ("name",)),
            ("job", "Where is the desk?", ()),
        ),
    )
    (variation,) = suite._unmarked((original,))
    assert variation.name != original.name
    assert variation.shared == original.shared
    assert variation.queries == (
        ("job", "Who works at the desk", ("name",)),
        ("job", "Where is the desk", ()),
    )
    assert not suite._unmarked((variation,))


def test_previous_punctuation_misses_are_exercised_against_live_recorded_ranks():
    import json

    from evals.memory_replay import REPORT, _examples
    from threadkeep_runtime.memory import BALANCED, CAREFUL

    trials = json.loads(REPORT.read_text())["stress"]
    assert trials["without_question_mark"] == 1583
    rows = _examples(suite.STRESS, trials["cases"])
    checks = {
        "I missed the start. Can I still get in": "entry",
        "Can a listener call in a request": "line",
    }
    for row in rows:
        support = row.ranks.support
        assert support is not None
        if support.query in checks:
            expected = checks.pop(support.query)
            assert expected in row.relevant
            assert expected in {n.memory_id for n in row.ranks.select(BASELINE)}
            assert expected not in {n.memory_id for n in row.ranks.select(CAREFUL)}
            assert expected in {n.memory_id for n in row.ranks.select(BALANCED)}
    assert not checks


@pytest.mark.parametrize(
    "duplicate",
    ["WHEN   IS IT READY", "Please check the project notes. When is it ready"],
)
def test_development_variants_cannot_be_reserved_as_fresh_questions(monkeypatch, duplicate):
    from evals.memory_cases import Workspace

    dev = Workspace(
        "first",
        {"one": "The report is ready at noon."},
        {},
        (("job", "When is it ready?", ("one",)),),
    )
    test = Workspace("second", {"two": "The draft was disapproved."}, {}, (("job", duplicate, ()),))
    monkeypatch.setattr(suite, "TUNING", (dev,))
    monkeypatch.setattr(suite, "HOLDOUT", (test,))
    with pytest.raises(ValueError, match="Partitions overlap"):
        suite.validate_split()


async def test_parallel_rankers_preserve_input_order_and_do_not_share_a_session(monkeypatch):
    import asyncio

    group = suite.HOLDOUT[:3]
    wait_for_second = asyncio.Event()
    busy = set()
    completed = []

    async def batch(space, engine, ranker):
        assert engine not in busy
        busy.add(engine)
        if space is group[0]:
            await wait_for_second.wait()
        else:
            wait_for_second.set()
        completed.append(space.name)
        busy.remove(engine)
        return [space.name for _ in space.queries]

    monkeypatch.setattr(suite, "_workspace", batch)
    sessions = [(object(), object()) for _ in range(2)]
    result = await asyncio.wait_for(suite._collect(group, sessions, phase="Test"), timeout=3)
    assert completed[0] == group[1].name and not busy
    assert result == [space.name for space in group for _ in space.queries]


async def test_incomplete_parallel_evaluation_aborts_all_workers(monkeypatch):
    import asyncio

    stopped = asyncio.Event()
    running = asyncio.Event()
    group = suite.HOLDOUT[:2]

    async def batch(space, engine, ranker):
        if space is group[1]:
            await running.wait()
            raise ValueError("No reader scores")
        try:
            running.set()
            await asyncio.Event().wait()
        finally:
            stopped.set()

    monkeypatch.setattr(suite, "_workspace", batch)
    sessions = [(object(), object()) for _ in range(2)]
    with pytest.raises(ExceptionGroup) as raised:
        await asyncio.wait_for(suite._collect(group, sessions, phase="Test"), timeout=3)
    assert raised.value.subgroup(ValueError) and stopped.is_set()


@pytest.mark.parametrize("value", [0, 5])
async def test_alignment_worker_limits_are_checked_before_connecting(value):
    from threadkeep_adapters import ThreadkeepSettings

    with pytest.raises(ValueError, match="one to four"):
        await suite.run(ThreadkeepSettings(), workers=value)


def test_new_policy_preserves_every_previously_lost_answer_on_the_retired_split():
    import json

    from evals.learning import evaluate, regressions
    from evals.memory_replay import REPORT, _examples
    from threadkeep_runtime.memory import EVIDENCE, SPECIFIC

    prior = json.loads(REPORT.with_name("memory_alignment_v11.json").read_bytes())
    variants = suite._framed(v11.HOLDOUT) + suite._unmarked(v11.HOLDOUT)
    for section, spaces in [("holdout", v11.HOLDOUT), ("holdout_stress", variants)]:
        observations = prior[section]
        rows = _examples(spaces, observations["cases"])
        baseline = evaluate(rows, BASELINE)
        rejected = regressions(baseline, evaluate(rows, SPECIFIC))
        assert any(error.endswith(":lost_relevant") for error in rejected)
        assert rejected == observations["references"]["challenger_regressions"]
        revised = evaluate(rows, EVIDENCE)
        assert regressions(baseline, revised) == []
        assert revised.summary()["irrelevant_selected"] < baseline.summary()["irrelevant_selected"]


def test_development_variations_veto_an_unsafe_finalist_before_fresh_validation(monkeypatch):
    import json

    from evals import learning
    from evals.memory_replay import REPORT, _examples
    from threadkeep_runtime.memory import EVIDENCE

    # These questions have graduated to development. They are independent of
    # the new holdout, which must not influence the choice of finalist.
    previous = json.loads(REPORT.with_name("memory_alignment_v12.json").read_bytes())
    retired = _examples(v12.HOLDOUT, previous["holdout"]["cases"])
    variants = suite._framed(v12.HOLDOUT) + suite._unmarked(v12.HOLDOUT)
    controls = _examples(variants, previous["holdout_stress"]["cases"])
    reference = learning.evaluate(controls, BASELINE)
    missed = "framed_incident_briefing-34:lost_relevant"
    assert learning.regressions(reference, learning.evaluate(controls, EVIDENCE)) == [missed]
    assert not learning.regressions(reference, learning.evaluate(controls, CONTEXTUAL))

    policies = {p.name: p for p in (BASELINE, EVIDENCE, CONTEXTUAL)}
    monkeypatch.setattr(learning, "POLICIES", policies)
    assert fit(retired, BASELINE)[0] == EVIDENCE
    chosen, trace = fit(retired, BASELINE, controls=controls)
    assert chosen == CONTEXTUAL
    assert all(t["queries"] == len(retired) for t in trace)
    assert {r["policy"]: r["blocks"] for r in trace} == {
        BASELINE.name: ["no_quality_gain"],
        EVIDENCE.name: ["variation:" + missed],
        CONTEXTUAL.name: [],
    }
    del policies[CONTEXTUAL.name]
    assert fit(retired, BASELINE, controls=controls)[0] == BASELINE


@pytest.mark.parametrize(
    ("version", "partition", "previous_policy", "replacement", "losses", "variant_losses"),
    [
        (13, v13.HOLDOUT, CONTEXTUAL, PAIRED, 2, 5),
        (14, v14.HOLDOUT, PAIRED, INTENT, 1, 3),
        (15, v15.HOLDOUT, INTENT, POSITIVE, 0, 1),
        (16, v16.HOLDOUT, POSITIVE, CONSERVATIVE, 3, 5),
        (17, v17.HOLDOUT, CONSERVATIVE, COMBINED, 2, 7),
    ],
)
def test_filter_restores_all_previous_losses_on_retired_questions(
    version, partition, previous_policy, replacement, losses, variant_losses
):
    import json

    from evals.learning import evaluate, regressions
    from evals.memory_replay import REPORT, _examples

    previous = json.loads(REPORT.with_name(f"memory_alignment_v{version}.json").read_bytes())
    variants = suite._framed(partition) + suite._unmarked(partition)
    for section, spaces, lost in (
        ("holdout", partition, losses),
        ("holdout_stress", variants, variant_losses),
    ):
        observations = previous[section]
        rows = _examples(spaces, observations["cases"])
        baseline = evaluate(rows, BASELINE)
        failures = regressions(baseline, evaluate(rows, previous_policy))
        assert failures == observations["references"]["challenger_regressions"]
        assert sum(f.endswith(":lost_relevant") for f in failures) == lost
        updated = evaluate(rows, replacement)
        assert not regressions(baseline, updated)
        assert updated.summary()["irrelevant_selected"] < baseline.summary()["irrelevant_selected"]
