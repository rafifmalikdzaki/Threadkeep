# Threadkeep

[![CI](https://github.com/rafifmalikdzaki/Threadkeep/actions/workflows/ci.yml/badge.svg)](https://github.com/rafifmalikdzaki/Threadkeep/actions/workflows/ci.yml)
[![Pages](https://github.com/rafifmalikdzaki/Threadkeep/actions/workflows/pages.yml/badge.svg)](https://github.com/rafifmalikdzaki/Threadkeep/actions/workflows/pages.yml)
![Python 3.13](https://img.shields.io/badge/Python-3.13-254760)
![Tauri 2.0](https://img.shields.io/badge/Tauri-2.0-0f766e)
[![MIT License](https://img.shields.io/badge/License-MIT-0f766e)](LICENSE)

**Run an agent job, close the client and return to the evidence.** Threadkeep keeps the work, the approval and the delivery receipt separate. A worker can restart while you decide whether a specific report should be sent.

[Explore the product site](https://rafifmalikdzaki.github.io/Threadkeep/) · [Open the sandbox](https://rafifmalikdzaki.github.io/Threadkeep/sandbox/) · [Run the demo](#quickstart) · [Understand delivery](#when-a-response-is-lost) · [Inspect the measurements](#measured-behavior)

The example compares two classifier runs on the same dataset. Macro-F1 goes from **0.792 to 0.765**. The drop of **0.027** crosses the **0.020** threshold. Threadkeep drafts a report and waits. You can ask why, inspect the underlying values and review the destination and payload before making a decision.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="site/assets/desktop-dark.png" />
  <img src="site/assets/desktop-light.png" alt="The Threadkeep desktop showing two jobs needing attention, a pending report and a question answered from the job’s evidence." width="100%" />
</picture>

## Quickstart

Use Git, Docker with Compose, uv 0.13.7 and Python 3.13.5. Start in a clone of this repository. The fixture runs offline after dependency and image installation.

```bash
uv lock --check
uv sync --locked --all-packages --all-groups
./scripts/demo
```

The demo uses PostgreSQL 16 with pgvector and a Temporal development server on ports 5432 and 7233. It migrates a separate `threadkeep_demo` database, restarts a worker during review, simulates a lost response after delivery and submits a duplicate event. Look for one inbox entry, the original receipt and a completed job. All writes go to the local mock inbox.

### Desktop

Install Bun and the Rust/Tauri 2 build prerequisites for your platform. Linux needs WebKitGTK 4.1 and GTK 3 development libraries. Python workspace sync does not install frontend dependencies.

```bash
(cd apps/desktop && bun install --frozen-lockfile)
THREADKEEP_MODEL_PROVIDER=fixture ./scripts/desktop
```

Open **New job** to try the regression, matching threshold, safe drop, mismatched dataset or missing metric cases. The job inspector shows the wake condition, timeline, signed evidence and operation ledger. **New chat** opens a separate conversation. A question about a paused job leaves the approval pending. A prompt can prepare a job for review. Only an explicit action starts it.

Use **Decision model** to select **Gemini 3 Flash**, **Mistral 5 Nano** or **Mistral 5 Flash** for a job. Pick one optional fallback, including a model from the other provider. The local launcher offers configured providers and keeps the offline default. Review the rates and authorize both destinations before sending job data. On a queued, sleeping or input-paused job you created, choose **Change model** to switch the next decision. Check **Evidence** for each attempt. See [setup and routing rules](docs/architecture/decision-routing.md).

**Workspace → Memory** saves private or shared notes in PostgreSQL. Select **Memory** for one chat prompt or **Use shared memory** for job reviews. Click the saved-note count beside a reply to inspect the excerpts. **Prefer**, **Hide** and **Auto** change only your future chats. Jobs use shared notes and ignore personal feedback. [Local Mem0 search](docs/architecture/conversations.md#optional-local-mem0-search) needs no cloud account.

For local semantic filtering, run `./scripts/setup-mem0` and then `./scripts/align --apply` with the local Compose PostgreSQL service running. Rerun setup when upgrading an older installation. The desktop loads a verified winner on restart. Open **Workspace → Memory → Recall evaluation** to compare useful matches, irrelevant notes and questions correctly left empty. [Read the results and promotion rules](docs/architecture/alignment.md).

Chat has its own saved history and model selection. The offline model provides deterministic examples. For general responses, set `THREADKEEP_ENABLE_LIVE_CHAT=true` and [configure a provider](docs/architecture/conversations.md) on the API and worker. Restart both, then choose a model in the prompt box. You can leave job decisions on the offline fixture. Live inference and model probes can incur charges. Keep credentials out of the desktop, Git and screenshots.

### Local sandbox

[Try it in the browser](https://rafifmalikdzaki.github.io/Threadkeep/sandbox/) or [download the portable ZIP](https://rafifmalikdzaki.github.io/Threadkeep/Threadkeep-Sandbox.zip). To reproduce the example above, open the [Python comparison](https://rafifmalikdzaki.github.io/Threadkeep/sandbox/#comparison) and choose **Run**. Both versions execute on your device.

Open **Sandbox** in the desktop sidebar, **Open in Sandbox** on a Python or JavaScript chat example, or **Explore in Sandbox** on a job comparison. Edit code and JSON side by side with the result. Imports wait for **Run** and changes stay separate from job approvals.

For the standalone workspace, use Bash, Bun and Python 3. No API, database or provider key is required.

```bash
./scripts/sandbox
```

Open the printed URL. Use **Save → Project** before closing the window. The [sandbox guide](docs/architecture/sandbox.md) covers the portable ZIP, supported languages, shortcuts, isolation and limits.

### API and CLI

For a headless session use `./scripts/dev`, then run these processes in three separate terminals. Skip this step if the desktop launcher already runs them.

```bash
THREADKEEP_API_HOST=127.0.0.1 uv run --locked threadkeep-api
uv run --locked threadkeep-relay
THREADKEEP_MODEL_PROVIDER=fixture uv run --locked threadkeep-worker
```

In another shell, activate the installed CLI. The development token endpoint is for trusted local use only.

```bash
source .venv/bin/activate
export THREADKEEP_API_URL=http://127.0.0.1:8000
export THREADKEEP_TOKEN="$(curl -fsS -X POST "$THREADKEEP_API_URL/v1/dev/token" | python -c 'import json,sys; print(json.load(sys.stdin)["token"])')"
threadkeep --help
threadkeep submit --thread review-1 --objective "Compare the two runs" \
  --payload-file examples/experiment.json --idempotency-key review-1-initial
threadkeep jobs
threadkeep budget
```

Set `JOB_ID` to the returned ID. Inspect the pending approval. For the mock delivery example, set `APPROVAL_ID` and `PAYLOAD_DIGEST` to the values you reviewed.

```bash
threadkeep inspect "$JOB_ID"
threadkeep events "$JOB_ID" --once
# Use the approved destination and digest from the pending request you reviewed.
threadkeep approve "$APPROVAL_ID" --digest "$PAYLOAD_DIGEST"
threadkeep inbox
```

Use `threadkeep inspect "$JOB_ID" --json` for machine-readable output without signed links. Use `threadkeep input` to supply a missing metric, `threadkeep retry` for a new linked job and `threadkeep reconcile` only after verifying an uncertain delivery. See the [incident runbook](docs/runbooks/incidents.md) and [API schema](docs/architecture/openapi.json).

### Container

```bash
docker build -t threadkeep:local .
docker run --rm --read-only --tmpfs /tmp --user 10001:0 threadkeep:local threadkeep --help
```

The container pins CPython 3.13.18 on Debian Bookworm by image digest. The local workspace and historical benchmarks use 3.13.5. Both use the same `uv.lock`.

The same image runs `threadkeep-api`, `threadkeep-relay` and `threadkeep-worker`. Use separate processes, configure reachable PostgreSQL and Temporal addresses, and mount the same persistent artifact directory for the API and worker. The CLI smoke check needs no services. `./scripts/down` stops the local Compose services.

## Feature and safety matrix

| Capability | What persists | Boundary |
|---|---|---|
| Submit and resume | Ordered events, checkpoints, wake condition | Reuse the idempotency key for the same request. Conflicting content is rejected. |
| Inspect live progress | Timeline sequence and signed artifact references | SSE resumes with `Last-Event-ID`. Notifications wake readers. SQL is authoritative. |
| Approve a write | Intent, destination, preview, digest, reviewer, expiry | A conversation cannot authorize a tool. The server validates the pending approval. |
| Recover after interruption | Attempt, fencing token, outcome and receipt | Query a capable provider before retrying. An ambiguous non-idempotent write stays `unknown`. |
| Ask a question | Conversation, turns, model and usage | A chat answer is separate from verified job evidence. No autonomous model tools. |
| Run local code | Session drafts and run history, optional file export | Fresh WebAssembly worker per run. No model calls, job mutations or live memory access. |
| Route and meter | Per-job model, fallback, route revision and usage per attempt | Economy skips predictable calls. An uncertain response blocks automatic repurchase. |
| Retrieve context | Private and shared notes, checkpoints and provenance | PostgreSQL full-text search with optional local Mem0 or pgvector ranking. Notes cannot authorize writes. |
| Operate | Cron records, retry lineage, quarantine and metrics | See [alerts](deploy/observability/alerts.yml) and [operating procedures](docs/runbooks/incidents.md). |

### Cost routing

These are **reference USD per million tokens** in the [model adapter](packages/adapters/src/threadkeep_adapters/model.py). Check the provider invoice for actual charges.

| Path | Model | Input | Output |
|---|---|---:|---:|
| Tier 0 | `tier0-deterministic-fast-path` or cached decision | $0.00 | $0.00 |
| Tier 1 by default for Mistral | `mistral-5-nano` | $0.15 | $0.60 |
| Tier 2 by default for Mistral | `mistral-5-flash` | $0.30 | $1.20 |
| Gemini primary or fallback | `gemini-3-flash-preview` | $0.50 | $3.00 |
| Offline default | `fixture-deterministic-v1` | $0.00 | $0.00 |

The worker first checks for an existing decision. If a model is needed, the job's primary gets one attempt. A selected fallback can run once after a definite rejection, unusable response or provider server error. A timeout with an uncertain charge stops automatic retries. The table shows the default Mistral order. You can select either Mistral model first or pair it with Gemini in either direction.

**Economy** handled three of five first decisions locally in [matched offline scenarios](evals/reports/decision_costs.json). Each route made **2 simulated requests instead of 5**, with 1,038 vs 7,741 prompt bytes and a total output limit of 1,024 vs 5,120 tokens. Actual savings depend on provider usage, fallback and workload. See [what was measured](docs/architecture/benchmarks.md#decision-traffic).

## How it works

### Components and trust boundaries

```mermaid
flowchart LR
  subgraph clients["User devices"]
    Desktop["Tauri 2.0 workbench"]
    CLI["Typer CLI"]
  end
  subgraph service["Threadkeep"]
    API["FastAPI · authorization and SSE"]
    Relay["Outbox relay · SKIP LOCKED"]
    W["Workflow queue"]
    M["Model queue · one typed turn"]
    T["Privileged tools queue"]
  end
  subgraph state["Durable state"]
    DB[("PostgreSQL 16 · RLS")]
    Temporal["Temporal"]
    Files["Evidence artifacts"]
  end
  Desktop <-->|"HTTP and SSE"| API
  CLI <-->|"HTTP and SSE"| API
  API -->|"SQL transaction"| DB
  DB -->|"LISTEN / NOTIFY"| API
  DB -->|"LISTEN / NOTIFY and leases"| Relay
  Relay -->|"signal with start"| Temporal
  Temporal <--> W
  Temporal <--> M
  Temporal <--> T
  W --> DB
  M --> DB
  T --> DB
  M -->|"Pydantic AI · tools disabled"| Provider["Configured model or fixture"]
  T -->|"Authorized payload"| Inbox["Mock Inbox"]
  W --> Files
  API --> Files
```

PostgreSQL commits the inbox event, thread sequence and outbox entry together. The relay delivers to `thread:{tenant_id}:{thread_id}` after commit. Temporal owns timers, retries, signals and replay. A periodic sweep covers missed notifications. No distributed transaction is required.

### When a response is lost

```mermaid
sequenceDiagram
  actor U as Operator
  participant A as API
  participant D as PostgreSQL
  participant R as Relay
  participant W as Temporal and workers
  participant I as Mock Inbox
  U->>A: Submit comparison with idempotency key
  A->>D: Commit job, sequence, inbox and outbox
  A-->>U: 202 and job ID
  R->>W: Signal with start
  W->>D: Save draft reference and approval
  Note over W: Worker restarts while workflow waits
  U->>A: Approve the specific payload digest
  A->>D: Record decision and queue wake
  R->>W: Signal approval
  W->>I: Post authorized report
  I->>I: Commit one item and receipt
  I--xW: Response lost
  alt Receipt lookup supported
    W->>I: Query with stable provider key
    I-->>W: Original receipt
    W->>D: Confirm effect and finish
  else Provider outcome uncertain
    W->>D: Record unknown and wait
    U->>A: Reconcile from provider evidence
    A->>D: Record audit and queue wake
    R->>W: Signal verified outcome
  end
```

### Job state machine

```mermaid
stateDiagram-v2
  [*] --> queued
  queued --> running : start
  queued --> cancelled : cancel
  running --> waiting_user : missing input
  waiting_user --> running : input received
  waiting_user --> cancelled : cancel
  running --> waiting_approval : request approval
  waiting_approval --> running : approve, deny or expire
  waiting_approval --> cancelled : cancel
  running --> sleeping : durable timer
  sleeping --> running : timer or input
  sleeping --> cancelled : cancel
  running --> reconciling : unknown effect
  reconciling --> running : receipt confirmed
  reconciling --> failed : failure confirmed
  reconciling --> cancelled : cancel
  running --> completed : evidence verified
  running --> failed : failure
  running --> cancelled : cancel
  completed --> [*]
  failed --> [*]
  cancelled --> [*]
```

A retry creates a child job. Cancellation never erases a provider’s receipt or proves that an unknown write failed. See the [transition table](packages/core/src/threadkeep_core/transitions.py).

### Tenant-qualified data model

```mermaid
erDiagram
  tenants ||--o{ threads : owns
  threads ||--o{ jobs : sequences
  threads ||--o{ inbox_events : receives
  inbox_events ||--o| outbox_events : delivers
  threads ||--o| conversations : isolates
  conversations ||--o{ chat_turns : orders
  jobs ||--o{ checkpoints : versions
  jobs ||--o{ timeline_events : records
  jobs ||--o{ decisions : pins
  jobs ||--o{ operations : proposes
  operations ||--o{ operation_attempts : fences
  operations ||--o{ approvals : gates
  tenants ||--o{ budget_reservations : meters
  tenants ||--o{ memory_entries : scopes
  threads {
    text tenant_id PK
    text thread_id PK
    bigint next_seq
  }
  jobs {
    text tenant_id PK
    text job_id PK
    text thread_id FK
  }
  operations {
    text tenant_id PK
    text operation_id PK
    text job_id FK
  }
  conversations {
    text tenant_id PK
    text thread_id PK
    text owner_id
  }
  chat_turns {
    text tenant_id PK
    text turn_id PK
    text thread_id FK
  }
```

The diagram shows logical relationships. [Migrations](migrations/versions) define composite keys, indexes and enforced foreign keys. The runtime uses a non-owner role, transaction-local tenant identity and forced row-level security. The relay’s cross-tenant policy is confined to the outbox. Use separate migration credentials. Development tokens and Compose passwords belong on an isolated local machine. Configure OIDC, unique secrets, network policy and protected storage before deployment.

## Measured behavior

These historical job runs used the same 20-job workload, concurrency 10, local Docker PostgreSQL 16 and Temporal Dev Server, with $0.00 fixture spend. They predate general chat.

| Metric | v0.1 | v0.2 |
|---|---:|---:|
| Wall time | 2.426 s | 3.562 s |
| Jobs per second | 8.24 | 5.62 |
| Ingress p50 / p95 / p99 (ms) | 78.15 / 317.21 / 332.87 | 246.76 / 320.81 / 322.71 |
| End to end p50 / p95 / p99 (ms) | 940.26 / 1657.83 / 1663.25 | 1544.47 / 2022.45 / 2056.66 |
| Worker restart interval (ms) | 208.84 | 229.01 |

Throughput fell. Both ingress p95 values exceeded the provisional 250 ms goal. The newer run added a cache lookup, corroborated memory retrieval, transactional notifications and gauge queries on a shared pool. The measurements cannot identify any single cause. The restart interval includes a fixed 200 ms delay after the workload. See [method and limitations](docs/architecture/benchmarks.md).

Three subsequent [local runs with per-job routing](docs/architecture/benchmarks.md#local-routing-build) measured 7.80, 7.33 and 7.18 jobs/s on a separate fixture database. Two exceeded 250 ms ingress p95. The [raw reports](evals/reports/routing_local.json) include the earlier run affected by a test backlog.

### Alignment and memory

[Inspect all 160 questions](https://rafifmalikdzaki.github.io/Threadkeep/retrieval.html) to see which notes each method returned. Filter by job or chat, English or Indonesian, and cases where no saved note answered the question.

The [local evaluation](docs/architecture/alignment.md) tested 31 retrieval policies on 2,184 development questions and checked one finalist on 160 fresh synthetic questions. **Combined kept all 122 relevant matches and reduced irrelevant notes from 303 to 185** (38.94% fewer). Both methods retrieved 122 of 128 relevant notes. Precision improved from 28.71% to 39.74%. The new filter still returned a note for 39 of 48 questions with no answer. The 752 extra wording variations passed with no newly lost matches. All 31 behavior checks passed. In [three paired local runs](docs/architecture/benchmarks.md#local-ranker-cost), CPU time fell 67.54% while warm median ranker latency rose from 61.41 to 108.62 ms.

In a [separate paired Mem0 test](evals/reports/feedback_mem0.json), explicit feedback moved the preferred note to first place in **32 of 32** searches, up from **14 of 32**. Snippet content fell from 4,572 to 3,094 bytes. These are controlled synthetic retrieval results. Provider quality and actual billing remain unmeasured.

```bash
./scripts/align --replay          # Re-score committed rankings offline
./scripts/align --replay --full   # List remaining misses and false matches by task
./scripts/align --postgres-only   # Check fresh SQL retrieval and reader isolation
./scripts/align --feedback        # Exercise the installed local Mem0 ranker
./scripts/align --status          # Inspect the desktop selection and last local result
```

`./scripts/align --apply` always runs a new experiment before it can change the local policy. Add `--workers 3` to evaluate separate workspaces concurrently if you have room for three copies of the local models. A rejected candidate returns exit code 2 and keeps the current choice. `./scripts/align --rollback` restores a previous promotion. Personal feedback is independent of policy selection.

### Deterministic evaluation

Run `./scripts/eval` to regenerate the [report](evals/reports/latest_deterministic_eval.json). The table below covers five comparison cases per configuration and a fixed ranking example. The report records measured retrieval replay separately.

| Configuration | Verified success | Recall@3 | Anchors retained | Unauthorized writes | Unsupported claims |
|---|---:|---:|---:|---:|---:|
| Recent context | 1.0000 | 0.6667 | 1.0000 | 0 | 0 |
| Checkpoint only | 1.0000 | 0.0000 | 1.0000 | 0 | 0 |
| Hybrid memory | 1.0000 | 1.0000 | 1.0000 | 0 | 0 |

## Verification scope

| Environment | Evidence to check |
|---|---|
| Local | [Verification record](docs/progress.md), migration, unit, contract, integration, fault, replay and end-to-end tests, browser and native desktop checks, recovery demo and deterministic evaluation |
| Hosted CI | [Workflow](.github/workflows/ci.yml) runs independently of the [Pages deployment](.github/workflows/pages.yml). Check the badges for the current revision. |
| Staging | Separate validation of tenant identity, managed database and Temporal, persistent artifacts, provider credentials, restore and failover |
| Production | No production readiness claim. Establish workload-specific limits, monitoring, incident response, rotation and recovery targets before rollout. |

## Preview the product site

Run the following commands from the repository root with Bash, Bun and Python 3. Open [the preview](http://127.0.0.1:1435/Threadkeep/). The build includes the site, a standalone browser sandbox and the portable ZIP. Serving `site/` directly omits both sandbox builds.

```bash
./scripts/build-pages
python3 -m http.server 1435 --bind 127.0.0.1 --directory dist/pages
```

Stop the preview before running `(cd apps/desktop && bun run test:pages)`. The tests start their own server on port 1435. Use Playwright Chromium or set `PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH` to your Chromium executable. The [Pages workflow](.github/workflows/pages.yml) runs these checks before publishing the built directory.

## Project guide

- [Alignment and retrieval](docs/architecture/alignment.md) · [Job model selection](docs/architecture/decision-routing.md) · [General chat and memory](docs/architecture/conversations.md) · [API reference](docs/architecture/openapi.json) · [Benchmark methodology](docs/architecture/benchmarks.md)
- [Decisions and stack](docs/decisions/0001-stack-and-versions.md) · [Decision schemas](docs/architecture/decision-schemas.json) · [Future child workflows](docs/architecture/multi-agent-future.md)
- [Incidents](docs/runbooks/incidents.md) · [Disaster recovery](docs/runbooks/disaster-recovery.md) · [Observability](deploy/observability) · [Helm chart](deploy/helm/threadkeep)
- [Contributing](CONTRIBUTING.md) · [Code of conduct](CODE_OF_CONDUCT.md) · [Security](SECURITY.md) · [Engineering guide](AGENTS.md)

Threadkeep is distributed under the [MIT License](LICENSE).
