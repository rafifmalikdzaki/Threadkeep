"""Conversation endpoints for general questions and private, job-linked review."""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections.abc import AsyncIterator, Callable
from typing import Any, Protocol

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import Field
from sse_starlette.sse import EventSourceResponse

from threadkeep_adapters.chat_model import chat_models
from threadkeep_adapters.config import ThreadkeepSettings
from threadkeep_adapters.conversations import ChatConflict, ChatMissing, ConversationStore
from threadkeep_adapters.repositories import ThreadkeepRepository
from threadkeep_core.chat import ChatData, ChatMessage, ChatModelOption
from threadkeep_core.models import Principal
from threadkeep_runtime.memory import Backend, Preference, snippet


class Source(ChatData):
    memory_id: str
    content: str
    scope: str
    preference: Preference


class MemorySources(ChatData):
    backend: Backend | None
    policy: str | None
    count: int
    items: list[Source]
    can_write: bool


class StartChat(ChatMessage):
    job_id: str | None = Field(default=None, min_length=1, max_length=128)


class Title(ChatData):
    title: str = Field(min_length=1, max_length=100, pattern=r"^[^\x00]+$")


class Hub(Protocol):
    def subscribe(self, job_id: str) -> asyncio.Event: ...
    def unsubscribe(self, job_id: str, ev: asyncio.Event) -> None: ...


def install_chat(
    app: FastAPI,
    settings: ThreadkeepSettings,
    store: ConversationStore,
    repository: ThreadkeepRepository,
    hub: Hub,
    require_scope: Callable[[str], Any],
) -> None:
    read = require_scope("jobs:read")

    def writer(user: Principal = Depends(read)) -> Principal:
        if "jobs:write" not in user.scopes:
            raise HTTPException(403, "Conversation access requires jobs:write.")
        return user

    def available(user: Principal) -> dict[str, ChatModelOption]:
        return {
            k: v
            for k, v in chat_models(settings).items()
            if not v.live or "chat:live" in user.scopes
        }

    def model(user: Principal, message: ChatMessage) -> ChatModelOption:
        if message.use_memory and "memory:read" not in user.scopes:
            raise HTTPException(403, "Saved notes require memory:read access.")
        selected = available(user).get(message.model_id)
        if not selected:
            raise HTTPException(422, "This model is unavailable. Select a configured model.")
        return selected

    @app.exception_handler(ChatConflict)
    async def conflict(_: Request, error: ChatConflict) -> JSONResponse:
        return JSONResponse(status_code=409, content={"detail": str(error)})

    @app.exception_handler(ChatMissing)
    async def missing(_: Request, error: ChatMissing) -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": "Conversation or job unavailable."})

    @app.get("/v1/chat/models")
    async def models(user: Principal = Depends(read)) -> list[ChatModelOption]:
        return list(available(user).values())

    @app.get("/v1/conversations")
    async def conversations(
        job_id: str | None = None,
        limit: int = Query(default=100, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
        user: Principal = Depends(read),
    ) -> list[dict[str, Any]]:
        return await store.recent(user, job_id=job_id, limit=limit, offset=offset)

    @app.post("/v1/conversations", status_code=202)
    async def start_chat(
        body: StartChat,
        key: str = Header(..., alias="Idempotency-Key", min_length=1, max_length=200),
        user: Principal = Depends(writer),
    ) -> dict[str, Any]:
        selected = model(user, body)
        await repository.ensure_tenant(user.tenant_id)
        return await store.submit(user, body, selected, key, job_id=body.job_id)

    @app.get("/v1/conversations/{thread_id}")
    async def conversation(
        thread_id: str,
        before: int | None = Query(default=None, ge=1),
        user: Principal = Depends(read),
    ) -> dict[str, Any]:
        return await store.read(user, thread_id, before=before)

    @app.post("/v1/conversations/{thread_id}/turns", status_code=202)
    async def send(
        thread_id: str,
        body: ChatMessage,
        key: str = Header(..., alias="Idempotency-Key", min_length=1, max_length=200),
        user: Principal = Depends(writer),
    ) -> dict[str, Any]:
        return await store.submit(user, body, model(user, body), key, thread_id=thread_id)

    @app.get("/v1/conversations/{thread_id}/turns/{turn_id}/memory")
    async def sources(
        thread_id: str, turn_id: str, response: Response, user: Principal = Depends(read)
    ) -> MemorySources:
        """Return still-authorized excerpts in prompt order, never a new semantic search."""
        if "memory:read" not in user.scopes:
            raise HTTPException(403, "Saved notes require memory:read access.")
        response.headers["Cache-Control"] = "private, no-store"
        used = await store.memory_sources(user, thread_id, turn_id)
        ids = used["memory_ids"]
        notes = (
            await repository.search_memories(
                tenant_id=user.tenant_id,
                principal_id=user.principal_id,
                query="",
                memory_ids=ids,
                limit=3,
            )
            if ids
            else []
        )
        by_id = {note.memory_id: snippet(note) for note in notes}
        prefs = await repository.memory_preferences(
            tenant_id=user.tenant_id, principal_id=user.principal_id, memory_ids=list(by_id)
        )
        return MemorySources(
            backend=used["memory_backend"],
            policy=used["memory_policy"],
            count=used["memory_count"],
            items=[
                Source(
                    memory_id=key,
                    scope=by_id[key].scope,
                    content=by_id[key].content,
                    preference=prefs[key],
                )
                for key in ids
                if key in by_id and key in prefs
            ],
            can_write="memory:write" in user.scopes,
        )

    @app.post("/v1/conversations/{thread_id}/turns/{turn_id}/cancel", status_code=204)
    async def cancel(thread_id: str, turn_id: str, user: Principal = Depends(writer)) -> Response:
        await store.cancel(user, thread_id, turn_id)
        return Response(status_code=204)

    @app.patch("/v1/conversations/{thread_id}", status_code=204)
    async def rename(thread_id: str, body: Title, user: Principal = Depends(writer)) -> Response:
        await store.rename(user, thread_id, body.title)
        return Response(status_code=204)

    @app.delete("/v1/conversations/{thread_id}", status_code=204)
    async def delete(thread_id: str, user: Principal = Depends(writer)) -> Response:
        await store.delete(user, thread_id)
        return Response(status_code=204)

    @app.get("/v1/conversations/{thread_id}/events")
    async def updates(
        thread_id: str,
        last_event_id: int = Header(default=0, alias="Last-Event-ID", ge=0),
        once: bool = False,
        user: Principal = Depends(read),
    ) -> EventSourceResponse:
        await store.read(user, thread_id, limit=0)

        async def events() -> AsyncIterator[dict[str, str]]:
            cursor = last_event_id
            wake = hub.subscribe(thread_id)
            try:
                while True:
                    wake.clear()
                    try:
                        chat = await store.read(user, thread_id, limit=0)
                    except ChatMissing:
                        yield {"event": "deleted", "data": "{}"}
                        return
                    if chat["revision"] > cursor:
                        cursor = chat["revision"]
                        yield {
                            "event": "changed",
                            "id": str(cursor),
                            "data": json.dumps({"revision": cursor}),
                        }
                    if once:
                        return
                    with contextlib.suppress(TimeoutError):
                        await asyncio.wait_for(wake.wait(), timeout=5)
            finally:
                hub.unsubscribe(thread_id, wake)

        return EventSourceResponse(events(), headers={"Cache-Control": "no-store"})
