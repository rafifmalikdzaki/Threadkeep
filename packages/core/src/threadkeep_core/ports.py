"""Pure port protocols implemented by adapters and consumed by runtime."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any, Protocol

from threadkeep_core.models import (
    ApprovalRecord,
    Checkpoint,
    Decision,
    JobRecord,
    MemoryKind,
    MemoryRecord,
    OperationRecord,
    OperationStatus,
)


@dataclass(frozen=True, slots=True)
class ModelTurnRequest:
    tenant_id: str
    job_id: str
    decision_id: str
    system_prompt: str
    user_context: str
    max_output_tokens: int
    model_name: str
    prompt_version: str


@dataclass(frozen=True, slots=True)
class ModelTurnResponse:
    decision: Decision
    input_tokens: int
    output_tokens: int
    estimated_cost_usd: Decimal
    model_version: str
    raw_repair_attempts: int = 0


@dataclass(frozen=True, slots=True)
class ProviderPostResult:
    outcome: OperationStatus
    receipt_id: str | None = None
    provider_idempotency_key: str | None = None
    error_message: str | None = None


class ClockPort(Protocol):
    def now_utc(self) -> datetime: ...


class ModelPort(Protocol):
    async def decide(self, request: ModelTurnRequest) -> ModelTurnResponse: ...


class ArtifactStorePort(Protocol):
    async def put_bytes(
        self,
        *,
        tenant_id: str,
        artifact_id: str,
        content: bytes,
        content_type: str = "application/json",
    ) -> str:
        """Persist immutable artifact bytes and return its sha256 digest."""
        ...

    async def get_bytes(self, *, tenant_id: str, artifact_id: str) -> bytes: ...

    def sign_access_url(
        self,
        *,
        tenant_id: str,
        artifact_id: str,
        expires_in_seconds: int = 300,
    ) -> str: ...


class InboxProviderPort(Protocol):
    supports_idempotency_key: bool

    async def post_message(
        self,
        *,
        tenant_id: str,
        destination: str,
        payload: dict[str, Any],
        idempotency_key: str | None,
    ) -> ProviderPostResult: ...

    async def query_receipt(
        self,
        *,
        tenant_id: str,
        idempotency_key: str,
    ) -> ProviderPostResult | None: ...


class MemoryStorePort(Protocol):
    async def add_memory(self, record: MemoryRecord) -> None: ...

    async def search_memories(
        self,
        *,
        tenant_id: str,
        principal_id: str,
        query: str,
        kinds: tuple[MemoryKind, ...] | None = None,
        limit: int = 10,
        use_vector_rrf: bool = False,
    ) -> list[MemoryRecord]: ...

    async def delete_memory(self, *, tenant_id: str, memory_id: str) -> bool: ...


class StateStorePort(Protocol):
    async def load_job(self, *, tenant_id: str, job_id: str) -> JobRecord | None: ...

    async def load_checkpoint(self, *, tenant_id: str, job_id: str) -> Checkpoint | None: ...

    async def save_checkpoint(
        self,
        *,
        tenant_id: str,
        job_id: str,
        transition_id: str,
        expected_revision: int,
        checkpoint: Checkpoint,
    ) -> int: ...

    async def load_operation(
        self, *, tenant_id: str, operation_id: str
    ) -> OperationRecord | None: ...

    async def load_approval(self, *, tenant_id: str, approval_id: str) -> ApprovalRecord | None: ...
