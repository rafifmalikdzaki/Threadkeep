"""Re-score the committed synthetic rankings. This path can never activate a policy."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from evals.alignment import evaluate_alignment
from evals.learning import Example, fit
from evals.memory_benchmark import _results, ranker_fingerprint, validate_split
from evals.memory_cases import Workspace
from evals.memory_cases_v3 import HOLDOUT, TUNING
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


def replay() -> dict[str, Any]:
    report = json.loads(REPORT.read_text())
    check_record(report, BASELINE)
    return {
        "mode": "replay",
        "checked_queries": report["mem0_calls"],
        "fresh_mem0_calls": 0,
        "checked_policy": report["challenger"],
        "recorded_blocks": report["promotion_blocks"],
    }


if __name__ == "__main__":
    print(json.dumps(replay()))
