"""Export only labeled synthetic questions and visible excerpts for the public comparison."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path
from typing import Any

from evals.memory_cases_v18 import HOLDOUT

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "evals/reports/memory_alignment_v18.json"
TARGET = ROOT / "site/assets/retrieval-v18.json"
INDONESIAN = {"peminjaman_proyektor", "kursus_anyaman", "loket_kereta", "tim_penerjemah"}


def _metrics(held: dict[str, Any], method: str) -> dict[str, int | str]:
    sample = held[method]
    values = {
        key: int(sample[key])
        for key in (
            "queries",
            "relevant_notes",
            "relevant_selected",
            "irrelevant_selected",
            "correct_abstentions",
            "no_match_queries",
            "correct_sets",
            "snippet_bytes",
        )
    }
    percent = (Decimal(sample["precision_at_3"]) * 100).quantize(Decimal("0.01"))
    return {**values, "pct": f"{percent}%"}


def snapshot() -> dict[str, Any]:
    # Read only the versioned public report. Never read a live evaluation directory.
    report = json.loads(SOURCE.read_bytes())
    if (
        report["suite"] != SOURCE.stem
        or not report["eligible"]
        or not report["feedback"]["passed"]
        or report["active"] != "hybrid-3"
        or report["challenger"] != "combined-3"
    ):
        raise ValueError("The comparison needs a passing paired report.")
    held = report["holdout"]
    cases = (
        (space, index, task, question, gold)
        for space in HOLDOUT
        for index, (task, question, gold) in enumerate(space.queries, 1)
    )
    rows = []
    for (space, index, task, question, gold), observation in zip(cases, held["cases"], strict=True):
        name = f"{space.name}-{index}"
        notes = space.shared if task == "job" else space.shared | space.private
        before, after = observation["active"], observation["challenger"]
        if (
            observation["case"] != name
            or observation["task"] != task
            or observation["gold"] != list(gold)
            or not set(before).union(gold) <= notes.keys()
            or after != [key for key in before if key in after]
            or not set(gold).intersection(before) <= set(after)
        ):
            raise ValueError(f"Invalid paired result for {name}")
        rows.append(
            {
                "id": name,
                "task": task,
                "language": "Indonesian" if space.name in INDONESIAN else "English",
                "space": space.name.replace("_", " ").capitalize(),
                "q": question,
                "goal": list(gold),
                "old": before,
                "now": after,
                "text": {key: notes[key] for key in dict.fromkeys([*before, *gold])},
            }
        )

    return {
        "rows": rows,
        "old": _metrics(held, "active"),
        "now": _metrics(held, "challenger"),
        "suite": SOURCE.stem,
        "digest": report["dataset_sha256"],
        "variants": report["holdout_stress"]["active"]["queries"],
        "policy": "Combined",
    }


if __name__ == "__main__":
    TARGET.write_text(json.dumps(snapshot(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
