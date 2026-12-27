"""Keep each archived cost comparison tied to the input and the recorded runs."""

import json
from decimal import Decimal
from pathlib import Path
from statistics import median

import pytest

REPORTS = Path(__file__).resolve().parents[2] / "evals" / "reports"


@pytest.mark.parametrize(
    "path", sorted(REPORTS.glob("ranker_cost_v*.json")), ids=lambda path: path.stem
)
def test_offline_cost_report_uses_the_same_workload_and_reproducible_medians(path):
    cost = json.loads(path.read_bytes())
    suite = path.stem.replace("ranker_cost_", "memory_alignment_")
    alignment = json.loads((REPORTS / f"{suite}.json").read_bytes())
    assert cost["suite"] == alignment["suite"] == suite
    assert cost["dataset_sha256"] == alignment["dataset_sha256"]
    assert cost["ranker_and_lock_sha256"] == alignment["ranker_and_lock_sha256"]
    assert alignment["eligible"] and alignment["feedback"]["passed"]
    assert cost["policies"] == {
        "original": alignment["active"],
        "current": alignment["challenger"],
    }
    rows = alignment["holdout"]["cases"]
    searches = sum(len(row["views"]) for row in rows)
    scored = sum(len(row["answers"]) for row in rows)
    runs = cost["runs"]
    assert len(runs) == 6
    for index in range(0, len(runs), 2):
        assert {r["version"] for r in runs[index : index + 2]} == {"original", "current"}
    for version in ("original", "current"):
        batch = [r for r in runs if r["version"] == version]
        for run in batch:
            assert run["requests"] == run["verified_responses"] == len(rows)
            assert run["searches"] == (searches if version == "current" else len(rows))
            assert run["snippets_scored"] == (scored if version == "current" else 0)
            assert Decimal(run["warm_p50_ms"]) <= Decimal(run["warm_p95_ms"])
        for metric in (
            "cpu_seconds",
            "wall_seconds",
            "startup_and_first_ms",
            "warm_p50_ms",
            "warm_p95_ms",
        ):
            values = [Decimal(r[metric]) for r in batch]
            assert all(v.is_finite() and v > 0 for v in values)
            assert median(values) == Decimal(cost["medians"][version][metric])
