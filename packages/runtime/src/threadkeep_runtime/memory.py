"""Pure memory filtering, staleness/supersession checks, and Reciprocal Rank Fusion."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from functools import cached_property
from typing import Literal

from threadkeep_core.models import MemoryRecord
from threadkeep_core.policy import redact_secrets
from threadkeep_runtime.answer_evidence import (
    asks_for_identity_or_place,
    combined_evidence,
    has_cost_evidence,
    implicit_quantity,
    incompatible,
    independent_support,
    location_evidence,
    missing_fact,
    unsupported_request,
)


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


Mode = Literal[
    "hybrid",
    "semantic",
    "supported",
    "consensus",
    "anchored",
    "guarded",
    "focused",
    "precise",
    "grounded",
    "selective",
    "careful",
    "balanced",
    "steady",
    "specific",
    "evidence",
    "contextual",
    "paired",
    "intent",
    "positive",
    "conservative",
    "combined",
]


@dataclass(frozen=True)
class RecallPolicy:
    """A small closed set. A learned choice cannot replace a prompt or authorize an action."""

    mode: Mode
    limit: int

    @property
    def name(self) -> str:
        return f"{self.mode}-{self.limit}"

    @property
    def uses_reader(self) -> bool:
        return self.mode in _READER_MODES

    @property
    def recognizes_unmarked(self) -> bool:
        return self.mode in _UNMARKED_MODES

    @property
    def uses_scores(self) -> bool:
        return self.mode == "focused" or self.uses_reader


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
FOCUSED = RecallPolicy("focused", 3)
PRECISE = RecallPolicy("precise", 3)
GROUNDED = RecallPolicy("grounded", 3)
SELECTIVE = RecallPolicy("selective", 3)
CAREFUL = RecallPolicy("careful", 3)
BALANCED = RecallPolicy("balanced", 3)
STEADY = RecallPolicy("steady", 3)
SPECIFIC = RecallPolicy("specific", 3)
EVIDENCE = RecallPolicy("evidence", 3)
CONTEXTUAL = RecallPolicy("contextual", 3)
PAIRED = RecallPolicy("paired", 3)
INTENT = RecallPolicy("intent", 3)
POSITIVE = RecallPolicy("positive", 3)
CONSERVATIVE = RecallPolicy("conservative", 3)
COMBINED = RecallPolicy("combined", 3)

# Each later reader retains this subset of earlier safeguards. Keep the
# registry order stable because it breaks exact ties during offline search.
_POSITIVE = (POSITIVE, CONSERVATIVE)
_INTENT = (INTENT, *_POSITIVE)
_PAIRED_SCORES = (PAIRED, *_INTENT)
_FOLLOW_UPS = (CONTEXTUAL, *_PAIRED_SCORES)
_IMPLICIT_FACTS = (EVIDENCE, *_FOLLOW_UPS)
_SPECIFIC_FACTS = (SPECIFIC, *_IMPLICIT_FACTS)
_INDEPENDENT_LEADERS = (STEADY, *_SPECIFIC_FACTS, COMBINED)
_UNMARKED = (BALANCED, *_INDEPENDENT_LEADERS)
_SHORT_ANSWERS = (SELECTIVE, CAREFUL, *_UNMARKED)
_READERS = (PRECISE, GROUNDED, *_SHORT_ANSWERS)
_UNMARKED_MODES = frozenset(policy.mode for policy in _UNMARKED)
_READER_MODES = frozenset(policy.mode for policy in _READERS)
POLICIES.update({p.name: p for p in (FOCUSED, *_READERS)})

# Whole-query similarity can understate the relevance of an individual part.
_COMPOUND = re.compile(
    r"[,;|&+/•]|\b(?:and|or|both|plus|also|as well as|dan|atau|serta)\b", re.IGNORECASE
)
_SENTENCE = re.compile(r"(?<=[.?!])\s+|[\r\n]+")
_TOKEN = re.compile(r"\w+(?:[._-]\w+)*")
_INTERROGATIVE = re.compile(
    r"^(?:what|where|when|why|who|whose|which|how|can|could|should|would|will|do|does|did"
    r"|is|are|was|were|has|have|apa(?:kah)?|siapa|di mana|ke mana|berapa|kapan|bagaimana"
    r"|kenapa|mengapa|bisa(?:kah)?|jam berapa)\b",
    re.I,
)


def reader_question(query: str) -> str:
    """Restore an omitted question mark only for the reader, never for retrieval."""
    if (
        query
        and "?" not in query
        and len(query) < 512
        and query[-1].isalnum()
        and _INTERROGATIVE.search(_SENTENCE.split(query)[-1])
    ):
        return query + "?"
    return query


def assessable(query: str) -> bool:
    """Only ask the extractive reader about short, single-topic questions."""
    return (
        "?" in reader_question(query)
        and not _COMPOUND.search(query)
        and len(_SENTENCE.split(query)) <= 3
        and len(_TOKEN.findall(query)) >= 3
    )


def support_queries(query: str) -> tuple[str, ...]:
    """Give a short question a second chance when conversational framing dilutes it."""
    parts = _SENTENCE.split(query.strip())
    if _COMPOUND.search(query) or not 1 < len(parts) <= 3:
        return ()
    return tuple(dict.fromkeys(parts))


@dataclass(frozen=True)
class Support:
    """Local, transient evidence. Additional sentences can only rescue existing matches."""

    query: str
    # In Mem0 rank order, first for the whole query and then for each sentence.
    # Similarities are thousandths of cosine similarity, not Mem0's blended score.
    views: tuple[dict[str, int], ...]

    # Only the original three prompt candidates can have reader scores.
    # None means the reader was unavailable, {} means no check was needed.
    answers: dict[str, int] | None = None

    # Only query-derived values are reused. Scores, notes, preferences and
    # authorization can all change independently of the question.
    @cached_property
    def _multiple(self) -> bool:
        return bool(_COMPOUND.search(self.query)) or len(_SENTENCE.split(self.query)) > 3

    @cached_property
    def _terms(self) -> tuple[str, ...]:
        return tuple(_TOKEN.findall(self.query.casefold()))

    @cached_property
    def _references(self) -> frozenset[str]:
        return frozenset(word for word in self._terms if any(c.isdigit() for c in word))

    @cached_property
    def _identifiers(self) -> frozenset[str]:
        return self._references.union(word for word in self._terms if "." in word or "_" in word)

    @cached_property
    def _question(self) -> str:
        return reader_question(self.query)

    def _combined(self, note: MemoryRecord, lexical: list[str], scores: dict[str, int]) -> bool:
        """Filter only the original shortlist using answer type and independent rankings."""
        key = note.memory_id
        margin = scores[key]
        keyword = key in lexical
        if margin >= 5_000 or (margin > 0 and keyword):
            return True
        whole = self.views[0]
        leader = lexical[:1] == [key] or next(iter(whole), None) == key
        verdict = combined_evidence(self._question, note, margin, leader=leader)
        if verdict is not None:
            return verdict

        # Protect answers diluted by a conversational frame. A sentence can
        # support an existing candidate but never nominate a new one.
        parts = [view for view in self.views[1:] if key in view]
        follow_up = self._question.count("?") > 1
        if follow_up and keyword and parts:
            return True
        if margin < -10_000:
            return False
        lag = max(scores.values()) - margin
        if not lag and margin >= -3_500:
            return True
        if lag <= 2_500 and (margin >= 0 or (keyword and key in whole and margin >= -3_000)):
            return True

        gaps = [max(view.values()) - view[key] for view in self.views if key in view]
        if not gaps:
            return False
        gap = min(gaps)
        if parts and (gap == 0 or (keyword and gap <= 130)):
            return True
        # A near tie on both scores can indicate a paraphrase. A weak
        # semantic-only tie induced by a preface needs another signal.
        if (
            gap <= 50
            and lag <= 3_000
            and margin >= -3_500
            and (keyword or parts or follow_up or len(self.views) == 1)
        ):
            return True
        if whole.get(key, 0) < 620 or gap > 130:
            return False
        return keyword or gap <= 60 or margin >= 0 or follow_up or lag <= 2_500

    def _reader_verdict(
        self, note: MemoryRecord, lexical: list[str], policy: RecallPolicy
    ) -> bool | None:
        """Return None to defer to the lexical and semantic evidence."""
        key = note.memory_id
        if not self.answers or key not in self.answers:
            return None
        question = self._question if policy.recognizes_unmarked else self.query
        if "?" not in question:
            return None
        margin = self.answers[key]
        # Negative margins favor the no-answer token. Require strong evidence
        # to veto a leader or restore an otherwise unsupported candidate.
        # A positive span score can be the only support for a keyword
        # result. A stronger competitor need not invalidate that answer.
        if margin >= 5_000 or (policy in _POSITIVE and key in lexical and margin > 0):
            return True
        whole = self.views[0]
        leads_keyword = lexical[:1] == [key]
        leads_semantic = next(iter(whole), None) == key
        strong = (leads_keyword and leads_semantic) or (
            (leads_keyword or leads_semantic) and whole.get(key, 0) >= 700
        )
        if policy == CONSERVATIVE and independent_support(
            question,
            note,
            leader=leads_keyword or leads_semantic,
            corroborated=key in lexical and key in whole,
        ):
            return True
        # Implicit answers may have no extractable span. Preserve independent
        # agreement and leading paraphrases unless a specific fact is missing.
        if policy in _IMPLICIT_FACTS:
            if implicit_quantity(question, note.content):
                return True
            # A low span score alone cannot veto a corroborated location or identity.
            if leads_keyword and leads_semantic and asks_for_identity_or_place(question):
                return not incompatible(question, note, margin, protect_implicit=True)
        if policy in _INTENT and location_evidence(question, note.content):
            return True
        if policy in _PAIRED_SCORES and has_cost_evidence(
            question, note.content, leader=leads_keyword or leads_semantic
        ):
            return True
        if policy.recognizes_unmarked and missing_fact(question, note, margin):
            return False
        if policy in _SPECIFIC_FACTS and unsupported_request(
            question,
            note.content,
            margin,
            best=max(self.answers.values()),
            agreement=leads_keyword and leads_semantic,
        ):
            return False
        # SQL can supply the only answer even when dense search returns none.
        if policy in _INDEPENDENT_LEADERS and (leads_keyword or leads_semantic):
            return not incompatible(question, note, margin, protect_implicit=True)
        if policy in (CAREFUL, BALANCED) and (strong or leads_semantic):
            return not incompatible(question, note, margin, protect_implicit=True)
        if policy != PRECISE and incompatible(question, note, margin):
            return False
        if policy == SELECTIVE and strong:
            return True
        if margin < -10_000:
            return False
        if policy == PRECISE:
            return None
        best = max(self.answers.values())
        # Only resolve competing answers when there is one direct request.
        if question.count("?") == 1 and best >= 9_000 and margin < -1_000:
            return False
        # The best extractive answer need not share vocabulary with
        # the query. Do not require it to also lead the embedding search.
        if (
            policy in _INTENT
            and margin >= -3_000
            and (margin == best or (key in lexical and key in whole and best - margin <= 1_500))
        ):
            return True
        if policy in _PAIRED_SCORES:
            # A weak paraphrase can tie the leader on both independent
            # measures even when neither clears an absolute threshold.
            gaps = [max(view.values()) - view[key] for view in self.views if key in view]
            if gaps and min(gaps) <= 40:
                # A conversational frame can create a weak tie that neither
                # sentence supports. Require another signal for that rescue.
                supported_tie = (
                    len(self.views) == 1
                    or key in lexical
                    or margin >= 0
                    or margin == best
                    or any(key in view for view in self.views[1:])
                )
                if supported_tie and margin >= -2_500 and best - margin <= 2_500:
                    return True
            elif (
                key not in lexical
                and question.count("?") == 1
                and margin < 0
                and best - margin >= 2_500
            ):
                # A semantic-only follower needs stronger support when it
                # trails in every view and the reader prefers another note.
                return False
        close = key in whole and max(whole.values()) - whole[key] <= 25
        # A small change in punctuation can swap two weak near-ties. Do not
        # discard an equally plausible paraphrase for a marginal reader vote.
        if policy.recognizes_unmarked and close and margin == best and margin >= -1_000:
            return True
        # A follow-up can refer back to an earlier sentence. Protect a
        # plausible answer if it wins the reader vote or nearly ties on
        # whole-query similarity. Selective also protects short paraphrases.
        if (
            margin > 0
            and (policy in _SHORT_ANSWERS or len(self.views) > 1)
            and (margin == best or close)
        ):
            return True
        return None

    def keeps(self, note: MemoryRecord, lexical: list[str], policy: RecallPolicy = FOCUSED) -> bool:
        key = note.memory_id
        # A follow-up can shift the full-query ranking. Preserve keyword hits
        # corroborated by an individual sentence, even below its first result.
        if (
            policy in _FOLLOW_UPS
            and self.query.count("?") > 1
            and key in lexical
            and any(key in view for view in self.views[1:])
        ):
            return True
        # A request that the reader could not evaluate supplies no evidence
        # of irrelevance. Preserve its original shortlist, including SQL-only hits.
        if policy in _INDEPENDENT_LEADERS and (not self.answers or key not in self.answers):
            return True
        # A single cutoff is unsafe for lists, independent topics and long prompts.
        if not self.views or self._multiple:
            return True
        if key in lexical:
            if len(self._terms) <= 2 or self.query.casefold() in note.content.casefold():
                return True
            # Preserve exact references such as ticket numbers and version tags.
            references = self._identifiers if policy in _SHORT_ANSWERS else self._references
            if references and references.intersection(_TOKEN.findall(note.content.casefold())):
                return True
        if policy == COMBINED and self.answers and key in self.answers:
            return self._combined(note, lexical, self.answers)
        if policy.uses_reader:
            verdict = self._reader_verdict(note, lexical, policy)
            if verdict is not None:
                return verdict
            # Preserve a leading paraphrase even when several weak results
            # tie closely. Do not demote the first corroborated keyword hit.
            return any(
                key in view
                and (
                    next(iter(view)) == key
                    or lexical[:1] == [key]
                    or (view[key] >= 620 and max(view.values()) - view[key] < 110)
                    or (
                        policy == BALANCED
                        and not self.answers
                        and max(view.values()) - view[key] <= 25
                    )
                )
                for view in self.views
            )
        for view in self.views:
            if key not in view:
                continue
            # A sole semantic match may be a paraphrase with no shared words.
            # Independent first-place agreement is also evidence for retention.
            if len(view) == 1 or (lexical[:1] == [key] and next(iter(view)) == key):
                return True
            if view[key] >= 640 and max(view.values()) - view[key] < 100:
                return True
        return False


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
    support: Support | None = None

    def effective_policy(self, policy: RecallPolicy) -> RecallPolicy:
        if self.backend != "mem0":
            return BASELINE
        if policy.uses_reader and (not self.support or self.support.answers is None):
            return BASELINE
        return policy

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
        if policy.mode == "hybrid" or policy.uses_scores:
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
        # Live retrieval always starts a fresh selection, so feedback or a
        # visibility recheck cannot reuse a previous lookup's candidates.
        return NoteSelector(self).select(policy, preferences)


@dataclass(frozen=True)
class NoteSelector:
    """Prepare one authorized snapshot for comparing multiple retrieval policies."""

    ranks: RankedNotes

    @cached_property
    def _hybrid(self) -> tuple[MemoryRecord, ...]:
        return self._shortlist(BASELINE, {})

    def _shortlist(
        self, policy: RecallPolicy, prefs: dict[str, Preference]
    ) -> tuple[MemoryRecord, ...]:
        # A preference can reorder a relevant match, never inject an unmatched note.
        ordered = sorted(self.ranks.order(policy), key=lambda key: prefs.get(key) != "prefer")
        result = []
        seen = set()
        for key in ordered:
            if key not in self.ranks.notes or prefs.get(key) == "hide":
                continue
            note = snippet(self.ranks.notes[key])
            normalized = note.content.casefold()
            if not normalized or normalized in seen:
                continue
            seen.add(normalized)
            result.append(note)
            if len(result) >= policy.limit:
                break
        return tuple(result)

    def select(
        self, policy: RecallPolicy, preferences: dict[str, Preference] | None = None
    ) -> list[MemoryRecord]:
        policy = self.ranks.effective_policy(policy)
        # Only unpersonalized, full-depth hybrid candidates can be shared.
        # Preferences must be applied before truncation and deduplication.
        prefs = preferences or {}
        reuse = (
            not prefs
            and policy.limit == BASELINE.limit
            and (policy == BASELINE or policy.uses_scores)
        )
        shortlist = self._hybrid if reuse else self._shortlist(policy, prefs)
        support = self.ranks.support
        # Filter the original shortlist. Backfilling a removed slot could bring in
        # a new distraction or undo a user's preference or deduplication.
        if policy.uses_scores and support is not None:
            return [
                note
                for note in shortlist
                if prefs.get(note.memory_id) == "prefer"
                or support.keeps(note, self.ranks.lexical, policy)
            ]
        return list(shortlist)
