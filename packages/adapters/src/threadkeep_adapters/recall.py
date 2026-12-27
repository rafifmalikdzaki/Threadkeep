"""Opt-in semantic recall over authorized rows. PostgreSQL owns all durable memory."""

from __future__ import annotations

import asyncio
import json
import os
import time
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, replace
from pathlib import Path

from threadkeep_adapters.config import ThreadkeepSettings
from threadkeep_adapters.repositories import ThreadkeepRepository
from threadkeep_core.models import MemoryRecord
from threadkeep_core.policy import redact_secrets
from threadkeep_runtime.memory import (
    BASELINE,
    Backend,
    RankedNotes,
    Support,
    assessable,
    reader_question,
    support_queries,
)

_CANDIDATES = 24

type Rankings = list[list[tuple[int, int]]]


def _parse_rankings(raw: object, count: int, views: int) -> Rankings:
    """Only bounded positions and integer similarities may cross the child boundary."""
    if not isinstance(raw, list) or len(raw) != views:
        raise ValueError("Invalid ranker response")
    results: Rankings = []
    for view in raw:
        if not isinstance(view, list) or len(view) > 8:
            raise ValueError("Invalid ranking")
        scores: dict[int, int] = {}
        for hit in view:
            if not isinstance(hit, list) or len(hit) != 2:
                raise ValueError("Invalid match")
            position, score = hit
            if (
                type(position) is not int
                or not 0 <= position < count
                or position in scores
                or type(score) is not int
                or not 570 <= score <= 1000
            ):
                raise ValueError("Invalid position or similarity")
            scores[position] = score
        results.append(list(scores.items()))
    return results


def _parse_answers(raw: object, count: int) -> list[int] | None:
    if raw is None:
        return None
    if (
        not isinstance(raw, list)
        or len(raw) != count
        or any(type(x) is not int or abs(x) > 100_000 for x in raw)
    ):
        raise ValueError("Invalid answerability scores")
    return raw


def _visible(pool: RankedNotes, notes: dict[str, MemoryRecord]) -> RankedNotes:
    """Remove revoked evidence before using agreement or comparing answer scores."""
    support = pool.support
    if support and notes.keys() != pool.notes.keys():

        def keep(scores: dict[str, int]) -> dict[str, int]:
            return {key: value for key, value in scores.items() if key in notes}

        support = replace(
            support,
            views=tuple(keep(view) for view in support.views),
            answers=keep(support.answers) if support.answers is not None else None,
        )
    return replace(
        pool,
        notes=notes,
        lexical=[key for key in pool.lexical if key in notes],
        semantic=[key for key in pool.semantic if key in notes],
        support=support,
    )


def ranker_environment(state: Path) -> dict[str, str]:
    """Identical isolated environment for live lookup and offline cost measurements."""
    return {
        "HOME": str(state),
        "MEM0_DIR": str(state),
        "MEM0_TELEMETRY": "false",
        "HF_HOME": str(state / "huggingface"),
        "FASTEMBED_CACHE_PATH": str(state / "models"),
        "HF_HUB_DISABLE_IMPLICIT_TOKEN": "1",
        "HF_HUB_DISABLE_TELEMETRY": "1",
        "HF_HUB_OFFLINE": "1",
        "TOKENIZERS_PARALLELISM": "false",
        "OMP_NUM_THREADS": "2",
        "OPENBLAS_NUM_THREADS": "1",
    }


class LocalRanker:
    """A lazily started local child. No listener, inherited API keys, or persistent index."""

    def __init__(self, *, sentences: bool = False, answers: bool = False) -> None:
        self.sentences = sentences
        self.answers = answers
        self._process: asyncio.subprocess.Process | None = None
        self._lock = asyncio.Lock()
        self._retry_at = 0.0

    async def _start(self) -> asyncio.subprocess.Process:
        project = Path(__file__).resolve().parents[4] / "integrations/mem0"
        state = Path(".threadkeep-data/mem0").resolve()
        if not (state / "ready").is_file():
            raise FileNotFoundError("Run ./scripts/setup-mem0 first")
        interpreter = (
            project / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        )
        return await asyncio.create_subprocess_exec(
            str(interpreter),
            "-I",
            "-u",
            str(project / "rank.py"),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            cwd=state,
            env=ranker_environment(state),
        )

    async def close(self) -> None:
        proc, self._process = self._process, None
        if proc and proc.returncode is None:
            with suppress(ProcessLookupError):
                proc.kill()
            await proc.wait()

    async def rank(self, query: str, notes: list[str]) -> Rankings | None:
        """None indicates unavailability. Empty views mean no matches."""
        parts = support_queries(query) if self.sentences else ()
        queries = [query, *parts]
        return await self._request(
            {"queries": queries, "notes": notes},
            lambda raw: _parse_rankings(raw, len(notes), len(queries)),
        )

    async def assess(self, question: str, snippets: list[str]) -> list[int] | None:
        if not 1 <= len(snippets) <= 3 or any(len(note) > 320 for note in snippets):
            raise ValueError("Answerability input exceeded the prompt budget")
        return await self._request(
            {"question": question, "snippets": snippets},
            lambda raw: _parse_answers(raw, len(snippets)),
        )

    async def _request[T](self, data: dict[str, object], parse: Callable[[object], T]) -> T | None:
        if self._retry_at > time.monotonic():
            return None
        try:
            await asyncio.wait_for(self._lock.acquire(), timeout=1)
        except TimeoutError:
            return None
        try:
            cold = self._process is None or self._process.returncode is not None
            async with asyncio.timeout(10 if cold else 3):
                if cold:
                    self._process = await self._start()
                proc = self._process
                assert proc and proc.stdin and proc.stdout
                message = json.dumps(data, ensure_ascii=False)
                proc.stdin.write(message.encode() + b"\n")
                await proc.stdin.drain()
                return parse(json.loads(await proc.stdout.readline()))
        except asyncio.CancelledError:
            # A late response must never be interpreted as the next reader's ranking.
            await self.close()
            raise
        except (OSError, ValueError, TimeoutError):
            await self.close()
            self._retry_at = time.monotonic() + 30
            return None
        finally:
            self._lock.release()


@dataclass(frozen=True)
class Matches:
    items: list[MemoryRecord]
    backend: Backend
    policy: str = BASELINE.name


class MemoryRecall:
    def __init__(self, repo: ThreadkeepRepository, cfg: ThreadkeepSettings):
        self.repo = repo
        self.vector = cfg.enable_pgvector
        self.policy = cfg.memory_policy
        self.ranker = (
            LocalRanker(sentences=self.policy.uses_scores, answers=self.policy.uses_reader)
            if cfg.enable_mem0
            else None
        )

    async def close(self) -> None:
        if self.ranker:
            await self.ranker.close()

    async def rankings(
        self,
        *,
        tenant_id: str,
        principal_id: str,
        query: str,
        shared_only: bool = False,
        limit: int = _CANDIDATES,
        exclude_hidden: bool = False,
    ) -> RankedNotes:
        query = query.strip()[:512]
        base = await self.repo.search_memories(
            tenant_id=tenant_id,
            principal_id=principal_id,
            query=query,
            shared_only=shared_only,
            exclude_hidden=exclude_hidden,
            limit=max(limit, _CANDIDATES) if self.ranker and query else limit,
            use_vector_rrf=self.vector,
        )
        if not self.ranker or not query:
            return RankedNotes(
                {r.memory_id: r for r in base}, [r.memory_id for r in base], [], "postgres"
            )

        # Bounded candidate pool, including recent items with no lexical overlap.
        candidates = base[:_CANDIDATES]
        if len(candidates) < _CANDIDATES:
            recent = await self.repo.search_memories(
                tenant_id=tenant_id,
                principal_id=principal_id,
                query="",
                shared_only=shared_only,
                exclude_hidden=exclude_hidden,
                limit=_CANDIDATES,
            )
            seen = {r.memory_id for r in candidates}
            candidates.extend(r for r in recent if r.memory_id not in seen)
            del candidates[_CANDIDATES:]
        if not candidates:
            return RankedNotes({}, [], [], "postgres")
        safe_query = redact_secrets(query)
        ranked = await self.ranker.rank(
            safe_query, [redact_secrets(m.content)[:512] for m in candidates]
        )
        lexical = [m.memory_id for m in base]
        # Only the full query can nominate candidates. Sentence matches are
        # evidence for the original shortlist, never additional note IDs.
        semantic = [candidates[i].memory_id for i, _ in ranked[0]] if ranked else []
        ids = list(dict.fromkeys(lexical + semantic))
        # Never trust text from another store. Recheck access, expiry and erasure
        # after the external step, without holding a SQL connection while ranking.
        current = (
            await self.repo.search_memories(
                tenant_id=tenant_id,
                principal_id=principal_id,
                query="",
                shared_only=shared_only,
                memory_ids=ids,
                exclude_hidden=exclude_hidden,
                limit=len(ids),
            )
            if ids
            else []
        )
        by_id = {m.memory_id: m for m in current}
        support = None
        if ranked is not None:
            support = Support(
                safe_query,
                tuple(
                    {
                        candidates[i].memory_id: score
                        for i, score in view
                        if candidates[i].memory_id in by_id
                    }
                    for view in ranked
                ),
            )
        pool = RankedNotes(
            by_id,
            [key for key in lexical if key in by_id],
            [key for key in semantic if key in by_id],
            "postgres-fallback" if ranked is None else "mem0",
            support,
        )
        if not self.ranker.answers or support is None:
            return pool
        shortlist = pool.select(BASELINE)
        if (
            not shortlist
            or not assessable(safe_query)
            or ("?" not in safe_query and not self.policy.recognizes_unmarked)
        ):
            return replace(pool, support=replace(support, answers={}))

        scores = await self.ranker.assess(
            reader_question(safe_query), [note.content for note in shortlist]
        )
        # Access may change during either child exchange. Discard scores if
        # the shortlist changed, and never reintroduce a deleted or hidden ID.
        authorized = await self.repo.search_memories(
            tenant_id=tenant_id,
            principal_id=principal_id,
            query="",
            shared_only=shared_only,
            memory_ids=list(by_id),
            exclude_hidden=exclude_hidden,
            limit=len(by_id),
        )
        current_ids = {note.memory_id: note for note in authorized}
        final = _visible(pool, current_ids)
        if scores is None or final.support is None or final.select(BASELINE) != shortlist:
            return final
        answers = {note.memory_id: score for note, score in zip(shortlist, scores, strict=True)}
        return replace(final, support=replace(final.support, answers=answers))

    async def search(
        self,
        *,
        tenant_id: str,
        principal_id: str,
        query: str,
        shared_only: bool = False,
        limit: int = 10,
    ) -> Matches:
        # Manual searches always include keyword hits so a reader can still
        # find and manage a note. Only filter the additional semantic matches.
        pool = await self.rankings(
            tenant_id=tenant_id,
            principal_id=principal_id,
            query=query,
            shared_only=shared_only,
            limit=limit,
        )
        keys = pool.order()[:limit]
        policy = pool.effective_policy(self.policy)
        if policy.uses_scores and pool.support is not None:
            keys = [
                key
                for key in keys
                if key in pool.lexical or pool.support.keeps(pool.notes[key], pool.lexical, policy)
            ]
        return Matches([pool.notes[key] for key in keys], pool.backend)

    async def prompt(
        self,
        *,
        tenant_id: str,
        principal_id: str,
        query: str,
        shared_only: bool,
    ) -> Matches:
        if not query.strip():
            return Matches([], "postgres")
        pool = await self.rankings(
            tenant_id=tenant_id,
            principal_id=principal_id,
            query=query,
            shared_only=shared_only,
            exclude_hidden=not shared_only,
        )
        policy = pool.effective_policy(self.policy)
        prefs = None
        if not shared_only and pool.notes:
            # A hide/delete can race ranking. Omitted IDs no longer have access.
            prefs = await self.repo.memory_preferences(
                tenant_id=tenant_id, principal_id=principal_id, memory_ids=list(pool.notes)
            )
            visible = {
                key: note for key, note in pool.notes.items() if prefs.get(key, "hide") != "hide"
            }
            if len(visible) != len(pool.notes):
                pool = _visible(pool, visible)
        return Matches(pool.select(policy, prefs), pool.backend, policy.name)

    async def for_prompt(
        self,
        *,
        tenant_id: str,
        principal_id: str,
        query: str,
        shared_only: bool,
    ) -> list[MemoryRecord]:
        result = await self.prompt(
            tenant_id=tenant_id, principal_id=principal_id, query=query, shared_only=shared_only
        )
        return result.items
