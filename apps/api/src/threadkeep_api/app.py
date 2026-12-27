"""Versioned FastAPI application for Threadkeep ingress, SSE timelines, approvals, and memory."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Response, status
from fastapi.middleware.cors import CORSMiddleware
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel, ConfigDict, Field
from sse_starlette.sse import EventSourceResponse

from threadkeep_adapters.artifacts import LocalArtifactStore
from threadkeep_adapters.auth import Authenticator, AuthError
from threadkeep_adapters.config import ThreadkeepSettings
from threadkeep_adapters.db import Database
from threadkeep_adapters.model import (
    PydanticAIGeminiModelAdapter,
    PydanticAIMistralModelAdapter,
)
from threadkeep_adapters.providers import MockIdempotentInboxProvider
from threadkeep_adapters.repositories import (
    ApprovalConflictError,
    IdempotencyConflictError,
    ThreadkeepRepository,
)
from threadkeep_adapters.telemetry import JOBS_SUBMITTED, configure_telemetry
from threadkeep_core.ids import new_id
from threadkeep_core.models import (
    ApprovalStatus,
    MemoryKind,
    MemoryRecord,
    OperationStatus,
    Principal,
)


class StrictRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SubmitJobRequest(StrictRequest):
    thread_id: str = Field(min_length=1, max_length=128)
    objective: str = Field(min_length=1, max_length=2000)
    input_payload: dict[str, Any] = Field(default_factory=dict)


class UserInputRequest(StrictRequest):
    message: str = Field(min_length=1, max_length=4000)
    data: dict[str, Any] = Field(default_factory=dict)


class DecideApprovalRequest(StrictRequest):
    decision: ApprovalStatus
    expected_payload_digest: str | None = None
    note: str | None = Field(default=None, max_length=1000)


class CreateScheduleRequest(StrictRequest):
    thread_id: str = Field(min_length=1, max_length=128)
    cron_expression: str = Field(min_length=5, max_length=128)
    timezone: str = Field(default="UTC", min_length=1, max_length=64)
    overlap_policy: str = Field(default="skip")
    catchup_window_seconds: int = Field(default=3600, ge=0, le=604800)
    objective: str = Field(min_length=1, max_length=2000)


class CreateMemoryRequest(StrictRequest):
    thread_id: str | None = None
    kind: MemoryKind = MemoryKind.SEMANTIC
    scope: str = Field(default="tenant")
    content: str = Field(min_length=1, max_length=4000)
    source_event_id: str = Field(default="manual")
    confidence: Decimal = Field(default=Decimal("1.000"), ge=Decimal("0"), le=Decimal("1"))
    corroborated: bool = True


class ReconcileOperationRequest(StrictRequest):
    status: OperationStatus
    provider_receipt_id: str | None = None
    note: str = Field(min_length=1, max_length=1000)


class AppContainer:
    def __init__(self, settings: ThreadkeepSettings) -> None:
        self.settings = settings
        self.db = Database(settings.database_url)
        self.repo = ThreadkeepRepository(self.db)
        self.auth = Authenticator(settings)
        self.artifacts = LocalArtifactStore(settings.artifact_dir, settings.artifact_signing_secret)
        self.inbox = MockIdempotentInboxProvider(self.db)

    async def close(self) -> None:
        await self.db.close()


def create_app(settings: ThreadkeepSettings | None = None) -> FastAPI:
    cfg = settings or ThreadkeepSettings.from_env()
    configure_telemetry("threadkeep-api", cfg)
    container = AppContainer(cfg)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        await container.close()

    app = FastAPI(
        title="Threadkeep API",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.state.container = container

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:1420",
            "http://127.0.0.1:1420",
            "tauri://localhost",
            "http://tauri.localhost",
            "https://tauri.localhost",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    if cfg.otel_enabled:
        FastAPIInstrumentor.instrument_app(app)

    def get_principal(authorization: str | None = Header(default=None)) -> Principal:
        try:
            return container.auth.verify_bearer_token(authorization)
        except AuthError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={"error_code": "UNAUTHORIZED", "message": str(exc)},
            ) from exc

    def require_scope(scope: str) -> Any:
        def _dep(principal: Principal = Depends(get_principal)) -> Principal:
            if scope not in principal.scopes:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail={"error_code": "FORBIDDEN", "message": f"Missing scope '{scope}'"},
                )
            return principal

        return _dep

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok", "env": cfg.env}

    @app.get("/v1/runtime/info")
    async def runtime_info() -> dict[str, Any]:
        active_model = cfg.model_name
        if cfg.model_provider == "mistral":
            active_model = cfg.mistral_model
        elif cfg.model_provider == "gemini":
            active_model = cfg.gemini_model
        return {
            "env": cfg.env,
            "auth_mode": cfg.auth_mode,
            "model_provider": cfg.model_provider,
            "model_name": active_model,
            "mistral_configured": bool(cfg.mistral_api_key),
            "mistral_model": cfg.mistral_model,
            "gemini_configured": bool(cfg.gemini_api_key),
            "gemini_model": cfg.gemini_model,
            "gemini_thinking_level": cfg.gemini_thinking_level,
            "writes_disabled": cfg.writes_disabled,
            "allowed_destinations": sorted(cfg.allowed_destinations),
        }

    @app.post("/v1/runtime/probe-model")
    async def probe_model(
        provider: str | None = Query(default=None),
        model: str | None = Query(default=None),
        _: Principal = Depends(require_scope("jobs:read")),
    ) -> dict[str, Any]:
        target_provider = (
            provider
            or (cfg.model_provider if cfg.model_provider in {"mistral", "gemini"} else None)
            or ("mistral" if cfg.mistral_api_key else "gemini")
        )

        if target_provider == "mistral":
            target_model = model or cfg.mistral_model
            if not cfg.mistral_api_key:
                return {
                    "ok": False,
                    "provider": "mistral",
                    "model": target_model,
                    "detail": "MISTRAL_API_KEY / MISTRAL_API is not configured in .env",
                }
            m_adapter = PydanticAIMistralModelAdapter(
                api_key=cfg.mistral_api_key,
                model_name=target_model,
                base_url=cfg.mistral_base_url,
            )
            ok, detail = await m_adapter.probe_structured_output()
            return {"ok": ok, "provider": "mistral", "model": target_model, "detail": detail}

        target_model = model or cfg.gemini_model
        if not cfg.gemini_api_key:
            return {
                "ok": False,
                "provider": "gemini",
                "model": target_model,
                "detail": "GEMINI_API_KEY is not configured in .env",
            }
        g_adapter = PydanticAIGeminiModelAdapter(
            api_key=cfg.gemini_api_key,
            model_name=target_model,
            thinking_level=cfg.gemini_thinking_level,
        )
        ok, detail = await g_adapter.probe_structured_output()
        return {
            "ok": ok,
            "provider": "gemini",
            "model": target_model,
            "thinking_level": cfg.gemini_thinking_level,
            "detail": detail,
        }

    @app.post("/v1/dev/token")
    async def dev_token(
        tenant_id: str = Query(default="local-desktop"),
        principal_id: str = Query(default="research-engineer"),
    ) -> dict[str, str]:
        if cfg.auth_mode != "local_dev" or cfg.env.lower() in {"production", "prod", "staging"}:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"error_code": "FORBIDDEN", "message": "Dev token endpoint disabled."},
            )
        token = container.auth.mint_local_dev_token(
            Principal(
                tenant_id=tenant_id,
                principal_id=principal_id,
                roles=("admin", "operator"),
            )
        )
        return {"token": token, "tenant_id": tenant_id, "principal_id": principal_id}

    @app.get("/v1/jobs")
    async def list_jobs(
        limit: int = Query(default=50, ge=1, le=200),
        principal: Principal = Depends(require_scope("jobs:read")),
    ) -> dict[str, Any]:
        jobs = await container.repo.list_jobs(tenant_id=principal.tenant_id, limit=limit)
        return {"items": [j.model_dump(mode="json") for j in jobs], "count": len(jobs)}

    @app.get("/v1/approvals")
    async def list_approvals(
        status_filter: str | None = Query(default=None, alias="status"),
        limit: int = Query(default=50, ge=1, le=200),
        principal: Principal = Depends(require_scope("approvals:read")),
    ) -> dict[str, Any]:
        apprs = await container.repo.list_approvals(
            tenant_id=principal.tenant_id, status_filter=status_filter, limit=limit
        )
        return {"items": [a.model_dump(mode="json") for a in apprs], "count": len(apprs)}

    @app.get("/metrics")
    async def metrics() -> Response:
        return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)

    @app.post("/v1/jobs", status_code=status.HTTP_202_ACCEPTED)
    async def submit_job(
        body: SubmitJobRequest,
        idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=1),
        principal: Principal = Depends(require_scope("jobs:write")),
    ) -> dict[str, Any]:
        try:
            res = await container.repo.submit_job_ingress(
                tenant_id=principal.tenant_id,
                principal_id=principal.principal_id,
                thread_id=body.thread_id,
                objective=body.objective,
                idempotency_key=idempotency_key,
                input_payload=body.input_payload,
            )
        except IdempotencyConflictError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"error_code": "IDEMPOTENCY_CONFLICT", "message": str(exc)},
            ) from exc

        JOBS_SUBMITTED.labels(status="replayed" if res.replayed else "accepted").inc()
        return {
            "tenant_id": res.tenant_id,
            "thread_id": res.thread_id,
            "job_id": res.job_id,
            "workflow_id": res.workflow_id,
            "event_id": res.event_id,
            "thread_seq": res.thread_seq,
            "replayed": res.replayed,
        }

    @app.get("/v1/jobs/{job_id}")
    async def get_job(
        job_id: str,
        principal: Principal = Depends(require_scope("jobs:read")),
    ) -> dict[str, Any]:
        job = await container.repo.get_job(tenant_id=principal.tenant_id, job_id=job_id)
        if job is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"error_code": "JOB_NOT_FOUND", "message": f"Job {job_id} not found."},
            )
        cp = await container.repo.get_latest_checkpoint(
            tenant_id=principal.tenant_id, job_id=job_id
        )
        ops = await container.repo.list_operations_for_job(
            tenant_id=principal.tenant_id, job_id=job_id
        )
        apprs = await container.repo.list_approvals_for_job(
            tenant_id=principal.tenant_id, job_id=job_id
        )
        timeline = await container.repo.list_timeline(tenant_id=principal.tenant_id, job_id=job_id)
        return {
            "job": job.model_dump(mode="json"),
            "checkpoint": cp.model_dump(mode="json") if cp else None,
            "operations": [o.model_dump(mode="json") for o in ops],
            "approvals": [a.model_dump(mode="json") for a in apprs],
            "timeline": timeline,
        }

    @app.get("/v1/jobs/{job_id}/events")
    async def stream_job_events(
        job_id: str,
        last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
        once: bool = Query(default=False),
        principal: Principal = Depends(require_scope("jobs:read")),
    ) -> EventSourceResponse:
        job = await container.repo.get_job(tenant_id=principal.tenant_id, job_id=job_id)
        if job is None:
            raise HTTPException(status_code=404, detail={"error_code": "JOB_NOT_FOUND"})

        cursor = int(last_event_id) if last_event_id and last_event_id.isdigit() else 0

        async def event_gen() -> AsyncIterator[dict[str, str]]:
            nonlocal cursor
            while True:
                events = await container.repo.list_timeline(
                    tenant_id=principal.tenant_id, job_id=job_id, after_seq=cursor
                )
                for ev in events:
                    cursor = int(ev["seq"])
                    yield {
                        "id": str(cursor),
                        "event": str(ev["event_type"]),
                        "data": json.dumps(ev),
                    }
                if once:
                    break
                cur_job = await container.repo.get_job(tenant_id=principal.tenant_id, job_id=job_id)
                if cur_job is None or cur_job.status.value in {"completed", "failed", "cancelled"}:
                    break
                await asyncio.sleep(0.5)

        return EventSourceResponse(event_gen())

    @app.post("/v1/jobs/{job_id}/input", status_code=status.HTTP_202_ACCEPTED)
    async def send_job_input(
        job_id: str,
        body: UserInputRequest,
        idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=1),
        principal: Principal = Depends(require_scope("jobs:write")),
    ) -> dict[str, Any]:
        job = await container.repo.get_job(tenant_id=principal.tenant_id, job_id=job_id)
        if job is None:
            raise HTTPException(status_code=404, detail={"error_code": "JOB_NOT_FOUND"})
        try:
            res = await container.repo.enqueue_thread_event(
                tenant_id=principal.tenant_id,
                thread_id=job.thread_id,
                job_id=job_id,
                event_type="user_input",
                idempotency_key=idempotency_key,
                payload={
                    "message": body.message,
                    "data": body.data,
                    "principal_id": principal.principal_id,
                },
            )
        except IdempotencyConflictError as exc:
            raise HTTPException(
                status_code=409, detail={"error_code": "IDEMPOTENCY_CONFLICT", "message": str(exc)}
            ) from exc
        return {"event_id": res.event_id, "thread_seq": res.thread_seq, "replayed": res.replayed}

    @app.post("/v1/jobs/{job_id}/cancel", status_code=status.HTTP_202_ACCEPTED)
    async def cancel_job(
        job_id: str,
        idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=1),
        principal: Principal = Depends(require_scope("jobs:write")),
    ) -> dict[str, Any]:
        job = await container.repo.get_job(tenant_id=principal.tenant_id, job_id=job_id)
        if job is None:
            raise HTTPException(status_code=404, detail={"error_code": "JOB_NOT_FOUND"})
        res = await container.repo.enqueue_thread_event(
            tenant_id=principal.tenant_id,
            thread_id=job.thread_id,
            job_id=job_id,
            event_type="job_cancelled",
            idempotency_key=idempotency_key,
            payload={"cancelled_by": principal.principal_id},
        )
        return {
            "event_id": res.event_id,
            "thread_seq": res.thread_seq,
            "status": "cancel_requested",
        }

    @app.get("/v1/approvals/{approval_id}")
    async def get_approval(
        approval_id: str,
        principal: Principal = Depends(require_scope("approvals:read")),
    ) -> dict[str, Any]:
        appr = await container.repo.get_approval(
            tenant_id=principal.tenant_id, approval_id=approval_id
        )
        if appr is None:
            raise HTTPException(status_code=404, detail={"error_code": "APPROVAL_NOT_FOUND"})
        return appr.model_dump(mode="json")

    @app.post("/v1/approvals/{approval_id}/decide")
    async def decide_approval(
        approval_id: str,
        body: DecideApprovalRequest,
        principal: Principal = Depends(require_scope("approvals:decide")),
    ) -> dict[str, Any]:
        try:
            appr = await container.repo.decide_approval(
                tenant_id=principal.tenant_id,
                approval_id=approval_id,
                reviewer_id=principal.principal_id,
                decision=body.decision,
                expected_payload_digest=body.expected_payload_digest,
                note=body.note,
            )
        except ApprovalConflictError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"error_code": "APPROVAL_CONFLICT", "message": str(exc)},
            ) from exc
        return appr.model_dump(mode="json")

    @app.post("/v1/schedules", status_code=status.HTTP_201_CREATED)
    async def create_schedule(
        body: CreateScheduleRequest,
        principal: Principal = Depends(require_scope("schedules:write")),
    ) -> dict[str, Any]:
        await container.repo.ensure_tenant(principal.tenant_id)
        return await container.repo.create_schedule(
            tenant_id=principal.tenant_id,
            schedule_id=new_id("sched"),
            thread_id=body.thread_id,
            cron_expression=body.cron_expression,
            timezone=body.timezone,
            overlap_policy=body.overlap_policy,
            catchup_window_seconds=body.catchup_window_seconds,
            objective=body.objective,
        )

    @app.post("/v1/memory", status_code=status.HTTP_201_CREATED)
    async def create_memory(
        body: CreateMemoryRequest,
        principal: Principal = Depends(require_scope("memory:read")),
    ) -> dict[str, Any]:
        await container.repo.ensure_tenant(principal.tenant_id)
        rec = MemoryRecord(
            memory_id=new_id("mem"),
            tenant_id=principal.tenant_id,
            thread_id=body.thread_id,
            kind=body.kind,
            owner_principal_id=principal.principal_id,
            scope=body.scope,
            content=body.content,
            source_event_id=body.source_event_id,
            confidence=body.confidence,
            corroborated=body.corroborated,
            valid_from=datetime.now(UTC),
            created_at=datetime.now(UTC),
        )
        await container.repo.add_memory(rec)
        return rec.model_dump(mode="json")

    @app.get("/v1/memory")
    async def search_memory(
        q: str = Query(..., min_length=1),
        limit: int = Query(default=10, ge=1, le=50),
        principal: Principal = Depends(require_scope("memory:read")),
    ) -> dict[str, Any]:
        items = await container.repo.search_memories(
            tenant_id=principal.tenant_id,
            principal_id=principal.principal_id,
            query=q,
            limit=limit,
            use_vector_rrf=cfg.enable_pgvector,
        )
        return {"items": [m.model_dump(mode="json") for m in items]}

    @app.delete("/v1/memory/{memory_id}")
    async def delete_memory(
        memory_id: str,
        principal: Principal = Depends(require_scope("memory:delete")),
    ) -> dict[str, Any]:
        deleted = await container.repo.delete_memory(
            tenant_id=principal.tenant_id,
            memory_id=memory_id,
            principal_id=principal.principal_id,
        )
        if not deleted:
            raise HTTPException(status_code=404, detail={"error_code": "MEMORY_NOT_FOUND"})
        return {"deleted": True, "memory_id": memory_id}

    @app.post("/v1/operations/{operation_id}/reconcile")
    async def reconcile_operation(
        operation_id: str,
        body: ReconcileOperationRequest,
        principal: Principal = Depends(require_scope("approvals:decide")),
    ) -> dict[str, Any]:
        if "admin" not in principal.roles and "reconciler" not in principal.roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "error_code": "FORBIDDEN",
                    "message": "Restricted to admin/reconciler roles.",
                },
            )
        op = await container.repo.get_operation(
            tenant_id=principal.tenant_id, operation_id=operation_id
        )
        if op is None:
            raise HTTPException(status_code=404, detail={"error_code": "OPERATION_NOT_FOUND"})
        updated = await container.repo.record_operation_outcome(
            tenant_id=principal.tenant_id,
            operation_id=operation_id,
            fencing_token=op.fencing_token,
            status=body.status,
            provider_receipt_id=body.provider_receipt_id,
            error_message=body.note if body.status != OperationStatus.CONFIRMED else None,
        )
        return updated.model_dump(mode="json")

    @app.post("/v1/outbox/{outbox_id}/redeliver")
    async def redeliver_outbox(
        outbox_id: int,
        principal: Principal = Depends(require_scope("jobs:write")),
    ) -> dict[str, Any]:
        ok = await container.repo.redeliver_quarantined_outbox(
            tenant_id=principal.tenant_id,
            outbox_id=outbox_id,
            principal_id=principal.principal_id,
        )
        if not ok:
            raise HTTPException(status_code=404, detail={"error_code": "OUTBOX_NOT_QUARANTINED"})
        return {"redelivered": True, "outbox_id": outbox_id}

    @app.get("/v1/mock-inbox")
    async def list_mock_inbox(
        destination: str | None = Query(default=None),
        principal: Principal = Depends(require_scope("jobs:read")),
    ) -> dict[str, Any]:
        items = await container.inbox.list_items(
            tenant_id=principal.tenant_id, destination=destination
        )
        return {"items": items, "count": len(items)}

    return app
