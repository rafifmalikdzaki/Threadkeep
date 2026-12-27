"""Re-score the committed synthetic rankings. This path can never activate a policy."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from evals.alignment import evaluate_alignment
from evals.feedback import READERS
from evals.learning import Example, fit
from evals.memory_benchmark import (
    HOLDOUT_STRESS,
    READER,
    STRESS,
    SUITE,
    _results,
    _stress_results,
    ranker_fingerprint,
    retrieval_gates,
    validate_split,
)
from evals.memory_cases import Workspace
from evals.memory_cases_v18 import HOLDOUT, TUNING
from evals.preference_cases import CASES as FEEDBACK_CASES
from threadkeep_core.models import MemoryKind, MemoryRecord
from threadkeep_core.policy import redact_secrets
from threadkeep_runtime.memory import (
    BASELINE,
    POLICIES,
    RankedNotes,
    RecallPolicy,
    Support,
    assessable,
    support_queries,
)

REPORT = Path(__file__).parent / "reports" / (SUITE + ".json")


def _support(query: str, raw: object, allowed: set[str]) -> Support:
    query = redact_secrets(query.strip()[:512])
    if not isinstance(raw, list) or len(raw) != 1 + len(support_queries(query)):
        raise ValueError("Missing or extra score views")
    views = []
    for view in raw:
        if not isinstance(view, list) or len(view) > 8:
            raise ValueError("Invalid Mem0 score view")
        scores: dict[str, int] = {}
        for hit in view:
            if not isinstance(hit, list) or len(hit) != 2:
                raise ValueError("Invalid scored match")
            key, score = hit
            if not isinstance(key, str) or key not in allowed or key in scores:
                raise ValueError("Duplicate or unauthorized scored match")
            if type(score) is not int or not 570 <= score <= 1000:
                raise ValueError("Invalid similarity")
            scores[key] = score
        views.append(scores)
    return Support(query, tuple(views))


def _examples(group: tuple[Workspace, ...], cases: list[dict[str, Any]]) -> list[Example]:
    if not isinstance(cases, list) or len(cases) != sum(len(s.queries) for s in group):
        raise ValueError("Incomplete or extra retrieval cases")
    rows: list[Example] = []
    clock = datetime(2026, 12, 27, tzinfo=UTC)
    for space in group:
        for index, (task, query, gold) in enumerate(space.queries):
            sample = cases[len(rows)]
            key = f"{space.name}-{index + 1}"
            allowed = space.shared if task == "job" else space.shared | space.private
            evidence = _support(query, sample.get("views"), set(allowed))
            lexical = sample["sql_ranking"]
            semantic = sample.get("mem0_ranking", list(evidence.views[0]))
            for ranks, limit in [(lexical, 24), (semantic, 8)]:
                if (
                    not isinstance(ranks, list)
                    or len(ranks) > limit
                    or len(set(ranks)) != len(ranks)
                    or not set(ranks) <= allowed.keys()
                ):
                    raise ValueError("Invalid or unauthorized recorded ranking: " + key)
            if list(evidence.views[0]) != semantic:
                raise ValueError("Mem0 ranking and score view disagree: " + key)
            if any(not set(view) <= set(lexical + semantic) for view in evidence.views[1:]):
                raise ValueError("Supplemental score introduced a new candidate: " + key)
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
            pool = RankedNotes(notes, lexical, semantic, "mem0", evidence)
            expected = (
                {n.memory_id for n in pool.select(BASELINE)}
                if assessable(evidence.query)
                else set()
            )
            scores = sample.get("answers")
            if (
                not isinstance(scores, dict)
                or set(scores) != expected
                or any(type(v) is not int or abs(v) > 100_000 for v in scores.values())
            ):
                raise ValueError("Invalid or incomplete answerability scores: " + key)
            scored = replace(pool, support=replace(evidence, answers=scores))
            rows.append(Example(key, task, gold, scored))
    return rows


def check_record(report: dict[str, Any], active: RecallPolicy) -> None:
    """Recompute the winner, observations and vetoes from ranks and the authoritative labels."""
    safety = evaluate_alignment()
    if not safety["passed"]:
        raise ValueError("Behavioral alignment failed")
    training = _examples(TUNING, report["tuning"]["cases"])
    controls = _examples(STRESS, report["stress"]["cases"])
    chosen, trace = fit(training, active, controls=controls)
    stress = _stress_results(controls, active, chosen)
    held = _examples(HOLDOUT, report["holdout"]["cases"])
    tuning = _results(training, active, chosen)
    validation = _results(held, active, chosen)
    framed = _examples(HOLDOUT_STRESS, report["holdout_stress"]["cases"])
    framed_validation = _stress_results(framed, active, chosen)
    gates = retrieval_gates(active, chosen, tuning, stress, validation, framed_validation)
    measured = training + controls + held + framed
    for field, expected in {
        "suite": SUITE,
        "dataset_sha256": validate_split(),
        "ranker_and_lock_sha256": ranker_fingerprint(),
        "backend": "mem0",
        "encoder": "BAAI/bge-small-en-v1.5",
        "semantic_engine": "mem0ai==2.2.1",
        "answer_reader": READER,
        "checked_snippets": sum(
            len(r.ranks.support.answers or {}) for r in measured if r.ranks.support
        ),
        "mem0_calls": len(measured),
        "mem0_searches": sum(len(r.ranks.support.views) for r in measured if r.ranks.support),
        "candidate_count": len(POLICIES),
        "visibility_checks": 4 * (len(TUNING) + len(HOLDOUT) + len(STRESS) + len(HOLDOUT_STRESS)),
        "alignment_checks": safety["sample_count"],
        "alignment_failures": [],
        "active": active.name,
        "challenger": chosen.name,
        "tuning_trials": trace,
        "tuning": tuning,
        "stress": stress,
        "holdout": validation,
        "holdout_stress": framed_validation,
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


def paired_changes(
    cases: list[dict[str, Any]], *, include_ids: bool = False
) -> dict[str, dict[str, Any]]:
    """Describe the verified held-out rows without pooling unrelated questions."""

    def pairs(rows: list[dict[str, Any]], field: str) -> set[tuple[str, str]]:
        # The same note may be relevant to one question and wrong for the next.
        return {(row["case"], key) for row in rows for key in row[field]}

    result: dict[str, dict[str, Any]] = {}
    for task in ("chat", "job"):
        rows = [row for row in cases if row["task"] == task]
        gold = pairs(rows, "gold")
        before, after = pairs(rows, "active"), pairs(rows, "challenger")
        unanswered = [row for row in rows if not row["gold"]]
        false_matches = [row["case"] for row in unanswered if row["challenger"]]
        result[task] = {
            "queries": len(rows),
            "relevant_kept": len(before & after & gold),
            "relevant_lost": len((before - after) & gold),
            "relevant_gained": len((after - before) & gold),
            "relevant_still_missing": len(gold - before - after),
            "irrelevant_removed": len(before - after - gold),
            "irrelevant_added": len(after - before - gold),
            "irrelevant_remaining": len(after - gold),
            "no_match_queries": len(unanswered),
            "no_match_with_results_before": sum(bool(row["active"]) for row in unanswered),
            "no_match_with_results_after": len(false_matches),
        }
        if include_ids:
            result[task]["unanswered_with_results"] = false_matches
            result[task]["missed_relevant"] = sorted({case for case, _ in gold - after})
    return result


def replay(*, include_ids: bool = False) -> dict[str, Any]:
    report = json.loads(REPORT.read_text())
    check_record(report, BASELINE)
    feedback = json.loads(REPORT.with_name("feedback_mem0.json").read_text())
    selected = report["challenger"] if report["eligible"] else report["active"]
    if report.get("feedback") != feedback or feedback["policy"] != selected:
        raise ValueError("Paired feedback does not match the selected policy.")
    return {
        "mode": "replay",
        "holdout_changes": paired_changes(report["holdout"]["cases"], include_ids=include_ids),
        "feedback": {
            name: check_feedback(
                json.loads(REPORT.with_name("feedback_" + name + ".json").read_text()), name
            )
            for name in ("mem0", "postgres")
        },
        "checked_queries": report["mem0_calls"],
        "stress_queries": report["stress"]["active"]["queries"],
        "holdout_stress_queries": report["holdout_stress"]["active"]["queries"],
        "dataset_sha256": report["dataset_sha256"],
        "holdout": {name: report["holdout"][name] for name in ("postgres", "active", "challenger")},
        "fresh_mem0_calls": 0,
        "checked_policy": report["challenger"],
        "recorded_blocks": report["promotion_blocks"],
    }


if __name__ == "__main__":
    print(json.dumps(replay()))
