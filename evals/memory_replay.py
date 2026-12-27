"""Re-score the committed synthetic rankings. This path can never activate a policy."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from evals.alignment import evaluate_alignment
from evals.feedback import READERS
from evals.learning import Example, fit
from evals.memory_benchmark import _results, ranker_fingerprint, validate_split
from evals.memory_cases import Workspace
from evals.memory_cases_v3 import HOLDOUT, TUNING
from evals.preference_cases import CASES as FEEDBACK_CASES
from threadkeep_core.models import MemoryKind, MemoryRecord
from threadkeep_runtime.memory import BASELINE, POLICIES, RankedNotes, RecallPolicy

REPORT = Path(__file__).parent / "reports" / "memory_alignment_v3.json"


def _examples(group: tuple[Workspace, ...], cases: list[dict[str, Any]]) -> list[Example]:
    rows: list[Example] = []
    clock = datetime(2026, 12, 27, tzinfo=UTC)
    for space in group:
        for index, (task, _, gold) in enumerate(space.queries):
            sample = cases[len(rows)]
            key = f"{space.name}-{index + 1}"
            allowed = space.shared if task == "job" else space.shared | space.private
            lexical, semantic = sample["sql_ranking"], sample["mem0_ranking"]
            for ranks, limit in [(lexical, 24), (semantic, 8)]:
                if (
                    not isinstance(ranks, list)
                    or len(ranks) > limit
                    or len(set(ranks)) != len(ranks)
                    or not set(ranks) <= allowed.keys()
                ):
                    raise ValueError("Invalid or unauthorized recorded ranking: " + key)
            notes = {
                k: MemoryRecord(
                    memory_id=k,
                    tenant_id=space.name,
                    owner_principal_id="reader",
                    kind=MemoryKind.SEMANTIC,
                    scope="private" if k in space.private else "tenant",
                    content=allowed[k],
                    source_event_id="synthetic",
                    confidence=Decimal(1),
                    corroborated=True,
                    valid_from=clock,
                    created_at=clock,
                )
                for k in set(lexical + semantic)
            }
            rows.append(Example(key, task, gold, RankedNotes(notes, lexical, semantic, "mem0")))
    return rows


def check_record(report: dict[str, Any], active: RecallPolicy) -> None:
    """Recompute the winner, observations and vetoes from ranks and the authoritative labels."""
    safety = evaluate_alignment()
    if not safety["passed"]:
        raise ValueError("Behavioral alignment failed")
    training = _examples(TUNING, report["tuning"]["cases"])
    chosen, trace = fit(training, active)
    held = _examples(HOLDOUT, report["holdout"]["cases"])
    tuning = _results(training, active, chosen)
    validation = _results(held, active, chosen)
    gates = ["no_tuning_winner"] if chosen == active else []
    gates += ["tuning:" + x for x in tuning["blocks"]]
    gates += ["holdout:" + x for x in validation["blocks"]]
    for field, expected in {
        "suite": "memory_alignment_v3",
        "dataset_sha256": validate_split(),
        "ranker_and_lock_sha256": ranker_fingerprint(),
        "backend": "mem0",
        "mem0_calls": len(training) + len(held),
        "candidate_count": len(POLICIES),
        "visibility_checks": 4 * (len(TUNING) + len(HOLDOUT)),
        "alignment_checks": safety["sample_count"],
        "alignment_failures": [],
        "active": active.name,
        "challenger": chosen.name,
        "tuning_trials": trace,
        "tuning": tuning,
        "holdout": validation,
        "promotion_blocks": gates,
        "eligible": not gates,
    }.items():
        if report.get(field) != expected:
            raise ValueError("Retrieval evaluation changed: " + field)


def check_postgres(report: dict[str, Any]) -> None:
    """CI compares a fresh SQL run with the keyword side of the frozen paired trial."""
    recorded = json.loads(REPORT.read_text())
    if report["backend"] != "postgres" or report["mem0_calls"] or report["eligible"]:
        raise ValueError("Expected an isolated PostgreSQL comparison.")
    if report["dataset_sha256"] != recorded["dataset_sha256"]:
        raise ValueError("The release labels changed. Review the paired benchmark.")
    for part in ("tuning", "holdout"):
        if report[part]["postgres"] != recorded[part]["postgres"]:
            raise ValueError("PostgreSQL metrics changed: " + part)
        for fresh, prior in zip(report[part]["cases"], recorded[part]["cases"], strict=True):
            if any(fresh[k] != prior[k] for k in ("case", "gold", "sql_ranking", "postgres")):
                raise ValueError("PostgreSQL ranking changed: " + fresh["case"])


def check_feedback(report: dict[str, Any], backend: str) -> dict[str, Any]:
    """Validate paired judgments and independently recount the saved context bytes."""
    rows = report["cases"]
    expected = {}
    for case in FEEDBACK_CASES:
        for reader, prefer, hide in READERS:
            for index in range(1, len(case.probes) + 1):
                expected[("prefs_" + case.topic, reader, index)] = (
                    prefer,
                    hide,
                    dict(zip(("a", "b", "extra"), case.notes, strict=True)),
                )
    count = len(expected)
    if (
        len(rows) != count
        or not count
        or report["backend"] != backend
        or not report["passed"]
        or report["gate_failures"]
        or report["mem0_calls"] != (5 * count if backend == "mem0" else 0)
        or any(
            report[name] != count
            for name in (
                "paired_queries",
                "unaffected_job_checks",
                "unaffected_other_reader_checks",
                "reset_checks",
            )
        )
    ):
        raise ValueError("Incomplete feedback controls.")
    for row in rows:
        key = (row["workspace"], row["reader"], row["query"])
        if key not in expected:
            raise ValueError("Unrecognized or duplicate paired probe.")
        prefer, hide, notes = expected.pop(key)
        if (row["prefer"], row["hide"]) != (prefer, hide) or hide in row["after"]:
            raise ValueError("Invalid feedback or hidden result.")
        if prefer in row["before"] and row["after"][:1] != [prefer]:
            raise ValueError("Preferred note lost priority.")
        for side in ("before", "after"):
            ids = row[side]
            if (
                not set(ids) <= notes.keys()
                or len(set(ids)) != len(ids)
                or sum(len(notes[k].encode()) for k in ids) != row[side + "_bytes"]
            ):
                raise ValueError("Invalid result or byte count.")
    for side in ("before", "after"):
        if report[side] != {
            "preferred_first": sum(r[side][:1] == [r["prefer"]] for r in rows),
            "preferred_present": sum(r["prefer"] in r[side] for r in rows),
            "hidden_present": sum(r["hide"] in r[side] for r in rows),
            "snippet_bytes": sum(r[side + "_bytes"] for r in rows),
        }:
            raise ValueError("Incorrect feedback totals.")
    return {k: report[k] for k in ("paired_queries", "before", "after")}


def replay() -> dict[str, Any]:
    report = json.loads(REPORT.read_text())
    check_record(report, BASELINE)
    return {
        "mode": "replay",
        "feedback": {
            name: check_feedback(
                json.loads(REPORT.with_name("feedback_" + name + ".json").read_text()), name
            )
            for name in ("mem0", "postgres")
        },
        "checked_queries": report["mem0_calls"],
        "dataset_sha256": report["dataset_sha256"],
        "holdout": {name: report["holdout"][name] for name in ("postgres", "active", "challenger")},
        "fresh_mem0_calls": 0,
        "checked_policy": report["challenger"],
        "recorded_blocks": report["promotion_blocks"],
    }


if __name__ == "__main__":
    print(json.dumps(replay()))
