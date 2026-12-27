"""Pure memory filtering, staleness/supersession checks, and Reciprocal Rank Fusion."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Literal

from threadkeep_core.models import MemoryRecord
from threadkeep_core.policy import redact_secrets


def filter_active_memories(
    records: list[MemoryRecord],
    *,
    tenant_id: str,
    principal_id: str,
    now: datetime,
    include_uncorroborated: bool = False,
) -> list[MemoryRecord]:
    """Filter memories by tenant, access scope, validity interval, expiry, supersession, and corroboration."""
    visible: list[MemoryRecord] = []
    for rec in records:
        if rec.tenant_id != tenant_id:
            continue
        if rec.scope != "tenant" and (
            rec.scope != "private" or rec.owner_principal_id != principal_id
        ):
            continue
        if rec.superseded_by is not None:
            continue
        if rec.valid_from > now:
            continue
        if rec.valid_until is not None and rec.valid_until <= now:
            continue
        if rec.expires_at is not None and rec.expires_at <= now:
            continue
        if not include_uncorroborated and not rec.corroborated:
            continue
        visible.append(rec)
    return visible


def reciprocal_rank_fusion(
    *ranked_lists: list[str],
    k: int = 60,
) -> list[tuple[str, Decimal]]:
    """Combine multiple ranked ID lists via Reciprocal Rank Fusion (RRF)."""
    scores: dict[str, Decimal] = {}
    for ranking in ranked_lists:
        for rank, item_id in enumerate(ranking, start=1):
            scores[item_id] = scores.get(item_id, Decimal(0)) + Decimal(1) / (k + rank)
    return sorted(scores.items(), key=lambda pair: (-pair[1], pair[0]))


Backend = Literal["postgres", "postgres-fallback", "mem0"]
Preference = Literal["normal", "prefer", "hide"]


Mode = Literal["hybrid", "semantic", "supported", "consensus", "anchored", "guarded"]


@dataclass(frozen=True)
class RecallPolicy:
    """A small closed set. A learned choice cannot replace a prompt or authorize an action."""

    mode: Mode
    limit: int

    @property
    def name(self) -> str:
        return f"{self.mode}-{self.limit}"


MODES: tuple[Mode, ...] = (
    "hybrid",
    "semantic",
    "supported",
    "consensus",
    "anchored",
)
POLICIES = {f"{mode}-{n}": RecallPolicy(mode, n) for mode in MODES for n in (1, 2, 3)}
POLICIES["guarded-3"] = RecallPolicy("guarded", 3)
BASELINE = POLICIES["hybrid-3"]


def snippet(note: MemoryRecord) -> MemoryRecord:
    """The provider and the operator see the same bounded, redacted excerpt."""
    return note.model_copy(
        update={
            "content": " ".join(redact_secrets(note.content).split())[:320],
            "source_event_id": redact_secrets(note.source_event_id)[:80],
        }
    )


@dataclass(frozen=True)
class RankedNotes:
    """Snapshot of authorized matches. The evaluator replays policies on identical rankings."""

    notes: dict[str, MemoryRecord]
    lexical: list[str]
    semantic: list[str]
    backend: Backend

    def order(self, policy: RecallPolicy = BASELINE) -> list[str]:
        if self.backend != "mem0":
            return self.lexical
        if policy.mode == "semantic":
            return self.semantic
        fused = [key for key, _ in reciprocal_rank_fusion(self.lexical, self.semantic)]
        if policy.mode == "guarded":
            # Keep both leading hits and never truncate a keyword hit from
            # the baseline. Only drop a third, uncorroborated semantic hit.
            agree = self.lexical and self.lexical[:1] == self.semantic[:1]
            if agree and set(self.lexical) <= set(fused[:2]):
                return fused[:2]
            return fused
        if policy.mode == "anchored":
            # Suppress the semantic tail only for an unambiguous keyword match
            # independently placed first by Mem0. Keep paraphrases and ties.
            if len(self.lexical) == 1 and self.lexical == self.semantic[:1]:
                return self.lexical
            return fused
        if policy.mode == "hybrid":
            return fused
        common = set(self.lexical).intersection(self.semantic)
        if policy.mode == "consensus" or common:
            return [key for key in fused if key in common]
        # Keep paraphrases with no lexical overlap. Fall back to keyword matches
        # for local identifiers and short queries that the encoder misses.
        return self.semantic or self.lexical

    def select(
        self,
        policy: RecallPolicy,
        preferences: dict[str, Preference] | None = None,
    ) -> list[MemoryRecord]:
        if self.backend != "mem0":
            policy = BASELINE
        prefs = preferences or {}
        # A preference can reorder a relevant match, never inject an unmatched note.
        ordered = sorted(self.order(policy), key=lambda key: prefs.get(key) != "prefer")
        result = []
        seen = set()
        for key in ordered:
            if key not in self.notes or prefs.get(key) == "hide":
                continue
            note = snippet(self.notes[key])
            normalized = note.content.casefold()
            if not normalized or normalized in seen:
                continue
            seen.add(normalized)
            result.append(note)
            if len(result) >= policy.limit:
                break
        return result
