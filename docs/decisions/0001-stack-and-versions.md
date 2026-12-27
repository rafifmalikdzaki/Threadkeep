# ADR 0001: Runtime Stack, Version Matrix, and Ownership Boundaries

- **Date:** 2026-12-27
- **Status:** Accepted (verified via `uv lock` and `uv sync --locked --all-packages --all-groups` on CPython 3.13.5)

## Verified Dependency Matrix

| Component | Package | Exact Locked Version | Primary Reference |
|---|---|---|---|
| Local workspace and benchmarks | CPython | `3.13.5` | [.python-version](../../.python-version) |
| Container builder and runtime | CPython on Debian Bookworm | `3.13.18` | [Pinned images](../../Dockerfile) |
| Package Manager & Build | `uv` / `uv_build` | `0.13.7` | https://docs.astral.sh/uv/concepts/workspaces/ |
| Durable Orchestration | `temporalio` | `1.38.0` | https://github.com/temporalio/sdk-python |
| HTTP API | `fastapi` + `uvicorn` + `sse-starlette` | `0.168.5` / `0.58.0` / `2.4.1` | https://fastapi.tiangolo.com/ |
| Data Validation | `pydantic` | `2.14.4` | https://docs.pydantic.dev/ |
| ORM & Driver | `sqlalchemy` + `psycopg` | `2.1.10` / `3.3.11` | https://docs.sqlalchemy.org/ / https://www.psycopg.org/psycopg3/ |
| Migrations | `alembic` | `1.20.1` | https://alembic.sqlalchemy.org/ |
| Model Adapter | `pydantic-ai-slim[openai]` | `2.84.0` | https://ai.pydantic.dev/ |
| Operator CLI | `typer` + `rich` | `0.30.1` / `14.3.4` | https://typer.tiangolo.com/ |
| Observability | `opentelemetry-sdk` + `prometheus-client` | `1.46.2` / `0.27.0` | https://opentelemetry.io/docs/languages/python/ |
| Quality & Property Testing | `ruff` / `mypy` / `pytest` / `hypothesis` | `0.17.8` / `2.5.0` / `9.2.0` / `6.179.0` | https://docs.astral.sh/ruff/ |

## Key Architectural Decisions & Tradeoffs

### 1. Explicit Temporal Activity Boundary vs. Pydantic AI's Built-in Temporal Harness
- **Alternative evaluated:** `pydantic_ai.durable_exec.temporal` (`PydanticAIWorkflow` / `TemporalDurability`, see https://pydantic.dev/docs/ai/harness/temporal/), which wraps an entire multi-turn Pydantic AI agent loop inside a Temporal workflow and automatically offloads model and tool calls to activities.
- **Decision:** Use Pydantic AI **strictly behind a narrow typed `ModelPort` inside a single Temporal activity** on a dedicated `threadkeep-model` task queue, with autonomous tool execution disabled.
- **Rationale:** Threadkeep requires deterministic policy evaluation, atomic SQL budget reservations, approval gates bound to immutable draft digests, and operation ledger fencing *between* every model proposal and every external write. A narrow single-decision activity guarantees that the model can never autonomously invoke tools, keeps large prompts/documents out of Temporal history, and persists immutable decisions keyed by `(job_id, decision_id)` for deterministic replay.
- **Duplicate inference billing note:** If a worker crashes after the model provider accepts a request and before the activity commits the immutable decision row in PostgreSQL, Temporal retry can incur a duplicate inference charge. Threadkeep bounds this via conservative pre-call budget reservations, single-step bounded retries, and `unknown_charge_usd` accounting.

### 2. Modular Monolith with Split Process Entrypoints
- **Decision:** Single deployable Python container image with independent commands (`threadkeep-api`, `threadkeep-worker`, `threadkeep-relay`, `threadkeep`).
- **Tradeoff:** Simpler release promotion (one immutable image digest) and zero inter-service RPC overhead for domain logic, while still allowing independent horizontal scaling of API, relay, and workflow/model/tool workers.

### 3. PostgreSQL + Temporal without Distributed Two-Phase Commit
- **Decision:** PostgreSQL owns business records, RLS isolation, audit, approvals, operation ledger, and checkpoints; Temporal owns durable orchestration, timers, schedules, signals, and replay.
- **Reconciliation:** Ingress atomically inserts `inbox_events` + `thread_seq` + `outbox_events`. Relay delivers via `SKIP LOCKED` and `signal-with-start`. External writes always check the SQL operation ledger (and provider receipt where supported) before dispatch, so SQL projection lag or duplicate Temporal delivery cannot trigger a duplicate external write.

### 4. PostgreSQL FTS First, `pgvector` + RRF Behind Flag
- **Decision:** Default memory retrieval uses PostgreSQL full-text search (`tsvector`/`tsquery`) with zero extra vector infrastructure. `pgvector` hybrid retrieval with Reciprocal Rank Fusion (RRF) is gated behind `THREADKEEP_ENABLE_PGVECTOR=true` and evaluated quantitatively in `evals/`.

### 5. Upgrade Paths
- Workflow code changes use Temporal patching/versioning (`workflow.patched`) and recorded history replay tests (`tests/replay/`).
- Checkpoint schema evolves via explicit `schema_version` + `migrate_checkpoint()` with backward-compatibility tests.
- Database migrations follow expand-and-contract discipline via Alembic.
