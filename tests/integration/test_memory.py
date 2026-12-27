"""Persistent, opt-in recall is scoped to the reader, even with optional ranking."""

from dataclasses import replace
from types import SimpleNamespace
from uuid import uuid4

import pytest
from asgi_lifespan import LifespanManager
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from threadkeep_adapters import Authenticator, ThreadkeepSettings
from threadkeep_adapters.conversations import ConversationStore
from threadkeep_adapters.recall import LocalRanker
from threadkeep_api.app import create_app
from threadkeep_core.models import Principal
from threadkeep_runtime.memory import (
    BALANCED,
    CAREFUL,
    COMBINED,
    CONSERVATIVE,
    CONTEXTUAL,
    EVIDENCE,
    FOCUSED,
    GROUNDED,
    INTENT,
    PAIRED,
    POSITIVE,
    PRECISE,
    SELECTIVE,
    SPECIFIC,
    STEADY,
)
from threadkeep_worker.activities import ThreadkeepActivities
from threadkeep_worker.chat import ChatActivities

pytestmark = pytest.mark.integration


async def test_memory_scope_survives_reopening_and_is_checked_on_delete():
    cfg = ThreadkeepSettings.from_env()
    tenant = "mem-" + uuid4().hex

    def headers(user="alice", space=tenant, read_only=False):
        who = Principal(tenant_id=space, principal_id=user)
        if read_only:
            who = who.model_copy(update={"scopes": ("memory:read",)})
        return {"Authorization": "Bearer " + Authenticator(cfg).mint_local_dev_token(who)}

    app = create_app(cfg)
    async with (
        LifespanManager(app),
        AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test", headers=headers()
        ) as client,
    ):
        url = "/v1/memory"
        note = {"content": "My favorite palette is ink blue."}
        assert (
            await client.post(url, json=note, headers=headers(read_only=True))
        ).status_code == 403
        for invalid in ({**note, "scope": "other"}, {"content": "   "}, {"content": "\x00"}):
            assert (await client.post(url, json=invalid)).status_code == 422
        private = (await client.post(url, json=note)).json()
        assert private["scope"] == "private"
        shared = (
            await client.post(
                url, json={"scope": "tenant", "content": "Weekly reports include a histogram."}
            )
        ).json()
        await client.post(
            url, json={"content": "A rumor", "corroborated": False, "scope": "tenant"}
        )
    reopened = create_app(cfg)
    async with (
        LifespanManager(reopened),
        AsyncClient(
            transport=ASGITransport(app=reopened), base_url="http://test", headers=headers()
        ) as client,
    ):
        mine = (await client.get(url)).json()
        assert mine["can_write"]
        assert [m["memory_id"] for m in mine["items"]] == [
            shared["memory_id"],
            private["memory_id"],
        ]
        assert all(m["can_delete"] for m in mine["items"])
        found = await client.get(url, params={"q": "Which palette should I use?"})
        assert [m["memory_id"] for m in found.json()["items"]] == [private["memory_id"]]
        others = (await client.get(url, headers=headers("bob", read_only=True))).json()
        assert not others["can_write"] and len(others["items"]) == 1
        assert others["items"][0]["memory_id"] == shared["memory_id"]
        assert not others["items"][0]["can_delete"]
        assert not (await client.get(url, headers=headers(space=tenant + "-other"))).json()["items"]
        # A shared job cannot use even its submitter's private notes.
        repo = reopened.state.container.repo
        for vectors in (False, True):
            records = await repo.search_memories(
                tenant_id=tenant,
                principal_id="alice",
                query="palette histogram",
                shared_only=True,
                use_vector_rrf=vectors,
            )
            assert [r.memory_id for r in records] == [shared["memory_id"]]
        path = url + "/" + shared["memory_id"] + "/preference"
        choice = {"preference": "hide"}
        for denied, code in [
            (headers(read_only=True), 403),
            (headers(space=tenant + "-other"), 404),
        ]:
            assert (await client.put(path, headers=denied, json=choice)).status_code == code
        assert (
            await client.put(
                url + "/" + private["memory_id"] + "/preference",
                headers=headers("bob"),
                json=choice,
            )
        ).status_code == 404
        for invalid_pref in [{"preference": "delete"}, {**choice, "principal_id": "bob"}]:
            assert (await client.put(path, json=invalid_pref)).status_code == 422
        for preference in ("hide", "prefer", "normal"):
            assert (await client.put(path, json={"preference": preference})).json() == {
                "preference": preference
            }
            assert (await client.get(url)).json()["items"][0]["preference"] == preference
            assert (await client.get(url, headers=headers("bob"))).json()["items"][0][
                "preference"
            ] == "normal"
        for memory in (private, shared):
            path = url + "/" + memory["memory_id"]
            for denied in [headers("bob"), headers(space=tenant + "-other")]:
                assert (await client.delete(path, headers=denied)).status_code == 404
            assert (await client.delete(path)).status_code == 200
        assert not (await client.get(url)).json()["items"]


async def test_replayed_consolidation_neither_duplicates_nor_restores_forgotten_memories():
    cfg = ThreadkeepSettings.from_env()
    app = create_app(cfg)
    tenant = "episode-" + uuid4().hex
    async with LifespanManager(app):
        repo = app.state.container.repo
        await repo.ensure_tenant(tenant)
        activities = ThreadkeepActivities(
            SimpleNamespace(settings=cfg, repo=repo, recall=app.state.container.recall)
        )
        args = {
            "tenant_id": tenant,
            "thread_id": "trial",
            "source_event_id": "event-1",
            "principal_id": "owner",
            "summary": "Completed the weekly trial.",
        }
        first = await activities.consolidate_memory(args)
        assert first == await activities.consolidate_memory(args)
        params = {"tenant_id": tenant, "principal_id": "owner"}
        assert len(await repo.search_memories(**params, query="")) == 1
        assert await repo.delete_memory(**params, memory_id=first["memory_id"])
        assert first == await activities.consolidate_memory(args)
        assert not await repo.search_memories(**params, query="weekly", use_vector_rrf=True)


async def test_semantic_search_prechecks_access_and_rechecks_erasure(monkeypatch):
    cfg = replace(ThreadkeepSettings.from_env(), enable_mem0=True)
    app = create_app(cfg)
    tenant = "local-rank-" + uuid4().hex
    user = Principal(tenant_id=tenant, principal_id="reader")
    headers = {"Authorization": "Bearer " + Authenticator(cfg).mint_local_dev_token(user)}
    async with (
        LifespanManager(app),
        AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test", headers=headers
        ) as client,
    ):
        recaller = app.state.container.recall
        url = "/v1/memory"
        await client.post(url, json={"content": "Private reference to a lake."})
        shared = (
            await client.post(
                url, json={"content": "Public colour recommendation.", "scope": "tenant"}
            )
        ).json()

        async def forget(query, notes):
            assert notes == ["Public colour recommendation."]
            assert (await client.delete(url + "/" + shared["memory_id"])).status_code == 200
            return [[(0, 734)]]

        monkeypatch.setattr(recaller.ranker, "rank", forget)
        res = await recaller.search(
            tenant_id=tenant, principal_id="reader", query="Shade?", shared_only=True
        )
        assert not res.items and res.backend == "mem0"

        # When a child is missing, preserve access to safe lexical results.
        async def unavailable():
            raise FileNotFoundError

        monkeypatch.undo()
        monkeypatch.setattr(recaller.ranker, "_start", unavailable)
        res = await client.get(url, params={"q": "the lake"})
        assert res.json()["backend"] == "postgres-fallback"
        assert len(res.json()["items"]) == 1
        await client.post(url, json={"content": "Private reference to a lake."})
        for index in range(4):
            await client.post(
                url,
                json={
                    "content": f"Private lake {index} Authorization: Bearer discard-value123 "
                    + ("frost " * 90)
                },
            )
        prompt = await recaller.for_prompt(
            tenant_id=tenant, principal_id="reader", query="lake", shared_only=False
        )
        assert len(prompt) == 3 and len({m.content for m in prompt}) == 3
        assert all(len(m.content) <= 320 and "discard" not in m.content for m in prompt)


@pytest.mark.parametrize(
    "response",
    [
        b"[[[3,700]]]",
        b"[[[-1,700]]]",
        b"[[[true,700]]]",
        b"[[[0,700],[0,700]]]",
        b"[[[0,569]]]",
        b"[[[0,1001]]]",
        b"[[[0,true]]]",
        b"[[[0,700.0]]]",
        b'[[[0,700,"text"]]]',
        b"[[] , []]",
        b"[]",
        b"[0]",
        b'{"data":[]}',
        b"bad",
    ],
)
async def test_semantic_ranker_rejects_untrusted_indices(response):
    async def drain():
        pass

    async def read():
        return response

    child = SimpleNamespace(
        returncode=None,
        stdin=SimpleNamespace(write=lambda _: None, drain=drain),
        stdout=SimpleNamespace(readline=read),
        kill=lambda: None,
        wait=drain,
    )
    ranker = LocalRanker()
    ranker._process = child
    assert await ranker.rank("query", ["note"]) is None
    assert ranker._process is None


async def test_chat_recall_is_explicit_private_and_excluded_from_later_history():
    cfg = replace(ThreadkeepSettings.from_env(), enable_mem0=False)
    app = create_app(cfg)
    tenant = "chat-recall-" + uuid4().hex
    user = Principal(tenant_id=tenant, principal_id="reader")

    def headers(who=user):
        return {
            "Authorization": "Bearer " + Authenticator(cfg).mint_local_dev_token(who),
            "Idempotency-Key": "new",
        }

    async with (
        LifespanManager(app),
        AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test", headers=headers()
        ) as client,
    ):
        container = app.state.container
        store = ConversationStore(container.db)
        acts = ChatActivities(
            cfg, container.repo, store, container.artifacts, recall=container.recall
        )
        private = await client.post("/v1/memory", json={"content": "My palette is marine blue."})
        assert private.status_code == 201
        other = user.model_copy(update={"principal_id": "other"})
        await client.post(
            "/v1/memory", headers=headers(other), json={"content": "My palette is bright red."}
        )
        start = "/v1/conversations"
        request = {"message": "Which palette do I use?", "use_memory": True}
        for invalid in [{**request, "intent": "draft"}, {**request, "use_memory": "true"}]:
            assert (await client.post(start, json=invalid)).status_code == 422
        limited = user.model_copy(update={"scopes": ("jobs:read", "jobs:write")})
        assert (await client.post(start, json=request, headers=headers(limited))).status_code == 403
        accepted = (await client.post(start, json=request)).json()
        assert (await client.post(start, json=request)).json()["replayed"]
        assert (await client.post(start, json={**request, "use_memory": False})).status_code == 409
        thread = accepted["thread_id"]
        args = {"tenant_id": tenant, "thread_id": thread, "turn_id": accepted["turn_id"]}
        async with container.db.tenant_tx(tenant) as conn:
            events = await conn.scalars(
                text("SELECT payload FROM outbox_events WHERE tenant_id=:tid"), {"tid": tenant}
            )
            assert all(
                "palette" not in str(event) and "marine" not in str(event) for event in events
            )
        await acts.reply_to_chat(args)
        saved = (await client.get(start + "/" + thread)).json()["turns"][-1]
        assert saved["use_memory"] and saved["memory_count"] == 1
        assert "marine blue" in saved["answer"] and "bright red" not in saved["answer"]
        assert saved["input_tokens"] == 0 and saved["output_tokens"] == 0
        assert (await client.get(start + "/" + thread, headers=headers(other))).status_code == 404
        sources = f"{start}/{thread}/turns/{accepted['turn_id']}/memory"
        response = await client.get(sources)
        assert "no-store" in response.headers["cache-control"]
        key = private.json()["memory_id"]
        assert response.json() == {
            "backend": "postgres",
            "policy": "hybrid-3",
            "count": 1,
            "can_write": True,
            "items": [
                {
                    "memory_id": key,
                    "scope": "private",
                    "content": "My palette is marine blue.",
                    "preference": "normal",
                }
            ],
        }
        assert (await client.get(sources, headers=headers(other))).status_code == 404
        assert (await client.get(sources, headers=headers(limited))).status_code == 403
        readonly = user.model_copy(update={"scopes": ("jobs:read", "memory:read")})
        assert not (await client.get(sources, headers=headers(readonly))).json()["can_write"]
        assert (await client.get(sources.replace(thread, "other"))).status_code == 404
        assert (
            await client.put(f"/v1/memory/{key}/preference", json={"preference": "hide"})
        ).is_success
        assert (await client.get(sources)).json()["items"][0]["preference"] == "hide"
        assert (await client.delete(f"/v1/memory/{key}")).is_success
        after = (await client.get(sources)).json()
        assert after["count"] == 1 and not after["items"] and key not in str(after)
        next_turn = (
            await client.post(
                start + "/" + thread + "/turns",
                json={"message": "Continue"},
                headers={"Idempotency-Key": "two"},
            )
        ).json()
        pending = await store.claim(tenant, thread, next_turn["turn_id"])
        assert not pending["use_memory"] and not pending["history"]
        await store.cancel(user, thread, next_turn["turn_id"])
        async with container.db.tenant_tx(tenant) as conn:
            await conn.execute(
                text("DELETE FROM outbox_events WHERE tenant_id=:tid"), {"tid": tenant}
            )


async def test_focused_search_and_prompt_use_only_the_current_authorized_ranking(monkeypatch):
    cfg = replace(ThreadkeepSettings.from_env(), enable_mem0=True, memory_policy=FOCUSED)
    user = Principal(tenant_id="focused-" + uuid4().hex, principal_id="reader")
    headers = {"Authorization": "Bearer " + Authenticator(cfg).mint_local_dev_token(user)}
    app = create_app(cfg)
    async with (
        LifespanManager(app),
        AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test", headers=headers
        ) as client,
    ):
        path = "/v1/memory"
        texts = [
            "The team lead signs off on expenses.",
            "The old receipt book is blue.",
            "Send invoices to the supplier.",
        ]
        ids = [
            (await client.post(path, json={"content": t, "scope": "tenant"})).json()["memory_id"]
            for t in texts
        ]
        recall = app.state.container.recall
        assert recall.ranker.sentences

        async def rank(query, notes):
            assert set(notes) == set(texts)
            a, b, c = (notes.index(t) for t in texts)
            if query == "Any idea? Who approves purchases?":
                return [[(a, 615), (b, 580)], [], [(a, 811), (c, 900)]]
            return [[(a, 603), (c, 591)]]

        monkeypatch.setattr(recall.ranker, "rank", rank)
        args = {"tenant_id": user.tenant_id, "principal_id": user.principal_id}
        q = "Any idea? Who approves purchases?"
        for shared in (False, True):
            selected = await recall.prompt(**args, query=q, shared_only=shared)
            assert selected.policy == FOCUSED.name
            assert [n.memory_id for n in selected.items] == [ids[0]]
        found = (await client.post(path + "/search", json={"q": q})).json()
        assert [item["memory_id"] for item in found["items"]] == [ids[0]]
        # A direct keyword lookup and unfiltered browsing remain available to the owner.
        result = await recall.search(**args, query="Where should a receipt be mailed?")
        assert [n.memory_id for n in result.items] == [ids[1]]
        empty = await recall.prompt(**args, query="Which region gets snow?", shared_only=True)
        assert empty.backend == "mem0" and not empty.items
        assert {n.memory_id for n in (await recall.search(**args, query="")).items} == set(ids)


@pytest.mark.parametrize("response", [b"[]", b"[0,1]", b"[true]", b"[100001]", b"[1.2]", b"{}"])
async def test_malformed_answer_scores_are_never_used(response):
    async def drain():
        pass

    async def read():
        return response

    ranker = LocalRanker(answers=True)
    ranker._process = SimpleNamespace(
        returncode=None,
        stdin=SimpleNamespace(write=lambda _: None, drain=drain),
        stdout=SimpleNamespace(readline=read),
        kill=lambda: None,
        wait=drain,
    )
    assert await ranker.assess("Which station is open?", ["The station is closed."]) is None
    assert ranker._process is None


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
async def test_reader_only_sees_short_redacted_candidates_and_deletion_wins(monkeypatch, policy):
    cfg = replace(ThreadkeepSettings.from_env(), enable_mem0=True, memory_policy=policy)
    user = Principal(tenant_id="scored-" + uuid4().hex, principal_id="reader")
    headers = {"Authorization": "Bearer " + Authenticator(cfg).mint_local_dev_token(user)}
    app = create_app(cfg)
    async with (
        LifespanManager(app),
        AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test", headers=headers
        ) as client,
    ):
        path = "/v1/memory"
        ids = {}
        for i in range(6):
            label = f"File {i}"
            body = label + " Authorization: Bearer dont-copy-this " + ("content " * 120)
            ids[label] = (await client.post(path, json={"content": body})).json()["memory_id"]
        recall = app.state.container.recall
        assert recall.ranker.answers
        args = {
            "tenant_id": user.tenant_id,
            "principal_id": user.principal_id,
            "query": "Which document did I save?",
            "shared_only": False,
        }

        async def rank(query, notes):
            assert len(notes) == 6
            return [[(i, 780) for i in range(6)]]

        async def missing(query, snippets):
            return None

        monkeypatch.setattr(recall.ranker, "rank", rank)
        monkeypatch.setattr(recall.ranker, "assess", missing)
        old = await recall.prompt(**args)
        assert old.policy == "hybrid-3" and len(old.items) == 3
        deleted_id = old.items[0].memory_id

        async def assess(query, snippets):
            assert snippets == [n.content for n in old.items]
            assert all(len(x) == 320 and "dont-copy" not in x for x in snippets)
            assert (await client.delete(path + "/" + deleted_id)).is_success
            return [-12000] * len(snippets)

        monkeypatch.setattr(recall.ranker, "assess", assess)
        latest = await recall.prompt(**args)
        assert latest.policy == "hybrid-3"
        assert len(latest.items) == 3 and deleted_id not in {n.memory_id for n in latest.items}


def test_ranker_environment_never_inherits_service_configuration(monkeypatch, tmp_path):
    from threadkeep_adapters.recall import ranker_environment

    for variable in (
        "THREADKEEP_DATABASE_URL",
        "THREADKEEP_MEMORY_POLICY",
        "HF_TOKEN",
        "GEMINI_API_KEY",
        "MISTRAL_API_KEY",
        "OPENAI_API_KEY",
        "MEM0_API_KEY",
        "PYTHONPATH",
    ):
        monkeypatch.setenv(variable, "parent-only")
    env = ranker_environment(tmp_path)
    assert "parent-only" not in env.values()
    assert env["MEM0_TELEMETRY"] == "false"
    assert env["HF_HUB_OFFLINE"] == env["HF_HUB_DISABLE_IMPLICIT_TOKEN"] == "1"
    assert env["MEM0_DIR"] == env["HOME"] == str(tmp_path)
