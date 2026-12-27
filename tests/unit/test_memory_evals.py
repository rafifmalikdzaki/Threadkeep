"""The optimizer can improve ranking only, subject to per-example floors."""

from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from evals import memory_benchmark as suite
from evals import memory_cases as v1
from evals import memory_cases_v2 as v2
from evals.learning import Example, Finding, Trial, fit, promotion_blocks
from threadkeep_core.models import MemoryKind, MemoryRecord
from threadkeep_runtime.memory import BASELINE, POLICIES, RankedNotes


def test_disjoint_labels_frozen_before_search(monkeypatch):
    assert (
        suite.validate_split() == "34f4a1fbd701799b43c63ce03e80611d076e83e55bb4ee8b08569ab9e1d6ea09"
    )
    assert suite.TUNING[:8] == v1.TUNING + v1.HOLDOUT
    assert suite.TUNING == v2.TUNING + v2.HOLDOUT
    assert sum(len(space.queries) for space in suite.TUNING) == 136
    assert sum(len(space.queries) for space in suite.HOLDOUT) == 80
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
    assert not saved["eligible"] and len(saved["promotion_blocks"]) > 0
    with pytest.raises(ValueError, match="promotion_blocks"):
        check_record({**saved, "promotion_blocks": [], "eligible": True}, BASELINE)
    saved["holdout"]["cases"][0]["mem0_ranking"] = ["personal"]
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
