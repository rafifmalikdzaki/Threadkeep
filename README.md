# Threadkeep

Threadkeep is a durable, resumable, approval-gated agent execution platform built on **Temporal**, **PostgreSQL (Row-Level Security)**, **FastAPI**, **Pydantic AI**, **Typer/Rich**, and **uv workspaces**.

A user can submit a job, disconnect, return days later, inspect verifiable evidence, approve a specific external write, and resume safely after a worker crash or model upgrade. Every completed job produces a verifiable result; every paused job explains what will wake it; every external write has a traceable outcome, including `unknown`.

---

## Clean-Machine Quickstart

Prerequisites: **Python 3.13.5** (pinned in `.python-version`), **uv (`0.13.7`)**, and **Docker / Docker Compose**. Zero GPU, cloud credentials, or paid inference keys are required by default.

```bash
# 1. Verify lockfile and install all workspace packages + dev/test/eval groups
uv lock --check
uv sync --locked --all-packages --all-groups

# 2. Run the self-contained Experiment-Monitor acceptance demo
#    (starts Postgres + Temporal, migrates disposable DB, runs 0.792 -> 0.765 = 0.027 drop,
#     restarts worker during approval wait, simulates lost response after commit,
#     delivers duplicate event, asserts 1 inbox item + original receipt + timeline)
./scripts/demo

# 3. Launch the Tauri 2.0 Operator Workbench (auto-detects GEMINI_API_KEY in .env for gemini-3-flash-preview)
./scripts/desktop

# 4. Run full quality & verification suite
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy apps packages
uv run --locked pytest -q
uv run --locked alembic upgrade head
uv run --locked --package threadkeep-cli threadkeep --help
./scripts/eval
```

---

## Architecture & Ownership

### Component & Trust-Boundary Diagram

```mermaid
flowchart LR
    subgraph UntrustedClient["Untrusted Client Boundary"]
        CLI["threadkeep CLI (Typer/Rich)"]
        HTTP["HTTP / SSE Clients"]
    end

    subgraph ControlPlane["Trusted Control Plane (Single Image, Split Commands)"]
        API["threadkeep-api (FastAPI + Auth + SSE)"]
        Relay["threadkeep-relay (SKIP LOCKED Outbox)"]
        WF["threadkeep-worker: workflow queue"]
        MOD["threadkeep-worker: model queue (Pydantic AI)"]
        TOOL["threadkeep-worker: privileged-tools queue"]
    end

    subgraph DataPlane["Durable State & Orchestration"]
        PG[(PostgreSQL 16 + FORCE RLS + FTS/pgvector)]
        Temporal["Temporal Server"]
        Art["Artifact Store (Local FS / S3)"]
    end

    subgraph External["External / Untrusted Providers"]
        LLM["Deterministic Fixture / OpenAI-Compatible Endpoint"]
        Inbox["Mock Inbox / External Providers"]
    end

    CLI & HTTP -->|Bearer JWT + Idempotency-Key| API
    API -->|1 TX: inbox + thread_seq + outbox| PG
    Relay -->|SKIP LOCKED lease / ACK| PG
    Relay -->|signal-with-start| Temporal
    Temporal --> WF
    WF -->|Activity| MOD
    WF -->|Activity| TOOL
    WF & MOD & TOOL -->|SET LOCAL app.tenant_id| PG
    WF & TOOL -->|SHA-256 digests| Art
    MOD -->|Narrow typed Decision, tools disabled| LLM
    TOOL -->|Idempotency key / receipt query| Inbox
```

### Execution & Lost-Response Recovery Sequence

```mermaid
sequenceDiagram
    participant U as Research Engineer
    participant API as threadkeep-api
    participant PG as PostgreSQL (RLS)
    participant R as threadkeep-relay
    participant T as Temporal (ThreadWorkflow)
    participant W as threadkeep-worker
    participant P as Mock Inbox Provider

    U->>API: POST /v1/jobs (Idempotency-Key)
    API->>PG: TX: inbox_events + thread_seq + jobs + outbox_events
    API-->>U: 202 Accepted (job_id, event_id, thread_seq)
    R->>PG: Claim batch (FOR UPDATE SKIP LOCKED)
    R->>T: Signal-With-Start thread_event
    R->>PG: ACK outbox_events
    T->>W: prepare_experiment_evidence (Decimal 0.792 - 0.765 = 0.027)
    T->>W: decide_step (model queue -> ProposeToolDecision)
    T->>W: propose_write_and_approval (immutable draft + approval)
    T->>PG: Transition -> waiting_approval (worker slot released)
    Note over W: Worker crashes & restarts while waiting
    U->>API: POST /v1/approvals/{id}/decide (approved + digest)
    API->>PG: TX: atomic approval (NOW() check) + outbox wake
    R->>T: Signal approval_approved
    T->>W: execute_external_write (privileged-tools queue)
    W->>P: post_message(idempotency_key=op_id)
    P-->>W: [Simulated lost response AFTER commit]
    W->>P: query_receipt(idempotency_key=op_id)
    P-->>W: Original receipt_id (no duplicate write!)
    W->>PG: Record confirmed receipt + Transition -> completed
```

### Job State Machine

```mermaid
stateDiagram-v2
    [*] --> queued
    queued --> running : start
    queued --> cancelled : cancel
    running --> waiting_user : request_user_input
    running --> waiting_approval : request_approval
    running --> sleeping : enter_sleep
    running --> reconciling : effect_unknown
    running --> completed : complete (requires evidence)
    running --> failed : fail
    running --> cancelled : cancel
    waiting_user --> running : user_input_received
    waiting_user --> cancelled : cancel
    waiting_approval --> running : approval_approved / denied / expired
    waiting_approval --> cancelled : cancel
    sleeping --> running : timer_fired / user_input_received
    sleeping --> cancelled : cancel
    reconciling --> running : reconciled_confirmed
    reconciling --> failed : reconciled_failed
    reconciling --> cancelled : cancel
    completed --> [*]
    failed --> [*]
    cancelled --> [*]
```

### Database ERD (Tenant-Qualified + FORCE RLS)

```mermaid
erDiagram
    tenants ||--o{ threads : owns
    tenants ||--o{ memory_entries : owns
    tenants ||--o{ artifacts : owns
    tenants ||--o{ budget_reservations : owns
    threads ||--o{ jobs : sequences
    threads ||--o{ inbox_events : ingests
    jobs ||--o{ checkpoints : versions
    jobs ||--o{ decisions : records
    jobs ||--o{ operations : tracks
    jobs ||--o{ approvals : gates
    jobs ||--o{ timeline_events : emits
    operations ||--o{ operation_attempts : audits
    operations ||--o{ approvals : binds
```

---

## API & Operator CLI Examples

OpenAPI schema is exported to [docs/architecture/openapi.json](file:///home/dzakirm/Research/Threadkeep/docs/architecture/openapi.json) and strict Decision JSON Schemas to [docs/architecture/decision-schemas.json](file:///home/dzakirm/Research/Threadkeep/docs/architecture/decision-schemas.json).

```bash
# Inspect CLI commands
uv run --locked --package threadkeep-cli threadkeep --help

# Submit a job
threadkeep submit --thread exp-1 --objective "Compare candidate vs baseline" --payload-file runs.json

# Inspect status, checkpoint, approvals, and timeline
threadkeep inspect job_...

# Approve an external write bound to its canonical payload digest
threadkeep approve appr_... --digest sha256:...

# Reconcile an unknown non-idempotent external write (admin/reconciler role)
threadkeep reconcile op_... --status confirmed --receipt-id rcpt_...
```

---

## Documentation, ADRs, Benchmarks & Runbooks

- **ADR & Verified Dependency Matrix:** [docs/decisions/0001-stack-and-versions.md](file:///home/dzakirm/Research/Threadkeep/docs/decisions/0001-stack-and-versions.md)
- **Local Benchmarks & Provisional SLOs:** [docs/architecture/benchmarks.md](file:///home/dzakirm/Research/Threadkeep/docs/architecture/benchmarks.md)
- **Deterministic Eval Report:** [evals/reports/latest_deterministic_eval.json](file:///home/dzakirm/Research/Threadkeep/evals/reports/latest_deterministic_eval.json)
- **Future Multi-Agent Child-Workflow Design:** [docs/architecture/multi-agent-future.md](file:///home/dzakirm/Research/Threadkeep/docs/architecture/multi-agent-future.md)
- **Incident Runbooks (Prometheus Alerts):** [docs/runbooks/incidents.md](file:///home/dzakirm/Research/Threadkeep/docs/runbooks/incidents.md)
- **Disaster Recovery & Restore Reconciliation:** [docs/runbooks/disaster-recovery.md](file:///home/dzakirm/Research/Threadkeep/docs/runbooks/disaster-recovery.md)
- **Milestone Progress & Verification Record:** [docs/progress.md](file:///home/dzakirm/Research/Threadkeep/docs/progress.md)

---

## Deployment & Verification Scope

- **Local Verification (Executed):** Docker Compose (`pgvector/pgvector:pg16` + `temporalio/temporal:latest`), Alembic migrations, unit/contract/Hypothesis/RLS/outbox/replay/fault/E2E tests, self-contained `./scripts/demo`, deterministic `./scripts/eval`, local concurrency benchmark, production multi-stage `Dockerfile` build + read-only rootfs / arbitrary-UID smoke test, containerized `alpine/helm` lint & template rendering, and local PostgreSQL dump/restore drill.
- **Staging Verification (Cluster-Gated):** Deploying the promoted immutable image digest to a real `kind`/Kubernetes or OpenShift cluster with external managed PostgreSQL (WAL PITR), Temporal cluster, OIDC IdP, S3 bucket, and KEDA/HPA queue-backlog autoscaling.
- **Production Rollout (Authorization-Gated):** Explicit release authorization, expand-and-contract migrations, canary rollout with abort thresholds, keeping prior compatible worker replicas alive for in-flight workflows, and zero replay of production effects into staging.
