"""Clients can choose allowlisted targets, never arbitrary provider settings."""

from dataclasses import replace
from uuid import uuid4

import pytest
from asgi_lifespan import LifespanManager
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from threadkeep_adapters import Authenticator, Database, ThreadkeepSettings
from threadkeep_api.app import create_app
from threadkeep_core.models import Principal


@pytest.mark.integration
async def test_routes_authorization_replay_and_inheritance():
    cfg = replace(
        ThreadkeepSettings.from_env(),
        enable_live_decisions=True,
        enable_live_chat=False,
        gemini_api_key="test-only-google",
        mistral_api_key="test-only-mistral",
    )
    app = create_app(cfg)
    tenant = "api-route-" + uuid4().hex
    basic = Principal(tenant_id=tenant, principal_id="owner")
    allowed = basic.model_copy(update={"scopes": (*basic.scopes, "jobs:live")})

    def headers(user=allowed, key="one"):
        return {
            "Authorization": "Bearer " + Authenticator(cfg).mint_local_dev_token(user),
            "Idempotency-Key": key,
        }

    choice = {"primary": "gemini", "fallback": "mistral-nano"}
    body = {"thread_id": "one", "objective": "Inspect", "decision_route": choice}
    async with (
        LifespanManager(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        assert (await client.get("/v1/decision-models")).status_code == 401
        assert [
            m["id"]
            for m in (await client.get("/v1/decision-models", headers=headers(basic))).json()[
                "models"
            ]
        ] == ["fixture"]
        catalog = await client.get("/v1/decision-models", headers=headers())
        assert catalog.status_code == 200 and "test-only-" not in catalog.text
        assert {"gemini", "mistral-nano", "mistral-flash", "fixture"} <= {
            m["id"] for m in catalog.json()["models"]
        }
        assert (await client.post("/v1/jobs", headers=headers(basic), json=body)).status_code == 403
        for route in [
            {"primary": "unknown"},
            {"primary": "gemini", "base_url": "http://invalid.test"},
            {"primary": "gemini", "fallback": "openai-compatible"},
        ]:
            assert (
                await client.post(
                    "/v1/jobs", headers=headers(), json={**body, "decision_route": route}
                )
            ).status_code == 422
        res = await client.post("/v1/jobs", headers=headers(), json=body)
        assert res.status_code == 202
        path = "/v1/jobs/" + res.json()["job_id"]
        replay = await client.post("/v1/jobs", headers=headers(), json=body)
        assert replay.json()["replayed"]
        conflict = {**body, "decision_route": {"primary": "mistral-nano"}}
        assert (await client.post("/v1/jobs", headers=headers(), json=conflict)).status_code == 409
        detail = await client.get(path, headers=headers())
        assert "test-only-" not in detail.text
        route = detail.json()["job"]["decision_route"]
        assert (
            route["primary"]["name"] == cfg.gemini_model
            and route["fallback"]["name"] == cfg.mistral_nano_model
        )
        change = {
            "expected_revision": 0,
            "expected_route_revision": 0,
            "decision_route": {"primary": "mistral-nano", "fallback": "gemini"},
        }
        other = allowed.model_copy(update={"principal_id": "other"})
        assert (
            await client.put(path + "/decision-route", json=change, headers=headers(other))
        ).status_code == 409
        assert (
            await client.put(path + "/decision-route", json=change, headers=headers())
        ).status_code == 200
        assert (
            await client.put(path + "/decision-route", json=change, headers=headers())
        ).status_code == 409
        db = Database(cfg.database_url)
        try:
            async with db.tenant_tx(tenant) as conn:
                await conn.execute(
                    text("UPDATE jobs SET status='completed' WHERE tenant_id=:t"), {"t": tenant}
                )
        finally:
            await db.close()
        assert (
            await client.post(path + "/retry", headers=headers(basic, "two"), json={})
        ).status_code == 403
        for key, params, model in [
            ("two", {}, "mistral-nano"),
            ("three", {"decision_route": {"primary": "fixture"}}, "fixture"),
        ]:
            created = await client.post(path + "/retry", headers=headers(allowed, key), json=params)
            assert created.status_code == 202
            job = (
                await client.get("/v1/jobs/" + created.json()["job_id"], headers=headers())
            ).json()["job"]
            assert job["decision_route"]["primary"]["id"] == model
