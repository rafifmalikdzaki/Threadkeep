"""Async SQLAlchemy 2 + psycopg 3 database engine with transaction-local RLS context."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncConnection,
    AsyncEngine,
    create_async_engine,
)


def to_psycopg_dsn(sqlalchemy_url: str) -> str:
    """Convert SQLAlchemy psycopg URL (`postgresql+psycopg://`) to raw psycopg DSN."""
    if sqlalchemy_url.startswith("postgresql+psycopg://"):
        return "postgresql://" + sqlalchemy_url.removeprefix("postgresql+psycopg://")
    return sqlalchemy_url


class Database:
    """Manages async PostgreSQL connection pooling with strict transaction-local RLS."""

    def __init__(self, url: str, *, pool_size: int = 10, max_overflow: int = 10) -> None:
        self._url = url
        self._engine: AsyncEngine = create_async_engine(
            url,
            pool_size=pool_size,
            max_overflow=max_overflow,
            pool_pre_ping=True,
            hide_parameters=True,
        )

    @property
    def url(self) -> str:
        return self._url

    @property
    def engine(self) -> AsyncEngine:
        return self._engine

    async def ping(self) -> bool:
        """Execute a lightweight connectivity check for `/readyz`."""
        try:
            async with self._engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
            return True
        except Exception:
            return False

    async def close(self) -> None:
        await self._engine.dispose()

    @asynccontextmanager
    async def tenant_tx(self, tenant_id: str) -> AsyncIterator[AsyncConnection]:
        """Open a transaction scoped strictly to `tenant_id` via PostgreSQL `SET LOCAL`."""
        if not tenant_id or not tenant_id.strip():
            raise ValueError("tenant_id must be non-empty for RLS transaction")
        async with self._engine.begin() as conn:
            await conn.execute(
                text("SELECT set_config('app.tenant_id', :tid, true)"),
                {"tid": tenant_id},
            )
            await conn.execute(text("SELECT set_config('app.role', 'tenant', true)"))
            yield conn

    @asynccontextmanager
    async def relay_tx(self) -> AsyncIterator[AsyncConnection]:
        """Open a transaction for the outbox relay worker with `app.role = 'relay'`."""
        async with self._engine.begin() as conn:
            await conn.execute(text("SELECT set_config('app.role', 'relay', true)"))
            await conn.execute(text("SELECT set_config('app.tenant_id', '', true)"))
            yield conn

    @asynccontextmanager
    async def admin_tx(self) -> AsyncIterator[AsyncConnection]:
        """Open an unscoped transaction (used only for bootstrap/health checks)."""
        async with self._engine.begin() as conn:
            yield conn
