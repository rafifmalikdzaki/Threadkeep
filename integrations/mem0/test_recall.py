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
