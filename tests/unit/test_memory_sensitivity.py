"""Development sensitivity test. Synthetic score shifts are not fresh observations."""

import json
from dataclasses import replace

from evals import memory_cases_v17 as retired
from evals.memory_benchmark import _framed, _unmarked
from evals.memory_replay import REPORT, _examples
from threadkeep_runtime.memory import BASELINE, COMBINED, CONSERVATIVE, Support


def _disfavor(support: Support, target: str, span_shift: int, similarity_shift: int) -> Support:
    """Keep IDs, ranking order and eligibility fixed. Tilt the scores against one hit."""
    assert support.answers and target in support.answers
    return replace(
        support,
        views=tuple(
            {
                key: max(
                    570,
                    min(1000, score + (-similarity_shift if key == target else similarity_shift)),
                )
                for key, score in view.items()
            }
            for view in support.views
        ),
        answers={
            key: max(-100_000, min(100_000, score + (-span_shift if key == target else span_shift)))
            for key, score in support.answers.items()
        },
    )


def test_scored_hits_tolerate_small_adverse_shifts():
    """Compare filters on the same scored hits, including previously lost follow-ups."""
    # The source predates Combined. None of the current holdout's evidence is used.
    saved = json.loads(REPORT.with_name("memory_alignment_v17.json").read_bytes())
    assert (
        saved["dataset_sha256"]
        == "b02475a6a638864e8023c6f1f161afc1c21cd034523f84b872d0758e99ba2ed0"
    )
    levels = ((0, 0), (500, 5), (1000, 10), (2000, 20))
    policies = (CONSERVATIVE, COMBINED)
    lost = {policy.name: [0] * len(levels) for policy in policies}
    checked = 0
    for section, cases in (
        ("tuning", retired.TUNING),
        ("holdout", retired.HOLDOUT),
        ("stress", _framed(retired.TUNING) + _unmarked(retired.TUNING)),
        ("holdout_stress", _framed(retired.HOLDOUT) + _unmarked(retired.HOLDOUT)),
    ):
        for row in _examples(cases, saved[section]["cases"]):
            pool = row.ranks
            support = pool.support
            if not support or not support.answers:
                continue
            for note in pool.select(BASELINE):
                if note.memory_id not in row.relevant:
                    continue
                checked += 1
                for i, shifts in enumerate(levels):
                    altered = _disfavor(support, note.memory_id, *shifts)
                    for policy in policies:
                        if not altered.keeps(note, pool.lexical, policy):
                            lost[policy.name][i] += 1

    print(json.dumps({"scored_hits": checked, "shifts": levels, "lost": lost}))
    assert checked == 6463
    assert lost[CONSERVATIVE.name][0] == 9
    assert lost[COMBINED.name][:3] == [0, 0, 0]
    assert lost[COMBINED.name][-1] < lost[CONSERVATIVE.name][-1]
