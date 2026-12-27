"""Versioned FastAPI application for Threadkeep ingress, push SSE timelines, approvals, and memory."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal

import psycopg
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Response, status
from fastapi.middleware.cors import CORSMiddleware
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel, ConfigDict, Field
from sse_starlette.sse import EventSourceResponse
from temporalio.client import (
    Client as TemporalClient,
)
from temporalio.client import (
    Schedule,
    ScheduleActionStartWorkflow,
    ScheduleSpec,
)

from threadkeep_adapters.alignment import RecallEvaluation
from threadkeep_adapters.artifacts import LocalArtifactStore
from threadkeep_adapters.auth import Authenticator, AuthError
from threadkeep_adapters.chat_model import chat_models
from threadkeep_adapters.config import ThreadkeepSettings
from threadkeep_adapters.conversations import ConversationStore
from threadkeep_adapters.db import Database, to_psycopg_dsn
from threadkeep_adapters.providers import MockIdempotentInboxProvider
from threadkeep_adapters.recall import MemoryRecall
from threadkeep_adapters.repositories import (
    ApprovalConflictError,
    IdempotencyConflictError,
    ReconciliationConflictError,
    ThreadkeepRepository,
)
from threadkeep_adapters.telemetry import (
    APPROVAL_BACKLOG,
    JOBS_SUBMITTED,
    OUTBOX_LAG_SECONDS,
    configure_telemetry,
)
from threadkeep_api.chat import install_chat
from threadkeep_api.routes import authorize_route, install_routes
from threadkeep_core.ids import new_id, workflow_id_for_thread
from threadkeep_core.models import (
    ApprovalStatus,
    MemoryKind,
    MemoryRecord,
    OperationStatus,
    Principal,
)
from threadkeep_core.routing import DecisionChoice
from threadkeep_runtime.memory import Preference


class StrictRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SubmitJobRequest(StrictRequest):
    thread_id: str = Field(min_length=1, max_length=128, pattern=r"^[^:]+$")
    objective: str = Field(min_length=1, max_length=2000)
    input_payload: dict[str, Any] = Field(default_factory=dict)
    decision_route: DecisionChoice | None = None


class RetryJobRequest(StrictRequest):
    decision_route: DecisionChoice | None = None
    effect_reuse_policy: Literal["reuse_confirmed", "none"] = "reuse_confirmed"


class UserInputRequest(StrictRequest):
    message: str = Field(min_length=1, max_length=4000)
    data: dict[str, Any] = Field(default_factory=dict)


class DecideApprovalRequest(StrictRequest):
    decision: Literal[ApprovalStatus.APPROVED, ApprovalStatus.DENIED]
    expected_payload_digest: str | None = None
    note: str | None = Field(default=None, max_length=1000)


class CreateScheduleRequest(StrictRequest):
    thread_id: str = Field(min_length=1, max_length=128, pattern=r"^[^:]+$")
    cron_expression: str = Field(min_length=5, max_length=128)
    timezone: str = Field(default="UTC", min_length=1, max_length=64)
    overlap_policy: str = Field(default="skip")
    catchup_window_seconds: int = Field(default=3600, ge=0, le=604800)
    objective: str = Field(min_length=1, max_length=2000)


class MemoryQuery(StrictRequest):
    q: str = Field(default="", max_length=512, pattern=r"^[^\x00]*$")
    limit: int = Field(default=10, ge=1, le=50)


class SetPreference(StrictRequest):
    preference: Preference


class CreateMemoryRequest(StrictRequest):
    thread_id: str | None = None
    kind: MemoryKind = MemoryKind.SEMANTIC
    scope: Literal["private", "tenant"] = "private"
    content: str = Field(min_length=1, max_length=4000)
    source_event_id: str = Field(default="manual")
    confidence: Decimal = Field(default=Decimal("1.000"), ge=Decimal("0"), le=Decimal("1"))
    corroborated: bool = True


class ReconcileOperationRequest(StrictRequest):
    status: OperationStatus
    provider_receipt_id: str | None = None
    note: str = Field(min_length=1, max_length=1000)


class TimelineBroadcaster:
    """Single-connection PostgreSQL LISTEN/NOTIFY fan-out hub for zero-poll SSE streams."""

    def __init__(self, database_url: str) -> None:
        self._dsn = to_psycopg_dsn(database_url)
        self._subscribers: dict[str, set[asyncio.Event]] = {}
        self._stop = asyncio.Event()
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        if self._task is None:
            self._stop.clear()
            self._task = asyncio.create_task(self._listen_loop())

    async def stop(self) -> None:
        self._stop.set()
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    def subscribe(self, job_id: str) -> asyncio.Event:
        ev = asyncio.Event()
        self._subscribers.setdefault(job_id, set()).add(ev)
        return ev

    def unsubscribe(self, job_id: str, ev: asyncio.Event) -> None:
        subs = self._subscribers.get(job_id)
        if subs is not None:
            subs.discard(ev)
            if not subs:
                self._subscribers.pop(job_id, None)

    def notify(self, job_id: str) -> None:
        for ev in list(self._subscribers.get(job_id, ())):
            ev.set()

    async def _listen_loop(self) -> None:
        while not self._stop.is_set():
            conn: psycopg.AsyncConnection[Any] | None = None
            try:
                conn = await psycopg.AsyncConnection.connect(self._dsn, autocommit=True)
                await conn.execute("LISTEN threadkeep_timeline")
                # Wake active subscribers after reconnect so nothing committed during drop is missed
                for jid in list(self._subscribers.keys()):
                    self.notify(jid)
                while not self._stop.is_set():
                    gen = conn.notifies(timeout=1.0)
                    async for note in gen:
                        self.notify(note.payload)
                        if self._stop.is_set():
                            break
            except asyncio.CancelledError:
                raise
            except Exception:
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self._stop.wait(), timeout=1.0)
            finally:
                if conn is not None:
                    with contextlib.suppress(Exception):
                        await conn.close()


class AppContainer:
    def __init__(self, settings: ThreadkeepSettings) -> None:
        self.settings = settings
        self.db = Database(settings.database_url)
        self.repo = ThreadkeepRepository(self.db)
        self.recall = MemoryRecall(self.repo, settings)
        self.auth = Authenticator(settings)
        self.artifacts = LocalArtifactStore(settings.artifact_dir, settings.artifact_signing_secret)
        self.inbox = MockIdempotentInboxProvider(self.db)
        self.broadcaster = TimelineBroadcaster(settings.database_url)

    async def close(self) -> None:
        await self.broadcaster.stop()
        await self.recall.close()
        await self.db.close()


def _routing_tiers(cfg: ThreadkeepSettings) -> dict[str, Any]:
    if cfg.model_provider == "mistral":
        return {
            "tier0_fast_path": cfg.enable_deterministic_fast_path,
            "tier1_model": cfg.mistral_nano_model,
            "tier2_escalation_model": cfg.mistral_flash_model,
        }
    if cfg.model_provider == "gemini":
        return {
            "tier0_fast_path": cfg.enable_deterministic_fast_path,
            "tier1_model": f"{cfg.gemini_model} (thinking={cfg.gemini_thinking_level})",
            "tier2_escalation_model": f"{cfg.gemini_model} (thinking=medium)",
        }
    return {
        "tier0_fast_path": cfg.enable_deterministic_fast_path,
        "tier1_model": cfg.model_name
        if cfg.model_provider == "openai_compatible"
        else "fixture-deterministic-v1",
        "tier2_escalation_model": None,
    }


def create_app(settings: ThreadkeepSettings | None = None) -> FastAPI:
    cfg = settings or ThreadkeepSettings.from_env()
    configure_telemetry("threadkeep-api", cfg)
    container = AppContainer(cfg)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        container.broadcaster.start()
        try:
            yield
        finally:
            await container.close()

    app = FastAPI(
        title="Threadkeep API",
        version="0.2.0",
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
        expose_headers=["X-Content-SHA256", "ETag"],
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

    install_routes(app, cfg, container.repo, require_scope)
    install_chat(
        app,
        cfg,
        ConversationStore(container.db),
        container.repo,
        container.broadcaster,
        require_scope,
    )

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok", "env": cfg.env}

    @app.get("/readyz")
    async def readyz(response: Response) -> dict[str, Any]:
        db_ok = await container.db.ping()
        if not db_ok:
            response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
            return {"status": "not_ready", "database": "unreachable"}
        return {"status": "ready", "database": "ok", "env": cfg.env}

    @app.get("/v1/runtime/info")
    async def runtime_info() -> dict[str, Any]:
        active_model = {
            "mistral": cfg.mistral_nano_model,
            "gemini": cfg.gemini_model,
            "openai_compatible": cfg.model_name,
        }.get(cfg.model_provider, "fixture-deterministic-v1")
        return {
            "env": cfg.env,
            "auth_mode": cfg.auth_mode,
            "model_provider": cfg.model_provider,
            "model_name": active_model,
            "routing_tiers": _routing_tiers(cfg),
            "mistral_configured": bool(cfg.mistral_api_key),
            "mistral_nano_model": cfg.mistral_nano_model,
            "mistral_flash_model": cfg.mistral_flash_model,
            "mistral_model": cfg.mistral_model,
            "gemini_configured": bool(cfg.gemini_api_key),
            "gemini_model": cfg.gemini_model,
            "gemini_thinking_level": cfg.gemini_thinking_level,
            "writes_disabled": cfg.writes_disabled,
            "allowed_destinations": sorted(cfg.allowed_destinations),
        }

    @app.post("/v1/runtime/probe-model")
    async def probe_model(
        provider: Literal["mistral", "gemini", "openai_compatible"] | None = Query(default=None),
        model: str | None = Query(default=None),
        user: Principal = Depends(require_scope("chat:live")),
    ) -> dict[str, Any]:
        option = next(
            (
                m
                for m in chat_models(cfg).values()
                if m.live
                and (not provider or m.provider == provider)
                and (not model or m.name == model)
            ),
            None,
        )
        if not option:
            raise HTTPException(
                422, "Enable live chat and configure the selected model on the API and worker."
            )
        await container.repo.ensure_tenant(user.tenant_id)
        probe_id = new_id("probe")
        try:
            async with asyncio.timeout(50):
                temporal = await TemporalClient.connect(
                    cfg.temporal_target, namespace=cfg.temporal_namespace
                )
                result = await temporal.execute_workflow(
                    "ModelProbe",
                    {
                        "tenant_id": user.tenant_id,
                        "provider": option.provider,
                        "name": option.name,
                        "probe_id": probe_id,
                        "model_queue": cfg.model_task_queue,
                    },
                    id=probe_id,
                    task_queue=cfg.workflow_task_queue,
                    execution_timeout=timedelta(seconds=45),
                )
        except Exception as exc:
            raise HTTPException(
                503, "Model check did not finish. Verify worker availability and usage."
            ) from exc
        return {"provider": option.provider, "model": option.name, **result}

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
                scopes=(
                    *Principal(tenant_id=tenant_id, principal_id=principal_id).scopes,
                    "chat:live",
                    "jobs:live",
                ),
            )
        )
        return {"token": token, "tenant_id": tenant_id, "principal_id": principal_id}

    @app.get("/metrics")
    async def metrics() -> Response:
        with contextlib.suppress(Exception):
            snap = await container.repo.get_runtime_metrics_snapshot()
            OUTBOX_LAG_SECONDS.set(snap["outbox_lag_seconds"])
            APPROVAL_BACKLOG.set(snap["pending_approvals"])
        return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)

    @app.get("/v1/budgets/summary")
    async def budget_summary(
        principal: Principal = Depends(require_scope("jobs:read")),
    ) -> dict[str, Any]:
        return await container.repo.get_budget_summary(tenant_id=principal.tenant_id)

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

    @app.post("/v1/jobs", status_code=status.HTTP_202_ACCEPTED)
    async def submit_job(
        body: SubmitJobRequest,
        idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=1),
        principal: Principal = Depends(require_scope("jobs:write")),
    ) -> dict[str, Any]:
        if body.thread_id.startswith("chat_"):
            raise HTTPException(422, "The chat_ prefix is reserved for conversations.")
        try:
            res = await container.repo.submit_job_ingress(
                tenant_id=principal.tenant_id,
                principal_id=principal.principal_id,
                thread_id=body.thread_id,
                objective=body.objective,
                idempotency_key=idempotency_key,
                input_payload=body.input_payload,
                decision_route=authorize_route(cfg, principal, body.decision_route),
                implicit_route=body.decision_route is None,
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
        bundle = await container.repo.get_job_bundle(tenant_id=principal.tenant_id, job_id=job_id)
        if bundle is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"error_code": "JOB_NOT_FOUND", "message": f"Job {job_id} not found."},
            )
        artifact_refs: set[str] = set()
        cp = bundle.get("checkpoint")
        if isinstance(cp, dict):
            for ref in cp.get("evidence_refs", []):
                if isinstance(ref, str) and (
                    ref.startswith("comparison_") or ref.startswith("draft_")
                ):
                    artifact_refs.add(ref)
        for op in bundle.get("operations", []):
            draft_id = op.get("draft_artifact_id")
            if isinstance(draft_id, str) and draft_id:
                artifact_refs.add(draft_id)

        bundle["artifact_links"] = [
            {
                "artifact_id": aid,
                "signed_url": container.artifacts.sign_access_url(
                    tenant_id=principal.tenant_id, artifact_id=aid, expires_in_seconds=600
                ),
            }
            for aid in sorted(artifact_refs)
        ]
        return bundle

    @app.post("/v1/jobs/{job_id}/retry", status_code=status.HTTP_202_ACCEPTED)
    async def retry_job(
        job_id: str,
        body: RetryJobRequest,
        idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=1),
        principal: Principal = Depends(require_scope("jobs:write")),
    ) -> dict[str, Any]:
        parent = await container.repo.get_job(tenant_id=principal.tenant_id, job_id=job_id)
        if not parent:
            raise HTTPException(404, "Parent job not found.")
        route = authorize_route(
            cfg, principal, body.decision_route, inherited=parent.decision_route
        )
        try:
            res = await container.repo.create_retry_job(
                tenant_id=principal.tenant_id,
                principal_id=principal.principal_id,
                parent_job_id=job_id,
                idempotency_key=idempotency_key,
                effect_reuse_policy=body.effect_reuse_policy,
                decision_route=route,
                implicit_route=body.decision_route is None,
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"error_code": "RETRY_REJECTED", "message": str(exc)},
            ) from exc
        except IdempotencyConflictError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"error_code": "IDEMPOTENCY_CONFLICT", "message": str(exc)},
            ) from exc
        return {
            "parent_job_id": job_id,
            "job_id": res.job_id,
            "thread_id": res.thread_id,
            "event_id": res.event_id,
            "thread_seq": res.thread_seq,
            "effect_reuse_policy": body.effect_reuse_policy,
            "replayed": res.replayed,
        }

    @app.get("/v1/artifacts/{artifact_id}")
    async def get_signed_artifact(
        artifact_id: str,
        expires: int = Query(...),
        sig: str = Query(...),
        principal: Principal = Depends(require_scope("jobs:read")),
    ) -> Response:
        if not container.artifacts.verify_signature(
            tenant_id=principal.tenant_id,
            artifact_id=artifact_id,
            expires=expires,
            sig=sig,
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "error_code": "INVALID_SIGNATURE",
                    "message": "Artifact signature invalid or expired.",
                },
            )
        try:
            data = await container.artifacts.get_bytes(
                tenant_id=principal.tenant_id, artifact_id=artifact_id
            )
        except FileNotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"error_code": "ARTIFACT_NOT_FOUND", "message": str(exc)},
            ) from exc
        except ValueError as exc:
            raise HTTPException(409, "Stored artifact failed its integrity check.") from exc
        digest = f"sha256:{hashlib.sha256(data).hexdigest()}"
        return Response(
            content=data,
            media_type="application/json",
            headers={"X-Content-SHA256": digest, "ETag": f'"{digest}"'},
        )

    @app.get("/v1/jobs/{job_id}/events")
    async def stream_job_events(
        job_id: str,
        last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
        after_seq: int = Query(default=0, ge=0),
        once: bool = Query(default=False),
        principal: Principal = Depends(require_scope("jobs:read")),
    ) -> EventSourceResponse:
        job = await container.repo.get_job(tenant_id=principal.tenant_id, job_id=job_id)
        if job is None:
            raise HTTPException(status_code=404, detail={"error_code": "JOB_NOT_FOUND"})

        cursor = int(last_event_id) if last_event_id and last_event_id.isdigit() else after_seq

        async def event_gen() -> AsyncIterator[dict[str, str]]:
            nonlocal cursor
            wake = container.broadcaster.subscribe(job_id)
            try:
                while True:
                    wake.clear()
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
                    cur_job = await container.repo.get_job(
                        tenant_id=principal.tenant_id, job_id=job_id
                    )
                    if cur_job is None or cur_job.status.value in {
                        "completed",
                        "failed",
                        "cancelled",
                    }:
                        break
                    # Event-driven wait woken immediately by PostgreSQL LISTEN/NOTIFY (5s heartbeat)
                    with contextlib.suppress(TimeoutError):
                        await asyncio.wait_for(wake.wait(), timeout=5.0)
            finally:
                container.broadcaster.unsubscribe(job_id, wake)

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

    @app.get("/v1/schedules")
    async def list_schedules(
        limit: int = Query(default=50, ge=1, le=200),
        principal: Principal = Depends(require_scope("jobs:read")),
    ) -> dict[str, Any]:
        items = await container.repo.list_schedules(tenant_id=principal.tenant_id, limit=limit)
        return {"items": items, "count": len(items)}

    @app.post("/v1/schedules", status_code=status.HTTP_201_CREATED)
    async def create_schedule(
        body: CreateScheduleRequest,
        principal: Principal = Depends(require_scope("schedules:write")),
    ) -> dict[str, Any]:
        if body.thread_id.startswith("chat_"):
            raise HTTPException(422, "The chat_ prefix is reserved for conversations.")
        await container.repo.ensure_tenant(principal.tenant_id)
        schedule_id = new_id("sched")
        row = await container.repo.create_schedule(
            tenant_id=principal.tenant_id,
            schedule_id=schedule_id,
            thread_id=body.thread_id,
            cron_expression=body.cron_expression,
            timezone=body.timezone,
            overlap_policy=body.overlap_policy,
            catchup_window_seconds=body.catchup_window_seconds,
            objective=body.objective,
        )
        temporal_synced = False
        with contextlib.suppress(Exception):
            t_client = await TemporalClient.connect(
                cfg.temporal_target, namespace=cfg.temporal_namespace
            )
            wf_id = workflow_id_for_thread(principal.tenant_id, body.thread_id)
            await t_client.create_schedule(
                f"{principal.tenant_id}:{schedule_id}",
                Schedule(
                    action=ScheduleActionStartWorkflow(
                        "ThreadWorkflow",
                        {
                            "tenant_id": principal.tenant_id,
                            "thread_id": body.thread_id,
                            "last_processed_seq": 0,
                            "seen_event_ids": [],
                            "pending_events": [],
                            "continue_as_new_threshold": 50,
                            "max_pending_events": 100,
                            "model_task_queue": cfg.model_task_queue,
                            "privileged_tools_task_queue": cfg.privileged_tools_task_queue,
                        },
                        id=wf_id,
                        task_queue=cfg.workflow_task_queue,
                    ),
                    spec=ScheduleSpec(cron_expressions=[body.cron_expression]),
                ),
            )
            temporal_synced = True
        row["temporal_synced"] = temporal_synced
        return row

    @app.delete("/v1/schedules/{schedule_id}")
    async def delete_schedule(
        schedule_id: str,
        principal: Principal = Depends(require_scope("schedules:write")),
    ) -> dict[str, Any]:
        deleted = await container.repo.delete_schedule(
            tenant_id=principal.tenant_id, schedule_id=schedule_id
        )
        if not deleted:
            raise HTTPException(status_code=404, detail={"error_code": "SCHEDULE_NOT_FOUND"})
        with contextlib.suppress(Exception):
            t_client = await TemporalClient.connect(
                cfg.temporal_target, namespace=cfg.temporal_namespace
            )
            handle = t_client.get_schedule_handle(f"{principal.tenant_id}:{schedule_id}")
            await handle.delete()
        return {"deleted": True, "schedule_id": schedule_id}

    @app.post("/v1/memory", status_code=status.HTTP_201_CREATED)
    async def create_memory(
        body: CreateMemoryRequest,
        principal: Principal = Depends(require_scope("memory:write")),
    ) -> dict[str, Any]:
        if not body.content.strip() or "\x00" in body.content:
            raise HTTPException(422, "Enter a non-empty note.")
        await container.repo.ensure_tenant(principal.tenant_id)
        rec = MemoryRecord(
            memory_id=new_id("mem"),
            tenant_id=principal.tenant_id,
            thread_id=body.thread_id,
            kind=body.kind,
            owner_principal_id=principal.principal_id,
            scope=body.scope,
            content=body.content.strip(),
            source_event_id=body.source_event_id,
            confidence=body.confidence,
            corroborated=body.corroborated,
            valid_from=datetime.now(UTC),
            created_at=datetime.now(UTC),
        )
        await container.repo.add_memory(rec)
        return rec.model_dump(mode="json")

    @app.get("/v1/memory/evaluation")
    async def recall_evaluation(
        response: Response, principal: Principal = Depends(require_scope("memory:read"))
    ) -> RecallEvaluation | None:
        """Most recent local desktop benchmark, using synthetic cases only."""
        response.headers["Cache-Control"] = "private, no-store"
        return cfg.memory_evaluation

    @app.get("/v1/memory")
    async def search_memory(
        q: str = Query(default="", max_length=512),
        limit: int = Query(default=10, ge=1, le=50),
        principal: Principal = Depends(require_scope("memory:read")),
    ) -> dict[str, Any]:
        matches = await container.recall.search(
            tenant_id=principal.tenant_id,
            principal_id=principal.principal_id,
            query=q,
            limit=limit,
        )
        preferences = await container.repo.memory_preferences(
            tenant_id=principal.tenant_id,
            principal_id=principal.principal_id,
            memory_ids=[m.memory_id for m in matches.items],
        )
        return {
            "backend": matches.backend,
            "prompt_policy": cfg.memory_policy.name if cfg.enable_mem0 else None,
            "semantic_enabled": cfg.enable_mem0,
            "items": [
                {
                    **m.model_dump(mode="json"),
                    "preference": preferences[m.memory_id],
                    "can_delete": m.owner_principal_id == principal.principal_id
                    and "memory:delete" in principal.scopes,
                }
                for m in matches.items
                if m.memory_id in preferences
            ],
            "can_write": "memory:write" in principal.scopes,
        }

    @app.post("/v1/memory/search")
    async def query_memory(
        body: MemoryQuery,
        principal: Principal = Depends(require_scope("memory:read")),
    ) -> dict[str, Any]:
        # Desktop search terms stay out of HTTP access logs.
        return await search_memory(body.q, body.limit, principal)

    @app.put("/v1/memory/{memory_id}/preference")
    async def set_preference(
        memory_id: str,
        body: SetPreference,
        principal: Principal = Depends(require_scope("memory:read")),
    ) -> SetPreference:
        """Set a personal chat ranking preference on an active, visible note."""
        if "memory:write" not in principal.scopes:
            raise HTTPException(403, "Updating saved notes requires memory:write access.")
        if not await container.repo.set_memory_preference(
            tenant_id=principal.tenant_id,
            principal_id=principal.principal_id,
            memory_id=memory_id,
            preference=body.preference,
        ):
            raise HTTPException(status_code=404, detail={"error_code": "MEMORY_NOT_FOUND"})
        return body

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
        try:
            updated = await container.repo.reconcile_operation_and_wake(
                tenant_id=principal.tenant_id,
                operation_id=operation_id,
                status=body.status,
                provider_receipt_id=body.provider_receipt_id,
                note=body.note,
                principal_id=principal.principal_id,
            )
        except ReconciliationConflictError as exc:
            raise HTTPException(
                status_code=409,
                detail={"error_code": "RECONCILIATION_CONFLICT", "message": str(exc)},
            ) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=404, detail={"error_code": "OPERATION_NOT_FOUND", "message": str(exc)}
            ) from exc
        return updated.model_dump(mode="json")

    @app.get("/v1/outbox/quarantined")
    async def list_quarantined_outbox(
        limit: int = Query(default=50, ge=1, le=200),
        principal: Principal = Depends(require_scope("jobs:read")),
    ) -> dict[str, Any]:
        items = await container.repo.list_quarantined_outbox(
            tenant_id=principal.tenant_id, limit=limit
        )
        return {"items": items, "count": len(items)}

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
