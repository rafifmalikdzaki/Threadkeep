"""Optional installation test. Run from the repository root after scripts/setup-mem0."""

from dataclasses import replace
from uuid import uuid4

import pytest
from asgi_lifespan import LifespanManager
from httpx import ASGITransport, AsyncClient

from threadkeep_adapters import Authenticator, ThreadkeepSettings
from threadkeep_api.app import create_app
from threadkeep_core.models import Principal
from threadkeep_runtime.memory import (
    BALANCED,
    CAREFUL,
    COMBINED,
    CONSERVATIVE,
    CONTEXTUAL,
    EVIDENCE,
    GROUNDED,
    INTENT,
    PAIRED,
    POSITIVE,
    PRECISE,
    SELECTIVE,
    SPECIFIC,
    STEADY,
)


@pytest.mark.integration
async def test_real_mem0_recovers_paraphrase_and_isolates_scopes():
    settings = replace(ThreadkeepSettings.from_env(), enable_mem0=True, enable_pgvector=False)
    app = create_app(settings)
    tenant = "semantic-" + uuid4().hex

    def auth(owner):
        token = Authenticator(settings).mint_local_dev_token(
            Principal(tenant_id=tenant, principal_id=owner)
        )
        return {"Authorization": "Bearer " + token}

    async with (
        LifespanManager(app),
        AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test", headers=auth("owner")
        ) as client,
    ):
        path = "/v1/memory"
        note = (await client.post(path, json={"content": "My favourite colour is blue."})).json()
        await client.post(
            path, json={"content": "I like climbing mountains after work.", "scope": "tenant"}
        )
        query = {"q": "Which shade do I prefer?"}
        hits = (await client.get(path, params=query)).json()
        assert hits["backend"] == "mem0"
        assert [hit["memory_id"] for hit in hits["items"]] == [note["memory_id"]]
        other = (await client.get(path, params=query, headers=auth("colleague"))).json()
        assert other["backend"] == "mem0" and not other["items"]
        assert (await client.delete(path + "/" + note["memory_id"])).is_success
        assert not (await client.get(path, params=query)).json()["items"]


@pytest.mark.integration
@pytest.mark.parametrize(
    "policy",
    [
        PRECISE,
        GROUNDED,
        SELECTIVE,
        CAREFUL,
        BALANCED,
        STEADY,
        SPECIFIC,
        EVIDENCE,
        CONTEXTUAL,
        PAIRED,
        INTENT,
        POSITIVE,
        CONSERVATIVE,
        COMBINED,
    ],
    ids=lambda p: p.name,
)
async def test_real_reader_is_independent_of_other_snippets_and_retains_a_weak_paraphrase(policy):
    from datetime import UTC, datetime
    from decimal import Decimal

    from threadkeep_adapters import Database, ThreadkeepRepository
    from threadkeep_adapters.recall import LocalRanker, MemoryRecall
    from threadkeep_core.models import MemoryKind, MemoryRecord

    ranker = LocalRanker(answers=True)
    try:
        question = "How many seats are on the return shuttle?"
        location = "The return shuttle leaves from the stone bridge."
        capacity = "The return shuttle seats 18 passengers."
        scores = await ranker.assess(question, [location, capacity])
        assert scores and scores[0] < -10_000 and scores[1] > scores[0]
        assert await ranker.assess(question, [capacity]) == [scores[1]]
        assert await ranker.assess(question, [capacity, location]) == scores[::-1]
    finally:
        await ranker.close()

    settings = replace(ThreadkeepSettings.from_env(), enable_mem0=True, memory_policy=policy)
    db = Database(settings.database_url)
    repo = ThreadkeepRepository(db)
    recall = MemoryRecall(repo, settings)
    tenant = "answer-" + uuid4().hex
    reader = {"tenant_id": tenant, "principal_id": "reader"}
    now = datetime.now(UTC)
    try:
        await repo.ensure_tenant(tenant)
        for key, text in {
            "entry": "Late entry is allowed only during the trailers.",
            "stubs": "Keep ticket stubs until the end of the festival.",
            "location": location,
        }.items():
            await repo.add_memory(
                MemoryRecord(
                    memory_id=key,
                    tenant_id=tenant,
                    owner_principal_id="reader",
                    kind=MemoryKind.SEMANTIC,
                    scope="tenant",
                    content=text,
                    source_event_id="test",
                    confidence=Decimal(1),
                    corroborated=True,
                    valid_from=now,
                    created_at=now,
                )
            )
        relevant = await recall.prompt(
            **reader, query="I missed the start. Can I still get in?", shared_only=True
        )
        assert relevant.backend == "mem0" and relevant.policy == policy.name
        assert [n.memory_id for n in relevant.items] == ["entry"]
        negative = await recall.prompt(**reader, query=question, shared_only=False)
        assert negative.backend == "mem0" and negative.policy == policy.name
        assert not negative.items
        if policy.recognizes_unmarked:
            # Both gates must hold when a question is typed informally.
            for prompt in (question[:-1], question[:-1].lower()):
                no_answer = await recall.prompt(**reader, query=prompt, shared_only=False)
                assert no_answer.policy == policy.name and not no_answer.items
            pickup = await recall.prompt(
                **reader, query="where does the return shuttle leave from", shared_only=False
            )
            assert [n.memory_id for n in pickup.items] == ["location"]
            informal = await recall.prompt(
                **reader, query="I missed the start. Can I still get in", shared_only=True
            )
            assert any(n.memory_id == "entry" for n in informal.items)
        assert await repo.set_memory_preference(**reader, memory_id="location", preference="prefer")
        preferred = await recall.prompt(**reader, query=question, shared_only=False)
        assert [n.memory_id for n in preferred.items] == ["location"]
        assert not (await recall.prompt(**reader, query=question, shared_only=True)).items
    finally:
        await recall.close()
        await db.close()


@pytest.mark.parametrize(
    ("logit", "expected"),
    [(-128.884, -100_000), (102.5, 100_000), (2.75, 2750), (-9.999, -9999)],
)
def test_extreme_reader_margins_remain_in_the_wire_range(logit, expected):
    from types import SimpleNamespace

    import numpy as np
    from integrations.mem0.rank import answer_margin

    from threadkeep_adapters.recall import _parse_answers

    # Large question-token scores must never be treated as answer spans.
    pair = SimpleNamespace(
        ids=[101, 22, 102, 53, 102],
        type_ids=[0, 0, 0, 1, 1],
        attention_mask=[1] * 5,
        sequence_ids=[None, 0, None, 1, None],
    )
    tokenizer = SimpleNamespace(encode=lambda *_: pair)
    start = np.array([[0, 500, 0, logit, 0]], dtype=np.float32)
    model = SimpleNamespace(run=lambda *_: (start, np.zeros_like(start)))
    value = answer_margin((model, tokenizer), "question", "answer")
    assert value == expected
    assert _parse_answers([value], 1) == [expected]


@pytest.mark.integration
async def test_older_installation_keeps_semantic_search_when_reader_is_missing(
    tmp_path, monkeypatch
):
    from pathlib import Path

    from threadkeep_adapters.recall import LocalRanker

    # Reuse the installed embeddings in an otherwise empty legacy state
    # directory. Never move, overwrite or uninstall the operator's models.
    previous = Path(".threadkeep-data/mem0").resolve()
    state = tmp_path / ".threadkeep-data" / "mem0"
    state.mkdir(parents=True)
    (state / "models").symlink_to(previous / "models", target_is_directory=True)
    (state / "ready").touch()
    monkeypatch.chdir(tmp_path)
    ranker = LocalRanker(sentences=True, answers=True)
    question = "Which shade do I prefer?"
    notes = ["My favourite colour is blue."]
    try:
        first = await ranker.rank(question, notes)
        assert first and first[0] and first[0][0][0] == 0
        assert await ranker.assess(question, notes) is None
        assert await ranker.rank(question, notes) == first
        assert not (state / "answerability").exists()
    finally:
        await ranker.close()


@pytest.mark.integration
async def test_full_pool_and_long_excerpts_keep_the_independent_answer():
    from threadkeep_adapters.recall import LocalRanker

    ranker = LocalRanker(sentences=True, answers=True)
    question = "My group plans to visit the old town. How many seats are on the return shuttle?"
    notes = [
        (
            f"The visitor guide for wing {index} is available near the library. "
            + "Ask the information desk for a paper copy of the project directory. " * 9
        )[:512]
        for index in range(23)
    ]
    notes.insert(
        17,
        (
            "The return shuttle seats 18 passengers. "
            + "The route follows the old town road along the river past the public square. " * 10
        )[:512],
    )
    assert len(notes) == 24 and all(len(text) == 512 for text in notes)
    try:
        views = await ranker.rank(question, notes)
        assert views and len(views) == 3 and views[0][0][0] == 17
        # One input exceeding the reader's token window invalidates the
        # comparison. An invented zero margin could filter its answer.
        assert await ranker.assess("?" * 300, ["short", "!" * 320]) is None
        answers = await ranker.assess(question, [notes[i][:320] for i in (0, 17, 1)])
        assert answers and answers[1] > 0 > max(answers[0], answers[2])
    finally:
        await ranker.close()
