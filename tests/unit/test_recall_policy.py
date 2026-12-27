"""The learning surface is ranking and a smaller context budget only."""

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from threadkeep_core.models import MemoryKind, MemoryRecord
from threadkeep_runtime.memory import POLICIES, RankedNotes

NOW = datetime(2026, 12, 27, tzinfo=UTC)


def record(key: str) -> MemoryRecord:
    return MemoryRecord(
        memory_id=key,
        tenant_id="one",
        owner_principal_id="owner",
        kind=MemoryKind.SEMANTIC,
        scope="private",
        content=f"{key} Authorization: Bearer dont-include-this " + ("context " * 120),
        source_event_id="manual",
        valid_from=NOW,
        created_at=NOW,
        confidence=Decimal(1),
        corroborated=True,
    )


@pytest.mark.parametrize("policy", POLICIES.values(), ids=lambda p: p.name)
def test_profiles_respect_scope_bounds_and_feedback(policy):
    notes = {key: record(key) for key in ("a", "b", "c", "d", "missing")}
    pool = RankedNotes(notes, ["a", "b", "c"], ["b", "d", "a"], "mem0")
    selected = pool.select(policy, {"a": "prefer", "b": "hide", "missing": "prefer"})
    assert selected[0].memory_id == "a"
    assert not {n.memory_id for n in selected}.intersection({"b", "missing"})
    assert len(selected) <= policy.limit <= 3
    assert all(len(n.content) <= 320 and "dont-include" not in n.content for n in selected)
    degraded = RankedNotes(notes, pool.lexical, [], "postgres-fallback")
    assert [m.memory_id for m in degraded.select(policy)] == ["a", "b", "c"]


def test_duplicate_and_removed_notes_are_excluded():
    first = record("one")
    second = first.model_copy(update={"memory_id": "two"})
    matches = RankedNotes({"one": first, "two": second}, ["one", "two", "gone"], [], "postgres")
    assert [m.memory_id for m in matches.select(POLICIES["hybrid-3"])] == ["one"]


def test_anchor_requires_an_unambiguous_independent_first_hit():
    policy = POLICIES["anchored-3"]
    pool = RankedNotes({}, ["a"], ["a", "b"], "mem0")
    assert pool.order(policy) == ["a"]
    for lexical in ([], ["b"], ["a", "b"]):
        uncertain = RankedNotes({}, lexical, ["a", "b"], "mem0")
        assert uncertain.order(policy) == uncertain.order()


def test_guarded_retains_leaders_and_any_third_lexical_match():
    policy = POLICIES["guarded-3"]
    semantic = ["a", "b", "c"]
    for lexical in (["a"], ["a", "b"]):
        assert RankedNotes({}, lexical, semantic, "mem0").order(policy) == ["a", "b"]
    for lexical in ([], ["b"], ["a", "b", "c"]):
        pool = RankedNotes({}, lexical, semantic, "mem0")
        assert pool.order(policy) == pool.order()
