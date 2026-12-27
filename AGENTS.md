# Threadkeep Engineering Guide (`AGENTS.md`)

## Product Contract
Threadkeep is a durable, resumable agent execution platform.
- Users submit jobs, disconnect, return later, inspect verifiable evidence, approve specific external writes, and resume safely after worker crashes or model upgrades.
- Every completed job produces a verifiable result. Every paused job explains what will wake it. Every external write has a traceable ledger outcome, including `unknown`.

## Architecture & Ownership
- **Temporal Python SDK** owns durable orchestration, timers, retries, signals, schedules, and replay (`thread:{tenant_id}:{thread_id}`).
- **PostgreSQL** owns durable business records, authorization, inputs, audit, checkpoints, approvals, memory, spend, and effect receipts. Non-owner runtime role with Row-Level Security (`SET LOCAL app.tenant_id`).
- **No shared transaction** between Temporal and PostgreSQL. Ingress writes `inbox_events` + `thread_seq` + `outbox_events` atomically in SQL; `threadkeep-relay` delivers via `SKIP LOCKED` and `signal-with-start`.
- **Pydantic AI** runs strictly inside a narrow typed activity boundary (`threadkeep-model` queue), one bounded decision per call, with autonomous tool execution disabled.

## Dependency Boundaries (Enforced by CI)
- `packages/core` (`threadkeep-core`): Pure contracts, transitions, policies, Decimal math, ports. **Zero infrastructure imports.**
- `packages/runtime` (`threadkeep-runtime`): Context assembly, compaction, decision loop, verification, memory logic. **Depends only on `core`.**
- `packages/adapters` (`threadkeep-adapters`): SQL/RLS, Pydantic AI model adapter, tools, artifacts, auth, telemetry. **Implements `core` ports.**
- `apps/*` (`api`, `worker`, `relay`, `cli`): Composition roots. **Apps never import each other.**

## Mandatory Verification Commands
```bash
uv lock --check
uv sync --locked --all-packages --all-groups
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy apps packages
uv run --locked pytest -q
uv run --locked alembic upgrade head
uv run --locked --package threadkeep-cli threadkeep --help
```

## Operational Guardrails
- Never hand-edit `uv.lock` or use global `pip`. Use `uv add --package <member> <dep>` / `uv lock`.
- Never invent missing measurements; use `Decimal` arithmetic for quantitative comparisons.
- Never persist private model reasoning; persist decisions and concise rationale only.
- Obtain explicit authorization before spending money, contacting real recipients, publishing, or modifying shared infrastructure.
