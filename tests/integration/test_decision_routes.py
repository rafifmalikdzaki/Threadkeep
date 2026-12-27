"""Durable routing must follow the job identity and the operator's authorization."""

import asyncio
from dataclasses import replace
from uuid import uuid4

import pytest
from sqlalchemy import text

from threadkeep_adapters import (
    Database,
    IdempotencyConflictError,
    OptimisticConcurrencyError,
    ThreadkeepRepository,
    ThreadkeepSettings,
)
from threadkeep_adapters.routing import resolve_route
from threadkeep_core.routing import DecisionChoice


@pytest.mark.integration
async def test_selection_replay_owner_compare_and_swap_and_retry() -> None:
    cfg = replace(
        ThreadkeepSettings.from_env(),
        enable_live_decisions=True,
        gemini_api_key="test",
        mistral_api_key="test",
    )
    db = Database(cfg.database_url)
    repo = ThreadkeepRepository(db)
    tid = "routes-" + uuid4().hex
    first = resolve_route(cfg, DecisionChoice(primary="gemini", fallback="mistral-nano"))
    new = resolve_route(cfg, DecisionChoice(primary="mistral-flash", fallback="gemini"))

    async def submit(route=first):
        return await repo.submit_job_ingress(
            tenant_id=tid,
            principal_id="owner",
            thread_id="compare",
            objective="Compare",
            input_payload={},
            idempotency_key="request",
            decision_route=route,
        )

    try:
        accepted = await submit()
        job_id = accepted.job_id
        assert (await submit()).replayed
        with pytest.raises(IdempotencyConflictError):
            await submit(new)
        assert (await repo.list_jobs(tenant_id=tid))[0].decision_route == first

        async def change(owner="owner", revision=0, version=0):
            return await repo.change_decision_route(
                tenant_id=tid,
                principal_id=owner,
                job_id=job_id,
                route=new,
                expected_revision=revision,
                expected_route_revision=version,
            )

        with pytest.raises(OptimisticConcurrencyError):
            await change("other")
        results = await asyncio.gather(change(), change(), return_exceptions=True)
        assert sum(isinstance(r, OptimisticConcurrencyError) for r in results) == 1
        detail = await repo.get_job_bundle(tenant_id=tid, job_id=job_id)
        assert detail and detail["job"]["decision_route"] == new.model_dump()
        assert detail["job"]["route_revision"] == 1 and detail["job"]["revision"] == 0
        assert len(detail["timeline"]) == 2
        assert detail["timeline"][0]["payload"]["decision_route"] == first.model_dump()
        assert detail["timeline"][1]["event_type"] == "decision_route_changed"
        async with db.tenant_tx(tid) as conn:
            await conn.execute(
                text("UPDATE jobs SET status='completed' WHERE tenant_id=:t"), {"t": tid}
            )
        with pytest.raises(OptimisticConcurrencyError):
            await change(version=1)
        for key, override in [("inherit", None), ("different", first)]:
            res = await repo.create_retry_job(
                tenant_id=tid,
                principal_id="owner",
                parent_job_id=job_id,
                idempotency_key=key,
                decision_route=override,
            )
            child = await repo.get_job(tenant_id=tid, job_id=res.job_id)
            assert child and child.decision_route == (override or new)
        assert (await repo.get_job(tenant_id=tid, job_id=job_id)).decision_route == new
    finally:
        await db.close()
