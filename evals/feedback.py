"""Measure explicit feedback, persistence, isolation and reset on paired local searches."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

from sqlalchemy import text

from evals.memory_benchmark import AuditedRanker, _seed
from evals.memory_cases import Workspace
from evals.preference_cases import CASES
from threadkeep_adapters import Database, ThreadkeepRepository, ThreadkeepSettings
from threadkeep_adapters.recall import MemoryRecall
from threadkeep_runtime.memory import PRECISE, Preference

READERS = (("alice", "a", "b"), ("bob", "b", "a"))


@dataclass(frozen=True)
class Observation:
    ids: list[str]
    size: int


@asynccontextmanager
async def _open(settings: ThreadkeepSettings) -> AsyncIterator[MemoryRecall]:
    db = Database(settings.database_url)
    engine = MemoryRecall(ThreadkeepRepository(db), settings)
    if settings.enable_mem0:
        engine.ranker = AuditedRanker(answers=settings.memory_policy == PRECISE)
    try:
        async with db.tenant_tx("probe") as conn:
            if not await conn.scalar(
                text(
                    "SELECT current_user='threadkeep_app' AND row_security_active('memory_preferences')"
                )
            ):
                raise ValueError("Missing tenant isolation on preferences.")
        yield engine
    finally:
        await engine.close()
        await db.close()


async def _feedback(
    engine: MemoryRecall, space: Workspace, reader: str, key: str, value: Preference
) -> None:
    if not await engine.repo.set_memory_preference(
        tenant_id=space.name, principal_id=reader, memory_id=key, preference=value
    ):
        raise ValueError("Could not apply synthetic reader feedback.")


async def _read(
    engine: MemoryRecall,
    space: Workspace,
    reader: str,
    probe: str,
    *,
    hidden: str | None = None,
    job: bool = False,
) -> Observation:
    if isinstance(engine.ranker, AuditedRanker):
        engine.ranker.allowed = {note for key, note in space.shared.items() if key != hidden}
    matches = await engine.prompt(
        tenant_id=space.name, principal_id=reader, query=probe, shared_only=job
    )
    if matches.backend != ("mem0" if engine.ranker else "postgres"):
        raise ValueError("Missing ranking in feedback evaluation.")
    ids = [item.memory_id for item in matches.items]
    if hidden in ids or not set(ids) <= space.shared.keys():
        raise ValueError("Feedback isolation failed.")
    return Observation(ids, sum(len(item.content.encode()) for item in matches.items))


async def measure_feedback(settings: ThreadkeepSettings) -> dict[str, Any]:
    """Collect before, close all connections and the encoder, then measure the same prompts again."""
    cases = [
        (
            Workspace(
                "prefs_" + case.topic,
                dict(zip(("a", "b", "extra"), case.notes, strict=True)),
                {},
                (),
            ),
            case.probes,
        )
        for case in CASES
    ]
    baseline: dict[tuple[str, str, str], Observation] = {}
    calls = 0
    async with _open(settings) as engine:
        for space, probes in cases:
            await _seed(engine.repo, space)
            for reader, prefer, hide in READERS:
                for probe in probes:
                    baseline[space.name, reader, probe] = await _read(engine, space, reader, probe)
                await _feedback(engine, space, reader, prefer, "prefer")
                await _feedback(engine, space, reader, hide, "hide")
        if isinstance(engine.ranker, AuditedRanker):
            calls += engine.ranker.calls
    rows: list[dict[str, Any]] = []
    async with _open(settings) as reopened:
        for space, probes in cases:
            for reader, prefer, hide in READERS:
                for i, probe in enumerate(probes, start=1):
                    old = baseline[space.name, reader, probe]
                    new = await _read(reopened, space, reader, probe, hidden=hide)
                    if prefer in new.ids and new.ids[0] != prefer:
                        raise ValueError("A matched preferred note was not prioritized.")
                    # Personal chat feedback must never alter a job or a neutral reader's context.
                    for user, job in [(reader, True), ("observer", False)]:
                        if await _read(reopened, space, user, probe, job=job) != old:
                            raise ValueError("Personal feedback affected an unrelated prompt.")
                    rows.append(
                        {
                            "workspace": space.name,
                            "reader": reader,
                            "query": i,
                            "prefer": prefer,
                            "hide": hide,
                            "before": old.ids,
                            "after": new.ids,
                            "before_bytes": old.size,
                            "after_bytes": new.size,
                        }
                    )
                for key in (prefer, hide):
                    await _feedback(reopened, space, reader, key, "normal")
                for probe in probes:
                    if (
                        await _read(reopened, space, reader, probe)
                        != baseline[space.name, reader, probe]
                    ):
                        raise ValueError("Reset did not restore the original ranking.")
        if isinstance(reopened.ranker, AuditedRanker):
            calls += reopened.ranker.calls
    if settings.enable_mem0 and calls != 5 * len(rows):
        raise ValueError("Missing measurements for paired comparisons.")

    def totals(key: str) -> dict[str, int]:
        return {
            "preferred_first": sum(r[key][:1] == [r["prefer"]] for r in rows),
            "preferred_present": sum(r["prefer"] in r[key] for r in rows),
            "hidden_present": sum(r["hide"] in r[key] for r in rows),
            "snippet_bytes": sum(r[key + "_bytes"] for r in rows),
        }

    before = totals("before")
    after = totals("after")
    failures = [
        f"{r['workspace']}-{r['reader']}-{r['query']}:lost_preference"
        for r in rows
        if r["prefer"] in r["before"] and r["prefer"] not in r["after"]
    ]
    if after["preferred_first"] <= before["preferred_first"]:
        failures.append("no_first_choice_gain")
    if after["hidden_present"]:
        failures.append("hidden_leak")
    return {
        "suite": "personal_feedback_v1",
        "backend": "mem0" if settings.enable_mem0 else "postgres",
        "policy": settings.memory_policy.name if settings.enable_mem0 else "keyword-3",
        "method": "Synthetic opposing reader choices applied directly to three matched shared notes per workspace. Same probes before and after reopening storage and the ranker. No provider calls, fitted weights or private user data.",
        "workspaces": len(cases),
        "paired_queries": len(rows),
        "mem0_calls": calls,
        "before": before,
        "after": after,
        "unaffected_job_checks": len(rows),
        "unaffected_other_reader_checks": len(rows),
        "reset_checks": len(rows),
        "gate_failures": failures,
        "passed": not failures,
        "cases": rows,
    }
