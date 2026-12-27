"""Mock external inbox providers (idempotent and non-idempotent) with fault injection."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from sqlalchemy import text

from threadkeep_adapters.db import Database
from threadkeep_core.ids import new_id
from threadkeep_core.models import OperationStatus
from threadkeep_core.ports import ProviderPostResult


class SimulatedLostResponseError(TimeoutError):
    """Raised after remote commit to simulate an ambiguous lost HTTP response."""


class SimulatedRateLimitError(RuntimeError):
    """Simulates a transient provider HTTP 429 rate-limit response."""


@dataclass
class ProviderFaultConfig:
    drop_response_after_commit_once: bool = False
    fail_with_429_remaining: int = 0


class MockIdempotentInboxProvider:
    """Local mock inbox supporting stable provider idempotency keys and receipt queries."""

    supports_idempotency_key: bool = True

    def __init__(self, db: Database, faults: ProviderFaultConfig | None = None) -> None:
        self._db = db
        self.faults = faults or ProviderFaultConfig()

    async def post_message(
        self,
        *,
        tenant_id: str,
        destination: str,
        payload: dict[str, Any],
        idempotency_key: str | None,
    ) -> ProviderPostResult:
        if self.faults.fail_with_429_remaining > 0:
            self.faults.fail_with_429_remaining -= 1
            raise SimulatedRateLimitError("Provider returned HTTP 429 Too Many Requests")

        if not idempotency_key:
            raise ValueError("MockIdempotentInboxProvider requires an idempotency_key")

        async with self._db.tenant_tx(tenant_id) as conn:
            existing = (
                (
                    await conn.execute(
                        text(
                            """
                        SELECT receipt_id
                        FROM mock_inbox_items
                        WHERE tenant_id = :tid
                          AND destination = :dest
                          AND provider_idempotency_key = :ikey
                        """
                        ),
                        {"tid": tenant_id, "dest": destination, "ikey": idempotency_key},
                    )
                )
                .mappings()
                .first()
            )

            if existing is not None:
                receipt_id = str(existing["receipt_id"])
            else:
                receipt_id = new_id("rcpt")
                await conn.execute(
                    text(
                        """
                        INSERT INTO mock_inbox_items (
                            tenant_id, receipt_id, destination, provider_idempotency_key, payload
                        )
                        VALUES (:tid, :rid, :dest, :ikey, CAST(:payload AS JSONB))
                        """
                    ),
                    {
                        "tid": tenant_id,
                        "rid": receipt_id,
                        "dest": destination,
                        "ikey": idempotency_key,
                        "payload": json.dumps(payload),
                    },
                )

        # Remote commit is now durable in mock_inbox_items. Optionally drop the response!
        if self.faults.drop_response_after_commit_once:
            self.faults.drop_response_after_commit_once = False
            raise SimulatedLostResponseError(
                "Simulated network drop after mock inbox committed the message."
            )

        return ProviderPostResult(
            outcome=OperationStatus.CONFIRMED,
            receipt_id=receipt_id,
            provider_idempotency_key=idempotency_key,
        )

    async def query_receipt(
        self,
        *,
        tenant_id: str,
        idempotency_key: str,
    ) -> ProviderPostResult | None:
        async with self._db.tenant_tx(tenant_id) as conn:
            row = (
                (
                    await conn.execute(
                        text(
                            """
                        SELECT receipt_id
                        FROM mock_inbox_items
                        WHERE tenant_id = :tid AND provider_idempotency_key = :ikey
                        """
                        ),
                        {"tid": tenant_id, "ikey": idempotency_key},
                    )
                )
                .mappings()
                .first()
            )
        if row is None:
            return None
        return ProviderPostResult(
            outcome=OperationStatus.CONFIRMED,
            receipt_id=str(row["receipt_id"]),
            provider_idempotency_key=idempotency_key,
        )

    async def list_items(
        self, *, tenant_id: str, destination: str | None = None
    ) -> list[dict[str, Any]]:
        async with self._db.tenant_tx(tenant_id) as conn:
            rows = (
                (
                    await conn.execute(
                        text(
                            """
                        SELECT receipt_id, destination, provider_idempotency_key, payload, created_at
                        FROM mock_inbox_items
                        WHERE tenant_id = :tid
                          AND (CAST(:dest AS TEXT) IS NULL OR destination = CAST(:dest AS TEXT))
                        ORDER BY created_at ASC
                        """
                        ),
                        {"tid": tenant_id, "dest": destination},
                    )
                )
                .mappings()
                .all()
            )
        return [
            {
                "receipt_id": str(r["receipt_id"]),
                "destination": str(r["destination"]),
                "provider_idempotency_key": r["provider_idempotency_key"],
                "payload": dict(r["payload"]),
                "created_at": r["created_at"].isoformat(),
            }
            for r in rows
        ]


class MockNonIdempotentInboxProvider:
    """Mock provider that does NOT support idempotency keys or receipt lookup.

    If a response is lost after commit, the caller MUST enter `reconciling` and never blind-resend.
    """

    supports_idempotency_key: bool = False

    def __init__(self, db: Database, faults: ProviderFaultConfig | None = None) -> None:
        self._db = db
        self.faults = faults or ProviderFaultConfig()

    async def post_message(
        self,
        *,
        tenant_id: str,
        destination: str,
        payload: dict[str, Any],
        idempotency_key: str | None,
    ) -> ProviderPostResult:
        _ = idempotency_key
        receipt_id = new_id("rcpt")
        async with self._db.tenant_tx(tenant_id) as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO mock_inbox_items (
                        tenant_id, receipt_id, destination, provider_idempotency_key, payload
                    )
                    VALUES (:tid, :rid, :dest, NULL, CAST(:payload AS JSONB))
                    """
                ),
                {
                    "tid": tenant_id,
                    "rid": receipt_id,
                    "dest": destination,
                    "payload": json.dumps(payload),
                },
            )

        if self.faults.drop_response_after_commit_once:
            self.faults.drop_response_after_commit_once = False
            raise SimulatedLostResponseError(
                "Simulated network drop on non-idempotent provider after remote commit."
            )

        return ProviderPostResult(outcome=OperationStatus.CONFIRMED, receipt_id=receipt_id)

    async def query_receipt(
        self,
        *,
        tenant_id: str,
        idempotency_key: str,
    ) -> ProviderPostResult | None:
        _ = (tenant_id, idempotency_key)
        return None
