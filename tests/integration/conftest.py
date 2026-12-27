"""Keep synthetic decision requests out of any later relay or benchmark run."""

from collections.abc import AsyncIterator
from uuid import uuid4

import pytest
from sqlalchemy import text

from threadkeep_adapters import Database, ThreadkeepSettings


@pytest.fixture
async def routing_tenant() -> AsyncIterator[str]:
    """These tests drive the worker directly and never need signal-with-start."""
    tenant = "test-route-" + uuid4().hex
    db = Database(ThreadkeepSettings.from_env().database_url)
    try:
        yield tenant
    finally:
        try:
            async with db.tenant_tx(tenant) as conn:
                await conn.execute(
                    text("DELETE FROM outbox_events WHERE tenant_id=:tid"), {"tid": tenant}
                )
        finally:
            await db.close()
