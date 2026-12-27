"""Reader overrides are durable but never alter a shared job or another user's ranking."""

from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import text

from threadkeep_adapters import Database, ThreadkeepRepository, ThreadkeepSettings
from threadkeep_adapters.recall import MemoryRecall
from threadkeep_core.models import MemoryKind, MemoryRecord

pytestmark = pytest.mark.integration


async def test_hide_before_ranking_and_recheck_after_concurrent_feedback(monkeypatch):
    cfg = replace(ThreadkeepSettings.from_env(), enable_mem0=True)
    tenant = uuid4().hex
    db = Database(cfg.database_url)
    repo = ThreadkeepRepository(db)
    await repo.ensure_tenant(tenant)
    recall = MemoryRecall(repo, cfg)
    alice = {"tenant_id": tenant, "principal_id": "alice"}
    bob = {**alice, "principal_id": "bob"}
    now = datetime.now(UTC)
    try:
        for key in ("one", "two", "three", "private", "unverified"):
            await repo.add_memory(
                MemoryRecord(
                    memory_id=key,
                    tenant_id=tenant,
                    owner_principal_id="alice",
                    kind=MemoryKind.SEMANTIC,
                    scope="private" if key == "private" else "tenant",
                    content="project " + key,
                    source_event_id="manual",
                    confidence=Decimal(1),
                    corroborated=key != "unverified",
                    valid_from=now,
                    created_at=now,
                )
            )
        for reader, key in [(bob, "private"), (alice, "unverified"), (alice, "missing")]:
            assert not await repo.set_memory_preference(**reader, memory_id=key, preference="hide")
        for _ in range(2):
            assert await repo.set_memory_preference(**alice, memory_id="one", preference="hide")
        assert await repo.set_memory_preference(**alice, memory_id="two", preference="prefer")

        async def rank(query, notes):
            assert set(notes) == {"project two", "project three", "project private"}
            assert await repo.set_memory_preference(**alice, memory_id="private", preference="hide")
            return [[(i, 760) for i in range(len(notes))]]

        monkeypatch.setattr(recall.ranker, "rank", rank)
        selected = await recall.prompt(**alice, query="project", shared_only=False)
        assert [n.memory_id for n in selected.items] == ["two", "three"]
        # Repeat the same lookup on an independent instance without the optional encoder.
        reopened = MemoryRecall(ThreadkeepRepository(db), replace(cfg, enable_mem0=False))
        query = {"query": "project", "shared_only": False}
        assert [n.memory_id for n in await reopened.for_prompt(**alice, **query)] == [
            "two",
            "three",
        ]
        assert {n.memory_id for n in (await reopened.search(**alice, **query)).items} == {
            "one",
            "two",
            "three",
            "private",
        }
        theirs = await reopened.for_prompt(**bob, **query)
        shared = await reopened.for_prompt(**alice, query="project", shared_only=True)
        assert (
            [n.memory_id for n in theirs]
            == [n.memory_id for n in shared]
            == ["three", "two", "one"]
        )
        assert await repo.memory_preferences(**bob, memory_ids=["private", "two"]) == {
            "two": "normal"
        }
        async with db.tenant_tx(uuid4().hex) as conn:
            assert await conn.scalar(text("SELECT row_security_active('memory_preferences')"))
            assert not await conn.scalar(
                text("SELECT count(*) FROM memory_preferences WHERE tenant_id=:tid"),
                {"tid": tenant},
            )
        assert await repo.set_memory_preference(**alice, memory_id="one", preference="normal")
        assert await repo.set_memory_preference(**bob, memory_id="two", preference="hide")
        assert await repo.delete_memory(**alice, memory_id="two")
        assert not await repo.set_memory_preference(**bob, memory_id="two", preference="prefer")
        async with db.tenant_tx(tenant) as conn:
            assert (
                await conn.scalars(
                    text("SELECT memory_id FROM memory_preferences WHERE tenant_id=:tid"),
                    {"tid": tenant},
                )
            ).all() == ["private"]
    finally:
        await recall.close()
        await db.close()


@pytest.mark.parametrize("change", ["hide", "delete"])
async def test_late_removal_cannot_suppress_the_remaining_answer(monkeypatch, change):
    from threadkeep_runtime.memory import STEADY

    cfg = replace(ThreadkeepSettings.from_env(), enable_mem0=True, memory_policy=STEADY)
    db = Database(cfg.database_url)
    repo = ThreadkeepRepository(db)
    reader = {"tenant_id": uuid4().hex, "principal_id": "alice"}
    recall = MemoryRecall(repo, cfg)
    now = datetime.now(UTC)
    question = "Where shall I assemble?"
    notes = {"first": "Go to the main arch.", "second": "Meet beside the east gate."}
    try:
        await repo.ensure_tenant(reader["tenant_id"])
        for key, content in notes.items():
            await repo.add_memory(
                MemoryRecord(
                    memory_id=key,
                    tenant_id=reader["tenant_id"],
                    owner_principal_id="alice",
                    kind=MemoryKind.SEMANTIC,
                    scope="private",
                    content=content,
                    source_event_id="manual",
                    confidence=Decimal(1),
                    corroborated=True,
                    valid_from=now,
                    created_at=now,
                )
            )

        async def rank(query, texts):
            return [[(texts.index(notes["first"]), 770), (texts.index(notes["second"]), 590)]]

        async def assess(query, texts):
            assert texts == list(notes.values())
            return [11000, -3100]

        fetch = repo.memory_preferences

        async def update_then_read(**kwargs):
            if change == "hide":
                assert await repo.set_memory_preference(
                    **reader, memory_id="first", preference="hide"
                )
            else:
                assert await repo.delete_memory(**reader, memory_id="first")
            return await fetch(**kwargs)

        monkeypatch.setattr(recall.ranker, "rank", rank)
        monkeypatch.setattr(recall.ranker, "assess", assess)
        monkeypatch.setattr(repo, "memory_preferences", update_then_read)
        matches = await recall.prompt(**reader, query=question, shared_only=False)
        assert matches.policy == STEADY.name
        assert [item.memory_id for item in matches.items] == ["second"]
    finally:
        await recall.close()
        await db.close()
