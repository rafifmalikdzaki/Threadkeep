"""Opt-in semantic recall over authorized rows. PostgreSQL owns all durable memory."""

from __future__ import annotations

import asyncio
import json
import os
import time
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

from threadkeep_adapters.config import ThreadkeepSettings
from threadkeep_adapters.repositories import ThreadkeepRepository
from threadkeep_core.models import MemoryRecord
from threadkeep_core.policy import redact_secrets
from threadkeep_runtime.memory import (
    BASELINE,
    FOCUSED,
    Backend,
    RankedNotes,
    Support,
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


class LocalRanker:
    """A lazily started local child. No listener, inherited API keys, or persistent index."""

    def __init__(self, *, sentences: bool = False) -> None:
        self.sentences = sentences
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
            env={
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
            },
        )

    async def close(self) -> None:
        proc, self._process = self._process, None
        if proc and proc.returncode is None:
            with suppress(ProcessLookupError):
                proc.kill()
            await proc.wait()

    async def rank(self, query: str, notes: list[str]) -> Rankings | None:
        """None indicates unavailability. Empty views mean no matches."""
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
                parts = support_queries(query) if self.sentences else ()
                queries = [query, *parts]
                message = json.dumps({"queries": queries, "notes": notes}, ensure_ascii=False)
                proc.stdin.write(message.encode() + b"\n")
                await proc.stdin.drain()
                return _parse_rankings(
                    json.loads(await proc.stdout.readline()), len(notes), len(queries)
                )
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
        self.ranker = LocalRanker(sentences=self.policy == FOCUSED) if cfg.enable_mem0 else None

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
        return RankedNotes(
            by_id,
            [key for key in lexical if key in by_id],
            [key for key in semantic if key in by_id],
            "postgres-fallback" if ranked is None else "mem0",
            support,
        )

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
        if self.policy == FOCUSED and pool.support is not None:
            keys = [
                key
                for key in keys
                if key in pool.lexical or pool.support.keeps(pool.notes[key], pool.lexical)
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
        policy = self.policy if pool.backend == "mem0" else BASELINE
        prefs = None
        if not shared_only and pool.notes:
            # A hide/delete can race ranking. Omitted IDs no longer have access.
            current = await self.repo.memory_preferences(
                tenant_id=tenant_id, principal_id=principal_id, memory_ids=list(pool.notes)
            )
            prefs = {key: current.get(key, "hide") for key in pool.notes}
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
