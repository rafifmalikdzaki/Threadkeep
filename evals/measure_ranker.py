"""Paired, local ranker cost check. Run from the root of a full Git checkout."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import resource
import select
import subprocess
import tempfile
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from statistics import median
from time import monotonic_ns
from typing import Any

from evals.memory_benchmark import ranker_fingerprint
from evals.memory_cases_v18 import HOLDOUT
from evals.memory_replay import REPORT, _examples, check_record
from threadkeep_adapters.recall import _parse_answers, _parse_rankings, ranker_environment
from threadkeep_runtime.memory import BASELINE, assessable, reader_question, support_queries

BEFORE = "741998333773d9db8cf6a40d391a8149ac6c2628"
BEFORE_SHA = "be17863d76546c6691d01167a14fa90e3fb524e4ec6067e262fdfb5c582547d4"
ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT / "integrations/mem0"
STATE = ROOT / ".threadkeep-data/mem0"


@dataclass(frozen=True)
class Request:
    question: str
    notes: list[str]
    expected: list[int]
    authorized_positions: set[int]
    expected_views: list[list[tuple[int, int]]]
    snippets: list[str]
    expected_margins: list[int]


def workload(report: dict[str, Any]) -> list[Request]:
    """Use identical authorized candidates and the exact recorded hybrid shortlist."""
    check_record(report, BASELINE)
    if not report["eligible"] or not report["feedback"]["passed"]:
        raise ValueError("Cost comparison requires an eligible filter and passing feedback.")
    samples = _examples(HOLDOUT, report["holdout"]["cases"])
    spaces = [space for space in HOLDOUT for _ in space.queries]
    requests = []
    for row, space in zip(samples, spaces, strict=True):
        pool = row.ranks
        assert pool.support
        allowed = space.shared if row.task == "job" else space.shared | space.private
        # All seeded notes share a timestamp. SQL breaks recency ties by ID.
        keys = list(dict.fromkeys([*pool.lexical, *sorted(allowed)]))
        question = pool.support.query
        shortlist = pool.select(BASELINE) if assessable(question) else []
        answers = pool.support.answers or {}
        requests.append(
            Request(
                question,
                [allowed[k] for k in keys],
                [keys.index(k) for k in pool.semantic],
                {keys.index(k) for k in pool.notes},
                [
                    [(keys.index(k), score) for k, score in view.items()]
                    for view in pool.support.views
                ],
                [n.content for n in shortlist],
                [answers[n.memory_id] for n in shortlist],
            )
        )
    return requests


def _cpu() -> Decimal:
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    return Decimal(str(usage.ru_utime)) + Decimal(str(usage.ru_stime))


def _ms(ns: int | Decimal) -> str:
    return str((Decimal(str(ns)) / 1_000_000).quantize(Decimal("0.01")))


def _run(script: Path, batch: list[Request], *, original: bool) -> dict[str, Any]:
    samples = []
    searches = checked = 0
    first = 0
    before = _cpu()
    started = monotonic_ns()
    with subprocess.Popen(
        [str(PROJECT / ".venv/bin/python"), "-I", "-u", str(script)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        cwd=STATE,
        env=ranker_environment(STATE),
    ) as proc:

        def send(**data: object) -> Any:
            assert proc.stdin and proc.stdout
            proc.stdin.write(json.dumps(data).encode() + b"\n")
            proc.stdin.flush()
            if not select.select([proc.stdout], [], [], 30)[0]:
                proc.kill()
                raise TimeoutError("No reply from local ranker.")
            return json.loads(proc.stdout.readline())

        for request in batch:
            start = monotonic_ns()
            q, notes = request.question, request.notes
            if original:
                actual = send(query=q, notes=notes)
                searches += 1
            else:
                queries = [q, *support_queries(q)]
                ranked = _parse_rankings(
                    send(queries=queries, notes=notes), len(notes), len(queries)
                )
                actual = [index for index, _ in ranked[0]]
                # Supplemental searches may only rescue original candidates.
                observed = [
                    [(i, value) for i, value in view if i in request.authorized_positions]
                    for view in ranked
                ]
                if observed != request.expected_views:
                    raise ValueError("Semantic evidence changed.")
                searches += len(queries)
                if request.snippets:
                    values = send(question=reader_question(q), snippets=request.snippets)
                    if _parse_answers(values, len(request.snippets)) != request.expected_margins:
                        raise ValueError("Answerability scores changed.")
                    checked += len(request.snippets)
            if actual != request.expected:
                raise ValueError("The whole-query rankings changed.")
            finished = monotonic_ns()
            samples.append(finished - start)
            if len(samples) == 1:
                first = finished - started
        assert proc.stdin
        proc.stdin.close()
        try:
            if proc.wait(timeout=30):
                raise RuntimeError("Ranker failed.")
        except subprocess.TimeoutExpired:
            proc.kill()
            raise
    elapsed = monotonic_ns() - started
    cpu = _cpu() - before
    warm = sorted(samples[1:])
    return {
        "version": "original" if original else "current",
        "verified_responses": len(batch),
        "requests": len(samples),
        "searches": searches,
        "snippets_scored": checked,
        "startup_and_first_ms": _ms(first),
        "warm_p50_ms": _ms(median(Decimal(t) for t in warm)),
        "warm_p95_ms": _ms(warm[(95 * len(warm) - 1) // 100]),
        "cpu_seconds": str(cpu.quantize(Decimal("0.01"))),
        "wall_seconds": str((Decimal(elapsed) / 10**9).quantize(Decimal("0.01"))),
    }


def measure() -> dict[str, Any]:
    report = json.loads(REPORT.read_text())
    batch = workload(report)
    pinned = subprocess.check_output(
        ["git", "show", BEFORE + ":integrations/mem0/rank.py"], cwd=ROOT
    )
    if hashlib.sha256(pinned).hexdigest() != BEFORE_SHA:
        raise ValueError("Unexpected historical ranker.")
    with tempfile.TemporaryDirectory() as directory:
        old = Path(directory) / "rank.py"
        old.write_bytes(pinned)
        runs = [
            _run(old if original else PROJECT / "rank.py", batch, original=original)
            for original in (True, False, False, True, True, False)
        ]
    return {
        "method": "One offline child per run. Same locked environment and fixed inputs. Each version must match the recorded whole-query positions. Current ranks must reproduce all filtered score views and reader margins. Includes startup, IPC, validation and shutdown. Excludes SQL and prompt assembly. Warm percentiles exclude the first request.",
        "platform": platform.system(),
        "architecture": platform.machine(),
        "available_cpus": len(os.sched_getaffinity(0))
        if hasattr(os, "sched_getaffinity")
        else os.cpu_count(),
        "before": BEFORE,
        "ranker_and_lock_sha256": ranker_fingerprint(),
        "dataset_sha256": report["dataset_sha256"],
        "suite": report["suite"],
        "policies": {"original": report["active"], "current": report["challenger"]},
        "runs": runs,
        "medians": {
            label: {
                field: str(median(Decimal(run[field]) for run in runs if run["version"] == label))
                for field in (
                    "startup_and_first_ms",
                    "warm_p50_ms",
                    "warm_p95_ms",
                    "cpu_seconds",
                    "wall_seconds",
                )
            }
            for label in ("original", "current")
        },
    }


if __name__ == "__main__":
    print(json.dumps(measure(), indent=2))
