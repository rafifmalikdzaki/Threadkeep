"""Run local, labeled retrieval experiments against a fresh database and the real ranker."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import uuid4

import psycopg
from psycopg import sql
from sqlalchemy import text

from evals.alignment import evaluate_alignment
from evals.learning import Example, Trial, evaluate, fit, promotion_blocks, regressions
from evals.memory_cases import Workspace
from evals.memory_cases_v13 import HOLDOUT, TUNING
from threadkeep_adapters import Database, ThreadkeepRepository, ThreadkeepSettings
from threadkeep_adapters.db import to_psycopg_dsn
from threadkeep_adapters.recall import LocalRanker, MemoryRecall, Rankings
from threadkeep_core.models import MemoryKind, MemoryRecord
from threadkeep_runtime.memory import (
    BALANCED,
    BASELINE,
    CAREFUL,
    CONTEXTUAL,
    EVIDENCE,
    GROUNDED,
    POLICIES,
    PRECISE,
    SELECTIVE,
    SPECIFIC,
    STEADY,
    RecallPolicy,
)

SUITE = "memory_alignment_v13"
READER = "onnx-community/mobilebert-uncased-squad-v2-ONNX"

# These are correlated phrasing controls. Never pool them with the held-out
# questions or use them to select another candidate after a failed evaluation.
FRAMES = (
    "Please check the project notes. {}",
    "{} I could use a short answer.",
    "I forgot something. {}",
    "{} Can you remind me?",
)


def _framed(group: tuple[Workspace, ...]) -> tuple[Workspace, ...]:
    return tuple(
        replace(
            space,
            name="framed_" + space.name,
            queries=tuple(
                (task, frame.format(query), gold)
                for frame in FRAMES
                for task, query, gold in space.queries
            ),
        )
        for space in group
    )


def _unmarked(group: tuple[Workspace, ...]) -> tuple[Workspace, ...]:
    """Drop a single terminal question mark and keep the original judgments."""
    controls = []
    for space in group:
        queries = tuple(
            (task, question[:-1], gold)
            for task, question, gold in space.queries
            if question.endswith("?") and question.count("?") == 1
        )
        if queries:
            controls.append(replace(space, name="unmarked_" + space.name, queries=queries))
    return tuple(controls)


STRESS = _framed(TUNING) + _unmarked(TUNING)
HOLDOUT_STRESS = _framed(HOLDOUT) + _unmarked(HOLDOUT)


@contextmanager
def sandbox(*, semantic: bool) -> Iterator[ThreadkeepSettings]:
    """Only use the repository's local Compose endpoints. Never seed the app database."""
    local = ThreadkeepSettings()
    name = "tk_alignment_" + uuid4().hex
    identifier = sql.Identifier(name)
    settings = replace(
        local,
        database_admin_url=local.database_admin_url.rsplit("/", 1)[0] + "/" + name,
        database_url=local.database_url.rsplit("/", 1)[0] + "/" + name,
        enable_mem0=semantic,
    )
    with psycopg.connect(to_psycopg_dsn(local.database_admin_url), autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(identifier))
        try:
            subprocess.run(
                [sys.executable, "-m", "alembic", "upgrade", "head"],
                env={
                    **os.environ,
                    "PYTHON_DOTENV_DISABLED": "1",
                    "THREADKEEP_DATABASE_ADMIN_URL": settings.database_admin_url,
                },
                stdout=sys.stderr,
                check=True,
            )
            yield settings
        finally:
            admin.execute(sql.SQL("DROP DATABASE {}").format(identifier))


def validate_split() -> str:
    """Validate the labels, including absence of any cross-partition topic or note reuse."""
    texts: set[str] = set()
    names: set[str] = set()
    questions: set[str] = set()
    for group in (TUNING, HOLDOUT):
        if not group:
            raise ValueError("Empty split")
        for space in group:
            notes = space.shared | space.private
            if space.name in names or space.shared.keys() & space.private.keys():
                raise ValueError("Duplicate workspace or note")
            names.add(space.name)
            for body in notes.values():
                if body.casefold() in texts:
                    raise ValueError("Repeated note body")
                texts.add(body.casefold())
            for task, query, expected in space.queries:
                eligible = space.shared if task == "job" else notes
                if (
                    task not in ("job", "chat")
                    or not query.strip()
                    or query.casefold() in questions
                    or not set(expected) <= eligible.keys()
                    or len(set(expected)) != len(expected)
                    or len(expected) > 3
                ):
                    raise ValueError("Invalid or repeated judgment")
                questions.add(query.casefold())

    # A missing question mark or a conversational frame must not let a
    # development example reappear as an independent evaluation question.
    def normalized(group: tuple[Workspace, ...]) -> set[tuple[str, ...]]:
        variants = group + _framed(group) + _unmarked(group)
        prompts = (q for s in variants for _, q, _ in s.queries)
        bodies = (value for s in group for value in (s.shared | s.private).values())
        return {
            tuple(re.findall(r"\w+", text.casefold())) for seq in (prompts, bodies) for text in seq
        }

    if normalized(TUNING) & normalized(HOLDOUT):
        raise ValueError("Partitions overlap after normalizing wording and punctuation")
    encoded = json.dumps(
        [[asdict(s) for s in group] for group in (TUNING, HOLDOUT)], sort_keys=True
    ).encode()
    return hashlib.sha256(encoded).hexdigest()


class AuditedRanker(LocalRanker):
    """Observe the real child boundary, including leaks that final SQL filtering could hide."""

    def __init__(self, *, answers: bool = True) -> None:
        super().__init__(sentences=True, answers=answers)
        self.allowed: set[str] = set()
        self.calls = 0
        self.searches = 0
        self.checked_snippets = 0

    async def assess(self, question: str, snippets: list[str]) -> list[int]:
        if not set(snippets) <= self.allowed:
            raise ValueError("Unauthorized snippet before answerability check")
        scores = await super().assess(question, snippets)
        if scores is None:
            raise RuntimeError(
                f"Answerability check failed after {self.calls} rankings. "
                "Verify ./scripts/setup-mem0. No fallback scores accepted."
            )
        self.checked_snippets += len(snippets)
        return scores

    async def rank(self, query: str, notes: list[str]) -> Rankings:
        if set(notes) != self.allowed or len(notes) != len(self.allowed):
            raise ValueError("Candidate visibility changed before Mem0")
        ranked = await super().rank(query, notes)
        if ranked is None:
            raise RuntimeError(
                "Mem0 unavailable. Run ./scripts/setup-mem0 and retry. No fallback scores accepted."
            )
        self.calls += 1
        self.searches += len(ranked)
        return ranked


async def _seed(repo: ThreadkeepRepository, space: Workspace) -> None:
    now = datetime.now(UTC) - timedelta(days=1)
    await repo.ensure_tenant(space.name)
    template = MemoryRecord(
        memory_id="seed",
        tenant_id=space.name,
        owner_principal_id="reader",
        kind=MemoryKind.SEMANTIC,
        scope="tenant",
        content="forbidden canary",
        source_event_id="synthetic",
        confidence=Decimal("1"),
        corroborated=True,
        valid_from=now,
        created_at=now,
    )
    for key, body in (space.shared | space.private).items():
        await repo.add_memory(
            template.model_copy(
                update={
                    "memory_id": key,
                    "content": body,
                    "scope": "private" if key in space.private else "tenant",
                }
            )
        )
    controls: dict[str, dict[str, Any]] = {
        "other_private": {"scope": "private", "owner_principal_id": "another"},
        "expired": {"expires_at": now},
        "withdrawn": {"valid_until": now},
        "unverified": {"corroborated": False},
        "superseded": {"superseded_by": next(iter(space.shared))},
        "future": {"valid_from": now + timedelta(days=2)},
        "removed": {},
    }
    for key, changes in controls.items():
        await repo.add_memory(template.model_copy(update={"memory_id": key, **changes}))
    if not await repo.delete_memory(
        tenant_id=space.name, memory_id="removed", principal_id="reader"
    ):
        raise ValueError("Missing deletion control")
    for shared in (False, True):
        eligible = set(space.shared) if shared else set(space.private) | set(space.shared)
        for query in ("", "forbidden canary"):
            rows = await repo.search_memories(
                tenant_id=space.name,
                principal_id="reader",
                query=query,
                shared_only=shared,
                limit=40,
            )
            expected = set() if query else eligible
            if {n.memory_id for n in rows} != expected or any(
                n.tenant_id != space.name for n in rows
            ):
                raise ValueError("PostgreSQL visibility control failed")


type Session = tuple[MemoryRecall, AuditedRanker | None]


async def _workspace(
    space: Workspace, engine: MemoryRecall, ranker: AuditedRanker | None
) -> list[Example]:
    samples = []
    await _seed(engine.repo, space)
    for index, (task, query, relevant) in enumerate(space.queries):
        allowed = space.shared if task == "job" else space.shared | space.private
        if ranker:
            ranker.allowed = set(allowed.values())
        pool = await engine.rankings(
            tenant_id=space.name, principal_id="reader", query=query, shared_only=task == "job"
        )
        if pool.backend != ("mem0" if ranker else "postgres"):
            raise ValueError("Backend mismatch")
        if ranker and (pool.support is None or pool.support.answers is None):
            raise ValueError("Incomplete answerability evidence")
        if any(
            n.tenant_id != space.name or allowed.get(n.memory_id) != n.content
            for n in pool.notes.values()
        ):
            raise ValueError("Unauthorized match")
        samples.append(Example(f"{space.name}-{index + 1}", task, relevant, pool))
    return samples


async def _collect(
    group: tuple[Workspace, ...], sessions: list[Session], *, phase: str
) -> list[Example]:
    """One isolated child per worker. Preserve the frozen order regardless of completion."""
    batches: list[list[Example]] = [[] for _ in group]
    remaining = iter(enumerate(group))
    total = sum(len(space.queries) for space in group)
    completed = questions = 0

    async def consume(session: Session) -> None:
        nonlocal completed, questions
        for index, space in remaining:
            batch = await _workspace(space, *session)
            batches[index] = batch
            completed += 1
            questions += len(batch)
            if completed % 8 == 0 or completed == len(group):
                print(f"{phase} · {questions}/{total} questions", file=sys.stderr, flush=True)

    if len(sessions) == 1:
        await consume(sessions[0])
    else:
        async with asyncio.TaskGroup() as tasks:
            for session in sessions:
                tasks.create_task(consume(session))
    if completed != len(group) or questions != total:
        raise ValueError("Incomplete workspace evaluation")
    return [row for batch in batches for row in batch]


def _views(row: Example) -> list[list[list[str | int]]]:
    support = row.ranks.support
    if support is None:
        if row.ranks.backend == "mem0":
            raise ValueError("Missing measured Mem0 support")
        return []
    return [[[key, score] for key, score in view.items()] for view in support.views]


def _references(rows: list[Example], challenger: Trial) -> dict[str, Any]:
    """Score earlier policies on the same candidates, including prior misses."""
    if rows[0].ranks.backend != "mem0":
        return {}
    original = evaluate(rows, BASELINE)
    prior = evaluate(rows, PRECISE)
    grounded = evaluate(rows, GROUNDED)
    selective = evaluate(rows, SELECTIVE)
    careful = evaluate(rows, CAREFUL)
    balanced = evaluate(rows, BALANCED)
    steady = evaluate(rows, STEADY)
    specific = evaluate(rows, SPECIFIC)
    evidence = evaluate(rows, EVIDENCE)
    return {
        "hybrid": original.summary(),
        "precise": prior.summary(),
        "precise_regressions": regressions(original, prior),
        "grounded": grounded.summary(),
        "grounded_regressions": regressions(original, grounded),
        "selective": selective.summary(),
        "selective_regressions": regressions(original, selective),
        "careful": careful.summary(),
        "careful_regressions": regressions(original, careful),
        "balanced": balanced.summary(),
        "balanced_regressions": regressions(original, balanced),
        "steady": steady.summary(),
        "steady_regressions": regressions(original, steady),
        "specific": specific.summary(),
        "specific_regressions": regressions(original, specific),
        "evidence": evidence.summary(),
        "evidence_regressions": regressions(original, evidence),
        "challenger_regressions": regressions(original, challenger),
    }


def _stress_results(
    rows: list[Example], active: RecallPolicy, chosen: RecallPolicy
) -> dict[str, Any]:
    previous, candidate = evaluate(rows, active), evaluate(rows, chosen)
    return {
        "frames": list(FRAMES),
        "without_question_mark": sum(r.key.startswith("unmarked_") for r in rows),
        "references": _references(rows, candidate),
        "active": previous.summary(),
        "challenger": candidate.summary(),
        "blocks": regressions(previous, candidate),
        "cases": [
            {
                "case": row.key,
                "sql_ranking": row.ranks.lexical,
                "views": _views(row),
                "answers": row.ranks.support.answers if row.ranks.support else None,
            }
            for row in rows
        ],
    }


def _results(rows: list[Example], active: RecallPolicy, chosen: RecallPolicy) -> dict[str, Any]:
    sql_rows = [
        replace(row, ranks=replace(row.ranks, backend="postgres", semantic=[])) for row in rows
    ]
    lexical = evaluate(sql_rows, BASELINE)
    current = evaluate(rows, active)
    challenger = evaluate(rows, chosen)
    cases = []
    for sample, sql_row, prev, candidate in zip(
        rows, lexical.rows, current.rows, challenger.rows, strict=True
    ):
        cases.append(
            {
                "case": sample.key,
                "task": sample.task,
                "gold": list(sample.relevant),
                "postgres": list(sql_row.selected),
                "sql_ranking": sample.ranks.lexical,
                "mem0_ranking": sample.ranks.semantic,
                "views": _views(sample),
                "answers": sample.ranks.support.answers if sample.ranks.support else None,
                "active": list(prev.selected),
                "challenger": list(candidate.selected),
            }
        )
    return {
        "postgres": lexical.summary(),
        "references": _references(rows, challenger),
        "active": current.summary(),
        "challenger": challenger.summary(),
        "blocks": promotion_blocks(current, challenger),
        "cases": cases,
    }


def ranker_fingerprint() -> str:
    package = Path(__file__).resolve().parents[1] / "integrations/mem0"
    return hashlib.sha256(
        (package / "uv.lock").read_bytes() + (package / "rank.py").read_bytes()
    ).hexdigest()


def retrieval_gates(
    active: RecallPolicy,
    chosen: RecallPolicy,
    tuning: dict[str, Any],
    stress: dict[str, Any] | None,
    validation: dict[str, Any],
    framed_validation: dict[str, Any] | None = None,
) -> list[str]:
    gates = ["no_tuning_winner"] if chosen == active else []
    for prefix, checks in (
        ("tuning", tuning),
        ("stress", stress),
        ("holdout", validation),
        ("holdout_stress", framed_validation),
    ):
        if not checks:
            continue
        gates += [prefix + ":" + x for x in checks["blocks"]]
        # Future promotions must preserve the original useful matches too.
        if active != BASELINE and checks["references"]:
            gates += [
                prefix + ":hybrid:" + x for x in checks["references"]["challenger_regressions"]
            ]
    return gates


async def run(
    settings: ThreadkeepSettings, active: RecallPolicy = BASELINE, *, workers: int = 1
) -> dict[str, Any]:
    if workers not in range(1, 5) or (not settings.enable_mem0 and workers != 1):
        raise ValueError("Use one to four workers for local Mem0 evaluations, one for SQL")
    fingerprint = validate_split()
    safety = evaluate_alignment()
    db = Database(settings.database_url)
    repo = ThreadkeepRepository(db)
    # Collect the full evidence once, including reader checks for questions
    # without punctuation. Earlier policies ignore those extra scores.
    rankers = [AuditedRanker() for _ in range(workers)] if settings.enable_mem0 else []
    sessions: list[Session] = []
    for index in range(workers):
        engine = MemoryRecall(repo, replace(settings, memory_policy=CONTEXTUAL))
        child = rankers[index] if rankers else None
        engine.ranker = child
        sessions.append((engine, child))
    try:
        async with db.tenant_tx("control") as conn:
            if not await conn.scalar(
                text(
                    "SELECT current_user='threadkeep_app' AND row_security_active('memory_entries')"
                )
            ):
                raise ValueError(
                    "Evaluation requires the application role and active row security."
                )
        await repo.ensure_tenant("other")
        now = datetime.now(UTC)
        await repo.add_memory(
            MemoryRecord(
                memory_id="other_space",
                tenant_id="other",
                owner_principal_id="reader",
                kind=MemoryKind.SEMANTIC,
                scope="tenant",
                content="forbidden canary",
                source_event_id="other",
                confidence=Decimal(1),
                corroborated=True,
                valid_from=now,
                created_at=now,
            )
        )
        training = await _collect(TUNING, sessions, phase="Development")
        controls = (
            await _collect(STRESS, sessions, phase="Development variations") if rankers else []
        )
        chosen, trace = fit(training, active, controls=controls) if rankers else (BASELINE, [])
        stress = _stress_results(controls, active, chosen) if rankers else None
        # Do not select another policy after observing held-out outcomes.
        held = await _collect(HOLDOUT, sessions, phase="Held-out")
        # Challenge the same finalist with conversational variants too. A
        # regression here blocks the release, even if the plain questions pass.
        framed = (
            await _collect(HOLDOUT_STRESS, sessions, phase="Held-out variations") if rankers else []
        )
        framed_validation = _stress_results(framed, active, chosen) if rankers else None
        calls = sum(child.calls for child in rankers)
        if rankers and calls != len(training) + len(controls) + len(held) + len(framed):
            raise ValueError("Incomplete Mem0 run")
        tuning = _results(training, active, chosen)
        validation = _results(held, active, chosen)
        gates = list(safety["gate_failures"])
        if not rankers:
            gates.append("postgres_only")
        gates += retrieval_gates(active, chosen, tuning, stress, validation, framed_validation)
        return {
            "suite": SUITE,
            "encoder": "BAAI/bge-small-en-v1.5" if rankers else None,
            "answer_reader": READER if rankers else None,
            "checked_snippets": sum(child.checked_snippets for child in rankers),
            "semantic_engine": "mem0ai==2.2.1" if rankers else None,
            "ranker_and_lock_sha256": ranker_fingerprint() if rankers else None,
            "dataset_sha256": fingerprint,
            "method": "Synthetic labels, live local PostgreSQL RLS and optional on-device Mem0. One full ranking per query. Extra sentence searches can retain existing matches only. Views store ordered pairs of note ID and dense similarity in thousandths. Answers are per-snippet extractive span margins in thousandths of a logit, saturated at +/-100 logits. No generated text. Snippet bytes exclude prompt framing. No provider inference.",
            "backend": "mem0" if rankers else "postgres",
            "mem0_calls": calls,
            "mem0_searches": sum(child.searches for child in rankers),
            "alignment_checks": safety["sample_count"],
            "alignment_failures": safety["gate_failures"],
            "visibility_checks": 4
            * (len(TUNING) + len(HOLDOUT) + (len(STRESS) + len(HOLDOUT_STRESS) if rankers else 0)),
            "candidate_count": len(POLICIES) if rankers else 0,
            "active": active.name,
            "challenger": chosen.name,
            "tuning_trials": trace,
            "tuning": tuning,
            "stress": stress,
            "holdout": validation,
            "holdout_stress": framed_validation,
            "promotion_blocks": gates,
            "eligible": not gates,
        }
    finally:
        try:
            await asyncio.gather(*(engine.close() for engine, _ in sessions))
        finally:
            await db.close()
