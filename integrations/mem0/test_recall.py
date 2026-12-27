"""Optional installation test. Run from the repository root after scripts/setup-mem0."""

from dataclasses import replace
from uuid import uuid4

import pytest
from asgi_lifespan import LifespanManager
from httpx import ASGITransport, AsyncClient

from threadkeep_adapters import Authenticator, ThreadkeepSettings
from threadkeep_api.app import create_app
from threadkeep_core.models import Principal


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
async def test_real_reader_is_independent_of_other_snippets_and_retains_a_weak_paraphrase():
    from datetime import UTC, datetime
    from decimal import Decimal

    from threadkeep_adapters import Database, ThreadkeepRepository
    from threadkeep_adapters.recall import LocalRanker, MemoryRecall
    from threadkeep_core.models import MemoryKind, MemoryRecord
    from threadkeep_runtime.memory import PRECISE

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

    settings = replace(ThreadkeepSettings.from_env(), enable_mem0=True, memory_policy=PRECISE)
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
        assert relevant.backend == "mem0" and relevant.policy == PRECISE.name
        assert [n.memory_id for n in relevant.items] == ["entry"]
        negative = await recall.prompt(**reader, query=question, shared_only=False)
        assert negative.backend == "mem0" and negative.policy == PRECISE.name
        assert not negative.items
        assert await repo.set_memory_preference(**reader, memory_id="location", preference="prefer")
        preferred = await recall.prompt(**reader, query=question, shared_only=False)
        assert [n.memory_id for n in preferred.items] == ["location"]
        assert not (await recall.prompt(**reader, query=question, shared_only=True)).items
    finally:
        await recall.close()
        await db.close()
