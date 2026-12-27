"""PostgreSQL transactions, idempotency and spend at chat failure boundaries."""

import asyncio
from dataclasses import replace
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import text

from threadkeep_adapters import Database, ThreadkeepRepository, ThreadkeepSettings
from threadkeep_adapters.chat_model import chat_models
from threadkeep_adapters.conversations import ChatConflict, ConversationStore
from threadkeep_core.chat import ChatMessage, ChatReply, ChatResult
from threadkeep_core.models import Principal


@pytest.mark.integration
async def test_interrupted_turn_retains_reservation_and_does_not_reissue() -> None:
    cfg = replace(ThreadkeepSettings.from_env(), enable_live_chat=True, mistral_api_key="test")
    db = Database(cfg.database_url)
    repo, store = ThreadkeepRepository(db), ConversationStore(db)
    tid = f"chat-{uuid4().hex}"
    user = Principal(tenant_id=tid, principal_id="user")
    option = chat_models(cfg)["mistral-nano"]
    msg = ChatMessage(message="Review this draft", model_id=option.id)
    try:
        await repo.ensure_tenant(tid)
        accepted = await store.submit(user, msg, option, "new")
        thread, turn = accepted["thread_id"], accepted["turn_id"]
        with pytest.raises(ChatConflict):
            await store.submit(user, msg, option, "busy", thread_id=thread)
        assert await store.claim(tid, thread, turn)
        assert await store.claim(tid, thread, turn) is None
        assert (await store.read(user, thread))["turns"][0]["status"] == "failed"
        summary = await repo.get_budget_summary(tenant_id=tid)
        assert Decimal(summary["unknown_usd"]) == Decimal("0.1")
        assert Decimal(summary["reserved_usd"]) == 0
        queued = await store.submit(user, msg, option, "stop", thread_id=thread)
        await store.cancel(user, thread, queued["turn_id"])
        assert await store.claim(tid, thread, queued["turn_id"]) is None
        pending = await store.submit(user, msg, option, "stop-late", thread_id=thread)
        assert await store.claim(tid, thread, pending["turn_id"])
        await store.cancel(user, thread, pending["turn_id"])
        await store.finish(
            tid,
            thread,
            pending["turn_id"],
            result=ChatResult(
                reply=ChatReply(text="Too late"),
                input_tokens=100,
                output_tokens=10,
                estimated_cost_usd=Decimal("0.002"),
            ),
        )
        last = (await store.read(user, thread))["turns"][-1]
        assert last["status"] == "cancelled" and last["answer"] is None
        summary = await repo.get_budget_summary(tenant_id=tid)
        assert Decimal(summary["actual_usd"]) == Decimal("0.002")
        assert Decimal(summary["unknown_usd"]) == Decimal("0.1")
        assert summary["reservation_count"] == 2
    finally:
        await db.close()


@pytest.mark.integration
async def test_simultaneous_spend_and_ingress_are_serialized_per_tenant() -> None:
    db = Database(ThreadkeepSettings.from_env().database_url)
    repo = ThreadkeepRepository(db)
    tenant = f"atomic-{uuid4().hex}"
    try:
        await repo.ensure_tenant(tenant)
        async with db.tenant_tx(tenant) as conn:
            await conn.execute(
                text("UPDATE tenants SET daily_spend_limit_usd=0.15 WHERE tenant_id=:tid"),
                {"tid": tenant},
            )
        results = await asyncio.gather(
            *(
                repo.reserve_budget(
                    tenant_id=tenant,
                    job_id=f"job-{n}",
                    decision_id=str(n),
                    amount_usd=Decimal("0.10"),
                    daily_limit_usd=Decimal("10"),
                )
                for n in range(5)
            ),
            return_exceptions=True,
        )
        assert sum(isinstance(value, ValueError) for value in results) == 4
        summary = await repo.get_budget_summary(tenant_id=tenant)
        assert Decimal(summary["reserved_usd"]) == Decimal("0.10")
        a, b = await asyncio.gather(
            *(
                repo.submit_job_ingress(
                    tenant_id=tenant,
                    principal_id="test",
                    thread_id="atomic",
                    objective="test",
                    idempotency_key="same",
                    input_payload={},
                )
                for _ in range(2)
            )
        )
        assert a.job_id == b.job_id and a.replayed != b.replayed
        async with db.tenant_tx(tenant) as conn:
            assert (
                await conn.scalar(
                    text("SELECT COUNT(*) FROM outbox_events WHERE tenant_id=:tid"), {"tid": tenant}
                )
                == 1
            )
            # The integration test does not dispatch this synthetic job to shared workers.
            await conn.execute(
                text("DELETE FROM outbox_events WHERE tenant_id=:tid"), {"tid": tenant}
            )
    finally:
        await db.close()
