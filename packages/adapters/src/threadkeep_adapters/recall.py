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
from threadkeep_runtime.memory import BASELINE, Backend, RankedNotes

_CANDIDATES = 24


class LocalRanker:
    """A lazily started local child. No listener, inherited API keys, or persistent index."""

    def __init__(self) -> None:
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

    async def rank(self, query: str, notes: list[str]) -> list[int] | None:
        """Return positions only. None indicates unavailability, [] means no matches."""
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
                message = json.dumps({"query": query, "notes": notes}, ensure_ascii=False)
                proc.stdin.write(message.encode() + b"\n")
                await proc.stdin.drain()
                ids = json.loads(await proc.stdout.readline())
                if (
                    not isinstance(ids, list)
                    or len(ids) > 8
                    or any(type(i) is not int or not 0 <= i < len(notes) for i in ids)
                    or len(set(ids)) != len(ids)
                ):
                    raise ValueError("Invalid ranker response")
                return ids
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
        self.ranker = LocalRanker() if cfg.enable_mem0 else None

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
        ranked = await self.ranker.rank(
            redact_secrets(query), [redact_secrets(m.content)[:512] for m in candidates]
        )
        lexical = [m.memory_id for m in base]
        semantic = [candidates[i].memory_id for i in (ranked or [])]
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
        return RankedNotes(
            by_id,
            [key for key in lexical if key in by_id],
            [key for key in semantic if key in by_id],
            "postgres-fallback" if ranked is None else "mem0",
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
        # Browsing should always expose the full result set, even for a narrow prompt policy.
        pool = await self.rankings(
            tenant_id=tenant_id,
            principal_id=principal_id,
            query=query,
            shared_only=shared_only,
            limit=limit,
        )
        return Matches([pool.notes[key] for key in pool.order()[:limit]], pool.backend)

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
