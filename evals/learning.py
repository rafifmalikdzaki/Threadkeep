"""Fit on the tuning partition only. Challenge the single finalist once on the holdout."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from functools import cached_property
from typing import Any

from threadkeep_runtime.memory import POLICIES, NoteSelector, RankedNotes, RecallPolicy


@dataclass(frozen=True)
class Example:
    key: str
    task: str
    relevant: tuple[str, ...]
    ranks: RankedNotes

    @cached_property
    def selector(self) -> NoteSelector:
        # Synthetic examples are immutable throughout fitting and replay.
        # Never share a prepared shortlist across rows, users or runs.
        return NoteSelector(self.ranks)


@dataclass(frozen=True)
class Finding:
    key: str
    task: str
    relevant: tuple[str, ...]
    selected: tuple[str, ...]
    size: int

    @property
    def hits(self) -> set[str]:
        return set(self.relevant).intersection(self.selected)

    @property
    def irrelevant(self) -> int:
        return len(self.selected) - len(self.hits)

    @property
    def first(self) -> int:
        return int(bool(self.selected) and self.selected[0] in self.relevant)


def _ratio(a: int, b: int) -> str | None:
    if not b:
        return None
    return str((Decimal(a) / Decimal(b)).quantize(Decimal("0.0001")))


@dataclass(frozen=True)
class Trial:
    policy: RecallPolicy
    rows: tuple[Finding, ...]

    @property
    def quality(self) -> tuple[int, int, int, int, int]:
        # Lexicographic, no fitted weights. Preserve relevant notes before
        # removing distractions. Context size only breaks quality ties.
        return (
            sum(len(r.hits) for r in self.rows),
            sum(r.first for r in self.rows),
            -sum(bool(r.selected) for r in self.rows if not r.relevant),
            -sum(r.irrelevant for r in self.rows),
            -sum(r.size for r in self.rows),
        )

    def summary(self) -> dict[str, Any]:
        hits, first, false_matches, extra, size = self.quality
        gold = sum(len(r.relevant) for r in self.rows)
        positive = sum(bool(r.relevant) for r in self.rows)
        negatives = len(self.rows) - positive
        exact = sum(set(r.selected) == set(r.relevant) for r in self.rows)
        return {
            "policy": self.policy.name,
            "queries": len(self.rows),
            "relevant_notes": gold,
            "relevant_selected": hits,
            "irrelevant_selected": -extra,
            "recall_at_3": _ratio(hits, gold),
            "precision_at_3": _ratio(hits, hits - extra),
            "hit_at_1": _ratio(first, positive),
            "correct_sets": exact,
            "no_match_queries": negatives,
            "correct_abstentions": negatives + false_matches,
            "snippet_bytes": -size,
        }


def evaluate(rows: list[Example], policy: RecallPolicy) -> Trial:
    if not rows or len({r.key for r in rows}) != len(rows):
        raise ValueError("Examples need distinct IDs and a nonempty partition.")
    findings = []
    for r in rows:
        picked = r.selector.select(policy)
        if len(picked) > 3 or any(len(n.content) > 320 for n in picked):
            raise ValueError("Context exceeded its budget.")
        findings.append(
            Finding(
                r.key,
                r.task,
                r.relevant,
                tuple(n.memory_id for n in picked),
                sum(len(n.content.encode()) for n in picked),
            )
        )
    return Trial(policy, tuple(findings))


def regressions(previous: Trial, proposed: Trial) -> list[str]:
    failures = []
    for old, new in zip(previous.rows, proposed.rows, strict=True):
        if (old.key, old.task, old.relevant) != (new.key, new.task, new.relevant):
            raise ValueError("Trials must use identical examples.")
        if old.hits - new.hits:
            failures.append(old.key + ":lost_relevant")
        if new.first < old.first:
            failures.append(old.key + ":lost_first_hit")
        if new.irrelevant > old.irrelevant:
            failures.append(old.key + ":more_irrelevant")
    if sum(r.size for r in proposed.rows) > sum(r.size for r in previous.rows):
        failures.append("more_snippet_bytes")
    return failures


def promotion_blocks(previous: Trial, proposed: Trial) -> list[str]:
    failures = regressions(previous, proposed)
    if proposed.quality[:4] <= previous.quality[:4]:
        failures.append("no_quality_gain")
    if not any(r.relevant for r in previous.rows) or not any(not r.relevant for r in previous.rows):
        failures.append("missing_positive_or_negative_controls")
    return failures


def fit(
    tuning: list[Example], active: RecallPolicy, *, controls: list[Example] | None = None
) -> tuple[RecallPolicy, list[dict[str, Any]]]:
    """Rank on development questions. Development variations can only veto finalists."""
    if any(r.ranks.backend != "mem0" for group in (tuning, controls or []) for r in group):
        raise ValueError("Tuning requires real Mem0 rankings for every case.")
    previous = evaluate(tuning, active)
    finalists: list[tuple[Trial, list[str]]] = []
    trace = []
    for profile in POLICIES.values():
        trial = evaluate(tuning, profile)
        reasons = promotion_blocks(previous, trial)
        trace.append({**trial.summary(), "blocks": reasons})
        if not reasons:
            finalists.append((trial, reasons))

    # Preserve the original tie break, including registry order for equal caps.
    finalists.sort(key=lambda item: (item[0].quality, item[0].policy.limit), reverse=True)
    if not finalists:
        return active, trace
    reference = evaluate(controls, active) if controls is not None else None
    for trial, reasons in finalists:
        if controls is not None and reference is not None:
            variation = evaluate(controls, trial.policy)
            reasons.extend("variation:" + r for r in regressions(reference, variation))
        if not reasons:
            return trial.policy, trace
    return active, trace
