"""Strict domain contracts, discriminated decisions, and versioned checkpoints."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, field_validator

from threadkeep_core.routing import DecisionRoute


class StrictModel(BaseModel):
    """Base model with forbidden extra fields and strict validation."""

    model_config = ConfigDict(extra="forbid", frozen=True)


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("Timestamp must be timezone-aware")
    return dt.astimezone(UTC)


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    WAITING_USER = "waiting_user"
    WAITING_APPROVAL = "waiting_approval"
    SLEEPING = "sleeping"
    RECONCILING = "reconciling"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


TERMINAL_JOB_STATUSES: frozenset[JobStatus] = frozenset(
    {JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.CANCELLED}
)


class OperationStatus(StrEnum):
    PROPOSED = "proposed"
    AUTHORIZED = "authorized"
    DISPATCHING = "dispatching"
    CONFIRMED = "confirmed"
    REJECTED = "rejected"
    FAILED = "failed"
    UNKNOWN = "unknown"


class ApprovalStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    DENIED = "denied"
    EXPIRED = "expired"


class MemoryKind(StrEnum):
    RECENT = "recent"
    EPISODE = "episode"
    SEMANTIC = "semantic"
    PROCEDURAL = "procedural"


class ProposeToolDecision(StrictModel):
    kind: Literal["propose_tool"] = "propose_tool"
    tool: str = Field(min_length=1, max_length=128)
    args: dict[str, Any]
    evidence_refs: list[str] = Field(default_factory=list)
    reason: str = Field(min_length=1, max_length=1000)
    occurrence_key: str = Field(default="primary", min_length=1, max_length=64)

    @field_validator("tool")
    @classmethod
    def _validate_tool_name(cls, value: str) -> str:
        if "." not in value or any(ch.isspace() for ch in value):
            raise ValueError("Tool name must be namespaced (e.g. 'inbox.post') with no spaces")
        return value


class AskUserDecision(StrictModel):
    kind: Literal["ask_user"] = "ask_user"
    question: str = Field(min_length=1, max_length=1000)
    missing_fields: list[str] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)
    reason: str = Field(min_length=1, max_length=1000)


class SleepUntilDecision(StrictModel):
    kind: Literal["sleep_until"] = "sleep_until"
    wake_at: datetime
    wake_reason: str = Field(min_length=1, max_length=500)
    evidence_refs: list[str] = Field(default_factory=list)
    reason: str = Field(min_length=1, max_length=1000)

    @field_validator("wake_at")
    @classmethod
    def _validate_tz(cls, value: datetime) -> datetime:
        return _ensure_utc(value)


class ReconcileDecision(StrictModel):
    kind: Literal["reconcile"] = "reconcile"
    operation_id: str = Field(min_length=1, max_length=128)
    evidence_refs: list[str] = Field(default_factory=list)
    reason: str = Field(min_length=1, max_length=1000)


class CompleteDecision(StrictModel):
    kind: Literal["complete"] = "complete"
    summary: str = Field(min_length=1, max_length=2000)
    evidence_refs: list[str] = Field(min_length=1)
    unresolved_items: list[str] = Field(default_factory=list)
    reason: str = Field(min_length=1, max_length=1000)


class FailDecision(StrictModel):
    kind: Literal["fail"] = "fail"
    error_code: str = Field(min_length=1, max_length=64)
    summary: str = Field(min_length=1, max_length=2000)
    evidence_refs: list[str] = Field(default_factory=list)
    reason: str = Field(min_length=1, max_length=1000)


Decision = Annotated[
    ProposeToolDecision
    | AskUserDecision
    | SleepUntilDecision
    | ReconcileDecision
    | CompleteDecision
    | FailDecision,
    Field(discriminator="kind"),
]

DECISION_ADAPTER: TypeAdapter[Decision] = TypeAdapter(Decision)


def export_decision_json_schemas() -> dict[str, dict[str, Any]]:
    """Export JSON Schemas for the discriminated union and every decision variant."""
    variants: dict[str, type[StrictModel]] = {
        "propose_tool": ProposeToolDecision,
        "ask_user": AskUserDecision,
        "sleep_until": SleepUntilDecision,
        "reconcile": ReconcileDecision,
        "complete": CompleteDecision,
        "fail": FailDecision,
    }
    schemas: dict[str, dict[str, Any]] = {"decision_union": DECISION_ADAPTER.json_schema()}
    for name, model_cls in variants.items():
        schemas[name] = model_cls.model_json_schema()
    return schemas


class BudgetConfig(StrictModel):
    max_steps_per_wake: int = Field(default=12, ge=1, le=200)
    max_active_seconds: int = Field(default=120, ge=1, le=86400)
    max_identical_transient_retries: int = Field(default=2, ge=0, le=10)
    max_output_tokens_per_call: int = Field(default=1024, ge=64, le=16384)
    daily_tenant_spend_usd: Decimal = Field(default=Decimal("10.00"), ge=Decimal("0"))
    max_concurrent_jobs: int = Field(default=10, ge=1, le=1000)


class BudgetUsage(StrictModel):
    steps_taken: int = Field(default=0, ge=0)
    active_seconds_elapsed: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    reserved_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    actual_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    unknown_charge_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    consecutive_identical_failures: int = Field(default=0, ge=0)


class VersionPins(StrictModel):
    model_version: str = Field(default="fixture-deterministic-v1")
    prompt_version: str = Field(default="decision-v1")
    tool_version: str = Field(default="tools-v1")
    policy_version: str = Field(default="policy-v1")


class CheckpointV1(StrictModel):
    """Legacy v1 checkpoint retained for upward migration testing."""

    schema_version: Literal[1] = 1
    objective: str
    constraints: list[str] = Field(default_factory=list)
    completed_steps: list[str] = Field(default_factory=list)
    open_commitments: list[str] = Field(default_factory=list)
    next_step: str
    blockers: list[str] = Field(default_factory=list)
    entity_refs: dict[str, str] = Field(default_factory=dict)
    last_processed_seq: int = Field(default=0, ge=0)
    budget_steps_used: int = Field(default=0, ge=0)
    model_version: str = "fixture-deterministic-v1"


class Checkpoint(StrictModel):
    """Current v2 durable checkpoint persisted in PostgreSQL."""

    schema_version: Literal[2] = 2
    objective: str
    constraints: list[str] = Field(default_factory=list)
    completed_steps: list[str] = Field(default_factory=list)
    open_commitments: list[str] = Field(default_factory=list)
    next_step: str
    blockers: list[str] = Field(default_factory=list)
    unresolved_questions: list[str] = Field(default_factory=list)
    failed_approaches: list[str] = Field(default_factory=list)
    deadlines: list[str] = Field(default_factory=list)
    entity_refs: dict[str, str] = Field(default_factory=dict)
    evidence_refs: list[str] = Field(default_factory=list)
    last_processed_seq: int = Field(default=0, ge=0)
    budget_config: BudgetConfig = Field(default_factory=BudgetConfig)
    budget_usage: BudgetUsage = Field(default_factory=BudgetUsage)
    versions: VersionPins = Field(default_factory=VersionPins)
    wake_condition: str | None = None


def migrate_checkpoint(raw: dict[str, Any]) -> Checkpoint:
    """Upgrade legacy checkpoint payloads to the current Checkpoint v2 schema."""
    version = raw.get("schema_version", 1)
    if version == 2:
        return Checkpoint.model_validate(raw)
    if version == 1:
        v1 = CheckpointV1.model_validate(raw)
        return Checkpoint(
            schema_version=2,
            objective=v1.objective,
            constraints=list(v1.constraints),
            completed_steps=list(v1.completed_steps),
            open_commitments=list(v1.open_commitments),
            next_step=v1.next_step,
            blockers=list(v1.blockers),
            entity_refs=dict(v1.entity_refs),
            last_processed_seq=v1.last_processed_seq,
            budget_usage=BudgetUsage(steps_taken=v1.budget_steps_used),
            versions=VersionPins(model_version=v1.model_version),
        )
    raise ValueError(f"Unsupported checkpoint schema_version: {version!r}")


class Principal(StrictModel):
    tenant_id: str = Field(min_length=1)
    principal_id: str = Field(min_length=1)
    roles: tuple[str, ...] = ("operator",)
    scopes: tuple[str, ...] = (
        "jobs:write",
        "jobs:read",
        "approvals:read",
        "approvals:decide",
        "memory:read",
        "memory:write",
        "memory:delete",
        "schedules:write",
    )


class JobRecord(StrictModel):
    job_id: str
    tenant_id: str
    thread_id: str
    workflow_id: str
    temporal_run_id: str | None = None
    status: JobStatus
    revision: int = Field(ge=0)
    objective: str
    wake_condition: str | None = None
    parent_job_id: str | None = None
    effect_reuse_policy: Literal["none", "reuse_confirmed"] = "reuse_confirmed"
    decision_route: DecisionRoute | None = None
    route_revision: int = Field(default=0, ge=0)
    created_at: datetime
    updated_at: datetime


class ApprovalRecord(StrictModel):
    approval_id: str
    tenant_id: str
    job_id: str
    operation_id: str
    tool_name: str
    destination: str
    payload_digest: str
    redacted_preview: str
    rationale: str
    decline_consequences: str
    policy_version: str
    status: ApprovalStatus
    reviewer_id: str | None = None
    decision_note: str | None = None
    expires_at: datetime
    created_at: datetime
    decided_at: datetime | None = None


class OperationRecord(StrictModel):
    operation_id: str
    tenant_id: str
    job_id: str
    intent: str
    tool_name: str
    tool_version: str
    destination: str
    args_digest: str
    draft_artifact_id: str | None = None
    provider_idempotency_key: str | None = None
    provider_receipt_id: str | None = None
    fencing_token: int = Field(default=1, ge=1)
    status: OperationStatus
    error_message: str | None = None
    created_at: datetime
    updated_at: datetime


class MemoryRecord(StrictModel):
    memory_id: str
    tenant_id: str
    thread_id: str | None = None
    kind: MemoryKind
    owner_principal_id: str
    scope: Literal["private", "tenant"] = "tenant"
    content: str
    source_event_id: str
    confidence: Decimal = Field(ge=Decimal("0"), le=Decimal("1"))
    corroborated: bool = False
    valid_from: datetime
    valid_until: datetime | None = None
    expires_at: datetime | None = None
    superseded_by: str | None = None
    executable: Literal[False] = False
    created_at: datetime


class ExperimentRunRecord(StrictModel):
    run_id: str = Field(min_length=1)
    model_name: str = Field(min_length=1)
    role: Literal["baseline", "candidate"]
    dataset_revision: str = Field(min_length=1)
    macro_f1: Decimal | None = None
    artifact_digest: str = Field(min_length=1)
    recorded_at: datetime

    @field_validator("macro_f1", mode="before")
    @classmethod
    def _coerce_decimal(cls, value: Any) -> Decimal | None:
        if value is None:
            return None
        if isinstance(value, float):
            raise ValueError("macro_f1 must be provided as Decimal or string, never binary float")
        return Decimal(str(value))

    @field_validator("recorded_at")
    @classmethod
    def _validate_tz(cls, value: datetime) -> datetime:
        return _ensure_utc(value)


class ExperimentComparisonResult(StrictModel):
    comparable: bool
    should_report: bool
    baseline_run_id: str | None = None
    candidate_run_id: str | None = None
    dataset_revision: str | None = None
    baseline_macro_f1: Decimal | None = None
    candidate_macro_f1: Decimal | None = None
    macro_f1_drop: Decimal | None = None
    threshold: Decimal
    artifact_digests: dict[str, str] = Field(default_factory=dict)
    reason: str
    error_code: str | None = None
