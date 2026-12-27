"""Optional end-to-end checks for the selected filter with opaque IDs.

Run from the repository root with local Compose PostgreSQL and Mem0 installed.
The held-out repeat changes only tie breakers and does not enlarge the sample.
"""

import json
from collections import Counter
from dataclasses import replace
from pathlib import Path
from random import Random
from uuid import UUID

import pytest

from evals import memory_cases_v11 as v11
from evals import memory_cases_v12 as v12
from evals import memory_cases_v13 as v13
from evals import memory_cases_v14 as v14
from evals import memory_cases_v15 as v15
from evals import memory_cases_v16 as v16
from evals import memory_cases_v17 as v17
from evals import memory_cases_v18 as v18
from evals.memory_benchmark import _seed, sandbox
from evals.memory_cases import Workspace
from threadkeep_adapters import Database, ThreadkeepRepository
from threadkeep_adapters.recall import MemoryRecall
from threadkeep_runtime.memory import BASELINE, COMBINED


def _rekey(space: Workspace, rng: Random) -> tuple[Workspace, dict[str, str]]:
    """Change only tie breakers. Each database gets its own consistent label map."""
    ids = {
        label: str(UUID(int=rng.getrandbits(128), version=4))
        for label in space.shared | space.private
    }
    return (
        replace(
            space,
            shared={ids[key]: text for key, text in space.shared.items()},
            private={ids[key]: text for key, text in space.private.items()},
            queries=tuple(
                (role, q, tuple(ids[k] for k in gold)) for role, q, gold in space.queries
            ),
        ),
        {new: old for old, new in ids.items()},
    )


async def _prompt(engine: MemoryRecall, tenant: str, task: str, question: str) -> list[str]:
    result = await engine.prompt(
        tenant_id=tenant, principal_id="reader", query=question, shared_only=task == "job"
    )
    assert result.backend == "mem0" and result.policy == engine.policy.name
    assert all(
        n.tenant_id == tenant and (task == "chat" or n.scope == "tenant") for n in result.items
    )
    return [n.memory_id for n in result.items]


@pytest.mark.integration
@pytest.mark.parametrize(
    ("suites", "queries"),
    [
        pytest.param(
            (
                (11, v11.HOLDOUT),
                (12, v12.HOLDOUT),
                (13, v13.HOLDOUT),
                (14, v14.HOLDOUT),
                (15, v15.HOLDOUT),
                (16, v16.HOLDOUT),
                (17, v17.HOLDOUT),
            ),
            1040,
            id="development",
        ),
        pytest.param(((18, v18.HOLDOUT),), 160, id="held-out"),
    ],
)
async def test_rekeyed_prompt_lookups_preserve_individual_hits(
    suites: tuple[tuple[int, tuple[Workspace, ...]], ...], queries: int
) -> None:
    """Exercise two real prompt paths per query, including private visibility checks."""
    totals: Counter[str] = Counter()
    rng = Random(27)
    reports = Path(__file__).resolve().parents[2] / "evals" / "reports"
    with sandbox(semantic=True) as settings:
        db = Database(settings.database_url)
        repo = ThreadkeepRepository(db)
        engines = [
            MemoryRecall(repo, replace(settings, memory_policy=policy))
            for policy in (BASELINE, COMBINED)
        ]
        try:
            for version, group in suites:
                recorded = json.loads((reports / f"memory_alignment_v{version}.json").read_bytes())
                assert recorded["active"] == BASELINE.name
                prior = {r["case"]: r["active"] for r in recorded["holdout"]["cases"]}
                for space in group:
                    workspace, labels = _rekey(space, rng)
                    await _seed(repo, workspace)
                    for i, (task, question, relevant) in enumerate(workspace.queries, 1):
                        case = f"{space.name}-{i}"
                        before, after = [
                            await _prompt(engine, space.name, task, question) for engine in engines
                        ]
                        gold = set(relevant)
                        assert after == [key for key in before if key in after], case
                        assert gold.intersection(before) <= set(after), case
                        totals.update(
                            queries=1,
                            reordered=int([labels[k] for k in before] != prior[case]),
                            relevant=len(gold),
                            retained=len(gold.intersection(after)),
                            irrelevant_before=len(set(before) - gold),
                            irrelevant_after=len(set(after) - gold),
                        )
        finally:
            for engine in engines:
                await engine.close()
            await db.close()
    assert totals["queries"] == queries and totals["reordered"] > 0
    assert totals["retained"] > 0 and totals["irrelevant_after"] < totals["irrelevant_before"]
    print(json.dumps(totals, sort_keys=True))
