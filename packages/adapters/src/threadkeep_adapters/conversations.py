"""Owner-scoped conversation storage. Only opaque references cross the outbox."""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from threadkeep_adapters.db import Database
from threadkeep_adapters.recall import Matches
from threadkeep_adapters.repositories import ThreadkeepRepository, lock_request
from threadkeep_core.chat import ChatMessage, ChatModelOption, ChatResult, Exchange, JobEvidence
from threadkeep_core.ids import new_id, payload_digest, workflow_id_for_thread
from threadkeep_core.models import Principal


class ChatConflict(Exception):
    """A message conflicts with an in-flight turn or previous request."""


class ChatMissing(Exception):
    """Resource is missing or belongs to a different principal."""


def _scope(user: Principal, thread_id: str | None = None) -> dict[str, Any]:
    return {"tid": user.tenant_id, "owner": user.principal_id, "thread": thread_id}


async def _notify(conn: AsyncConnection, args: dict[str, Any]) -> None:
    await conn.execute(
        text("""
        UPDATE conversations SET revision = revision + 1, updated_at = NOW()
        WHERE tenant_id=:tid AND thread_id=:thread
    """),
        args,
    )
    await conn.execute(text("SELECT pg_notify('threadkeep_timeline', :thread)"), args)


async def _owned(
    conn: AsyncConnection, args: dict[str, Any], *, lock: bool = False
) -> dict[str, Any]:
    row = (
        (
            await conn.execute(
                text(
                    """
        SELECT thread_id, job_id, title, revision, updated_at, created_at
        FROM conversations WHERE tenant_id=:tid AND owner_id=:owner AND thread_id=:thread
    """
                    + (" FOR UPDATE" if lock else "")
                ),
                args,
            )
        )
        .mappings()
        .first()
    )
    if not row:
        raise ChatMissing
    return dict(row)


class ConversationStore:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def submit(
        self,
        user: Principal,
        message: ChatMessage,
        model: ChatModelOption,
        key: str,
        *,
        thread_id: str | None = None,
        job_id: str | None = None,
    ) -> dict[str, Any]:
        """Commit the turn, sequence, inbox and delivery intent together, even for turn one."""
        tenant = user.tenant_id
        ikey = "chat:" + payload_digest([user.principal_id, key])
        # Keep pre-memory idempotency keys replayable when the new option is off.
        payload = message.model_dump(exclude=None if message.use_memory else {"use_memory"})
        digest = payload_digest([user.principal_id, thread_id, job_id, payload])
        args = {**_scope(user, thread_id), "ikey": ikey, "digest": digest, "job": job_id}
        async with self.db.tenant_tx(tenant) as conn:
            await lock_request(conn, tenant, ikey)
            existing = (
                (
                    await conn.execute(
                        text("""
                SELECT i.thread_id, i.job_id AS turn_id, i.payload_digest, c.owner_id
                FROM inbox_events i LEFT JOIN conversations c USING (tenant_id, thread_id)
                WHERE i.tenant_id=:tid AND i.idempotency_key=:ikey
            """),
                        args,
                    )
                )
                .mappings()
                .first()
            )
            if existing:
                if (
                    existing["payload_digest"] != digest
                    or existing["owner_id"] != user.principal_id
                ):
                    raise ChatConflict(
                        "This request key is no longer available. Start a new request."
                    )
                return {
                    "thread_id": existing["thread_id"],
                    "turn_id": existing["turn_id"],
                    "replayed": True,
                }

            if not thread_id and job_id:
                if not await conn.scalar(
                    text("""
                    SELECT 1 FROM jobs WHERE tenant_id=:tid AND job_id=:job FOR UPDATE
                """),
                    args,
                ):
                    raise ChatMissing
                thread_id = await conn.scalar(
                    text("""
                    SELECT thread_id FROM conversations
                    WHERE tenant_id=:tid AND owner_id=:owner AND job_id=:job
                """),
                    args,
                )
                args["thread"] = thread_id

            if thread_id:
                await _owned(conn, args, lock=True)
                if await conn.scalar(
                    text("""
                    SELECT 1 FROM chat_turns WHERE tenant_id=:tid AND thread_id=:thread
                        AND status IN ('queued','running')
                """),
                    args,
                ):
                    raise ChatConflict(
                        "Wait for the pending reply or stop it before sending another message."
                    )
            else:
                thread_id = new_id("chat")
                args.update(
                    thread=thread_id,
                    workflow=workflow_id_for_thread(tenant, thread_id),
                    title=" ".join(message.message.split())[:88],
                )
                await conn.execute(
                    text("""
                    INSERT INTO threads (tenant_id, thread_id, workflow_id) VALUES (:tid,:thread,:workflow)
                """),
                    args,
                )
                await conn.execute(
                    text("""
                    INSERT INTO conversations (tenant_id, thread_id, owner_id, job_id, title)
                    VALUES (:tid,:thread,:owner,:job,:title)
                """),
                    args,
                )

            seq = await conn.scalar(
                text("""
                UPDATE threads SET next_seq=next_seq+1, updated_at=NOW()
                WHERE tenant_id=:tid AND thread_id=:thread RETURNING next_seq
            """),
                args,
            )
            event_id, turn_id = new_id("evt"), new_id("turn")
            # The existing inbox/outbox job_id holds the work item ID. No synthetic
            # job, prompt, response or attachment enters Temporal or the job timeline.
            event = {
                "tenant_id": tenant,
                "thread_id": thread_id,
                "job_id": turn_id,
                "event_id": event_id,
                "thread_seq": seq,
                "event_type": "chat_turn",
            }
            args.update(
                seq=seq,
                event=event_id,
                turn=turn_id,
                payload=json.dumps(event),
                workflow=workflow_id_for_thread(tenant, thread_id),
                message=message.message,
                intent=message.intent,
                use_memory=message.use_memory,
                model=model.id,
                name=model.name,
            )
            await conn.execute(
                text("""
                INSERT INTO chat_turns (tenant_id, thread_id, turn_id, thread_seq, message,
                    intent, model_id, model_name, status, use_memory)
                VALUES (:tid,:thread,:turn,:seq,:message,:intent,:model,:name,'queued',:use_memory)
            """),
                args,
            )
            await conn.execute(
                text("""
                INSERT INTO inbox_events (tenant_id, thread_id, job_id, event_id, thread_seq,
                    idempotency_key, payload_digest, event_type, payload)
                VALUES (:tid,:thread,:turn,:event,:seq,:ikey,:digest,'chat_turn',CAST(:payload AS jsonb))
            """),
                args,
            )
            await conn.execute(
                text("""
                INSERT INTO outbox_events (tenant_id, thread_id, job_id, workflow_id, event_id,
                    thread_seq, signal_name, payload)
                VALUES (:tid,:thread,:turn,:workflow,:event,:seq,'thread_event',CAST(:payload AS jsonb))
            """),
                args,
            )
            await conn.execute(text("SELECT pg_notify('threadkeep_outbox', :event)"), args)
            await _notify(conn, args)
            return {"thread_id": thread_id, "turn_id": turn_id, "replayed": False}

    async def recent(
        self, user: Principal, *, job_id: str | None = None, limit: int = 100, offset: int = 0
    ) -> list[dict[str, Any]]:
        async with self.db.tenant_tx(user.tenant_id) as conn:
            rows = (
                await conn.execute(
                    text("""
                SELECT c.thread_id, c.title, c.job_id, c.revision, c.updated_at, t.status, t.model_id
                FROM conversations c JOIN LATERAL (
                    SELECT status, model_id FROM chat_turns
                    WHERE tenant_id=c.tenant_id AND thread_id=c.thread_id
                    ORDER BY thread_seq DESC LIMIT 1
                ) t ON TRUE
                WHERE tenant_id=:tid AND owner_id=:owner
                    AND (CAST(:job AS TEXT) IS NULL OR job_id=:job)
                ORDER BY c.updated_at DESC, c.thread_id LIMIT :limit OFFSET :offset
            """),
                    {**_scope(user), "limit": limit, "offset": offset, "job": job_id},
                )
            ).mappings()
            return [dict(row) for row in rows]

    async def read(
        self, user: Principal, thread_id: str, *, before: int | None = None, limit: int = 50
    ) -> dict[str, Any]:
        args = {**_scope(user, thread_id), "before": before, "limit": limit + 1}
        async with self.db.tenant_tx(user.tenant_id) as conn:
            chat = await _owned(conn, args)
            if limit:
                rows = (
                    (
                        await conn.execute(
                            text("""
                    SELECT turn_id, thread_seq, message, intent, model_id, model_name, status,
                        answer, draft, evidence, error, input_tokens, output_tokens, use_memory, memory_count,
                        estimated_cost_usd::text, created_at, updated_at
                    FROM chat_turns WHERE tenant_id=:tid AND thread_id=:thread
                        AND (CAST(:before AS BIGINT) IS NULL OR thread_seq < :before)
                    ORDER BY thread_seq DESC LIMIT :limit
                """),
                            args,
                        )
                    )
                    .mappings()
                    .all()
                )
                chat["turns"] = [dict(row) for row in reversed(rows[:limit])]
                chat["has_older"] = len(rows) > limit
            return chat

    async def memory_sources(self, user: Principal, thread_id: str, turn_id: str) -> dict[str, Any]:
        """Resolve only a completed chat turn owned by this reader."""
        async with self.db.tenant_tx(user.tenant_id) as conn:
            row = (
                (
                    await conn.execute(
                        text("""
                SELECT t.memory_count,t.memory_ids,t.memory_backend,t.memory_policy
                FROM conversations c JOIN chat_turns t USING(tenant_id,thread_id)
                WHERE c.tenant_id=:tid AND c.owner_id=:owner AND c.thread_id=:thread
                  AND t.turn_id=:turn AND t.status='completed' AND t.use_memory AND t.intent='chat'
            """),
                        {**_scope(user, thread_id), "turn": turn_id},
                    )
                )
                .mappings()
                .first()
            )
            if not row:
                raise ChatMissing
            return dict(row)

    async def rename(self, user: Principal, thread_id: str, title: str) -> None:
        args = {**_scope(user, thread_id), "title": title}
        async with self.db.tenant_tx(user.tenant_id) as conn:
            await _owned(conn, args, lock=True)
            await conn.execute(
                text("""
                UPDATE conversations SET title=:title WHERE tenant_id=:tid AND thread_id=:thread
            """),
                args,
            )
            await _notify(conn, args)

    async def delete(self, user: Principal, thread_id: str) -> None:
        args = _scope(user, thread_id)
        async with self.db.tenant_tx(user.tenant_id) as conn:
            await _owned(conn, args, lock=True)
            if await conn.scalar(
                text("""
                SELECT 1 FROM chat_turns WHERE tenant_id=:tid AND thread_id=:thread
                AND status IN ('queued','running')
            """),
                args,
            ):
                raise ChatConflict("Stop the pending reply before deleting the conversation.")
            # Retain only opaque delivery records and spend. Deleting the conversation
            # cascades to every prompt, response, draft and evidence snapshot.
            await conn.execute(
                text("""
                DELETE FROM conversations WHERE tenant_id=:tid AND thread_id=:thread
            """),
                args,
            )
            await conn.execute(text("SELECT pg_notify('threadkeep_timeline', :thread)"), args)

    async def cancel(self, user: Principal, thread_id: str, turn_id: str) -> None:
        args = {**_scope(user, thread_id), "turn": turn_id}
        async with self.db.tenant_tx(user.tenant_id) as conn:
            await _owned(conn, args, lock=True)
            previous = await conn.scalar(
                text("""
                SELECT status FROM chat_turns WHERE tenant_id=:tid AND thread_id=:thread
                    AND turn_id=:turn FOR UPDATE
            """),
                args,
            )
            if not previous:
                raise ChatMissing
            if previous not in ("queued", "running"):
                raise ChatConflict("This reply has already finished.")
            await conn.execute(
                text("""
                UPDATE chat_turns SET status='cancelled', updated_at=NOW()
                WHERE tenant_id=:tid AND turn_id=:turn
            """),
                args,
            )
            await conn.execute(
                text("""
                UPDATE budget_reservations SET status='unknown', reconciled_at=NOW()
                WHERE tenant_id=:tid AND job_id=:turn AND status='reserved'
            """),
                args,
            )
            await _notify(conn, args)

    async def claim(self, tenant_id: str, thread_id: str, turn_id: str) -> dict[str, Any] | None:
        """Claim once. An interrupted paid attempt is ambiguous, never an automatic retry."""
        args = {"tid": tenant_id, "thread": thread_id, "turn": turn_id}
        async with self.db.tenant_tx(tenant_id) as conn:
            row = (
                (
                    await conn.execute(
                        text("""
                SELECT c.job_id, c.owner_id, t.message, t.model_id, t.model_name, t.intent, t.status, t.thread_seq, t.use_memory
                FROM conversations c JOIN chat_turns t USING (tenant_id, thread_id)
                WHERE c.tenant_id=:tid AND c.thread_id=:thread AND t.turn_id=:turn
                FOR UPDATE OF c, t
            """),
                        args,
                    )
                )
                .mappings()
                .first()
            )
            if not row or row["status"] not in ("queued", "running"):
                return None
            error: str | None = None
            if row["status"] == "running" and row["model_id"] != "fixture":
                error = "The worker was interrupted. Provider usage is unknown. No automatic retry was sent."
                await conn.execute(
                    text("""
                    UPDATE budget_reservations SET status='unknown', reconciled_at=NOW()
                    WHERE tenant_id=:tid AND job_id=:turn AND status='reserved'
                """),
                    args,
                )
            else:
                try:
                    await ThreadkeepRepository.reserve_in_transaction(
                        conn,
                        tenant_id=tenant_id,
                        job_id=turn_id,
                        decision_id=turn_id,
                        amount_usd=Decimal("0")
                        if row["model_id"] == "fixture"
                        else Decimal("0.10"),
                    )
                except ValueError:
                    error = "The daily budget cannot cover this turn. Choose the offline model or try later."
            await conn.execute(
                text("""
                UPDATE chat_turns SET status=:status, error=:error, updated_at=NOW()
                WHERE tenant_id=:tid AND turn_id=:turn
            """),
                {**args, "status": "failed" if error else "running", "error": error},
            )
            await _notify(conn, args)
            if error:
                return None
            # A reply may quote private notes. Keep it in the transcript, never
            # silently include that exchange in a later prompt or another provider.
            history = (
                await conn.execute(
                    text("""
                SELECT message, answer FROM chat_turns
                WHERE tenant_id=:tid AND thread_id=:thread AND status='completed' AND memory_count=0 AND thread_seq < :seq
                ORDER BY thread_seq DESC LIMIT 10
            """),
                    {**args, "seq": row["thread_seq"]},
                )
            ).mappings()
            # Limit the transcript from the newest complete exchange, without splitting pairs.
            pairs: list[Exchange] = []
            remaining = 24000
            for item in history:
                remaining -= len(item["message"]) + len(item["answer"])
                if remaining < 0:
                    break
                pairs.append(Exchange.model_validate(item))
            return {**row, "history": list(reversed(pairs))}

    async def finish(
        self,
        tenant_id: str,
        thread_id: str,
        turn_id: str,
        *,
        result: ChatResult | None = None,
        evidence: JobEvidence | None = None,
        error: str | None = None,
        unbilled: bool = False,
        memory: Matches | None = None,
    ) -> None:
        """Settle spend with the reply. A late answer never resurrects a stopped conversation."""
        if (result is None) == (error is None):
            raise ValueError("Exactly one of result or error is required.")
        cost = result.estimated_cost_usd if result else (Decimal("0") if unbilled else None)
        args = {
            "tid": tenant_id,
            "thread": thread_id,
            "turn": turn_id,
            "cost": cost,
            "settlement": "unknown" if cost is None else "reconciled",
            "memory_count": len(memory.items) if memory else 0,
            "memory_ids": [item.memory_id for item in memory.items] if memory else [],
            "memory_backend": memory.backend if memory else None,
            "memory_policy": memory.policy if memory else None,
        }
        async with self.db.tenant_tx(tenant_id) as conn:
            await conn.execute(
                text("""
                SELECT 1 FROM conversations WHERE tenant_id=:tid AND thread_id=:thread FOR UPDATE
            """),
                args,
            )
            await conn.execute(
                text("""
                UPDATE budget_reservations SET status=:settlement, actual_usd=:cost, reconciled_at=NOW()
                WHERE tenant_id=:tid AND job_id=:turn AND decision_id=:turn AND status IN ('reserved','unknown')
            """),
                args,
            )
            changed = await conn.scalar(
                text("""
                UPDATE chat_turns SET status=:status, answer=:answer, draft=CAST(:draft AS jsonb),
                    evidence=CAST(:evidence AS jsonb), input_tokens=:input, output_tokens=:output,
                    estimated_cost_usd=:cost, error=:error, memory_count=:memory_count,
                    memory_ids=CAST(:memory_ids AS TEXT[]),memory_backend=:memory_backend,
                    memory_policy=:memory_policy, updated_at=NOW()
                WHERE tenant_id=:tid AND thread_id=:thread AND turn_id=:turn AND status IN ('running','queued')
                RETURNING 1
            """),
                {
                    **args,
                    "status": "completed" if result else "failed",
                    "answer": result.reply.text if result else None,
                    "draft": result.reply.draft.model_dump_json()
                    if result and result.reply.draft
                    else None,
                    "evidence": evidence.model_dump_json(exclude_none=True) if evidence else None,
                    "input": result.input_tokens if result else 0,
                    "output": result.output_tokens if result else 0,
                    "error": error,
                },
            )
            if changed:
                await _notify(conn, args)
