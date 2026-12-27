"""Keep the public per-question comparison in sync with the verified report."""

import json

from evals.retrieval_review import TARGET, snapshot


def test_public_review_reproduces_the_paired_synthetic_questions():
    data = json.loads(TARGET.read_bytes())
    assert data == snapshot()
    rows = data["rows"]
    assert len(rows) == len({row["id"] for row in rows}) == 160
    assert sum(row["language"] == "Indonesian" for row in rows) == 40
    for method in ("old", "now"):
        totals = data[method]
        assert len(rows) == totals["queries"]
        assert sum(len(row["goal"]) for row in rows) == totals["relevant_notes"]
        assert (
            sum(len(set(row[method]) & set(row["goal"])) for row in rows)
            == totals["relevant_selected"]
        )
        assert (
            sum(len(set(row[method]) - set(row["goal"])) for row in rows)
            == totals["irrelevant_selected"]
        )
        assert sum(set(row[method]) == set(row["goal"]) for row in rows) == totals["correct_sets"]
        assert (
            sum(not row[method] and not row["goal"] for row in rows)
            == totals["correct_abstentions"]
        )
        assert (
            sum(len(row["text"][key].encode()) for row in rows for key in row[method])
            == totals["snippet_bytes"]
        )
