# Threadkeep Implementation Progress & Resumption Record

- **Current milestone** Behavioral alignment, local retrieval evaluation and private feedback
- **Date:** 2026-12-27
- **Python / uv:** CPython `3.13.5` / `uv 0.13.7`

## Alignment, memory and model routing

The [evaluation harness](architecture/alignment.md) checks evidence, authorization, budgets and untrusted memory. It evaluates retrieval candidates on labeled development questions, then checks a single finalist against reserved workspaces. Three successive trials caught lost matches. The local desktop stayed on `hybrid-3`. The final candidate found 84 of 89 relevant notes against the original 87. The original also returned results on 15 of 16 no-match questions.

Explicit feedback is separate from global selection. On 32 paired questions using synthetic preferences, the preferred note ranked first 14 times before feedback and 32 times after reopening the database pool and encoder. Snippet content fell from 4,572 to 3,094 bytes. The [Mem0 report](../evals/reports/feedback_mem0.json) and [PostgreSQL report](../evals/reports/feedback_postgres.json) contain per-query IDs. Reader choices never authorize actions.

The [desktop](architecture/decision-routing.md) supports primary and fallback selection on new jobs, retries, reviewed drafts and queued or safely paused jobs. The worker verifies each route and records attempts separately. [Saved notes](architecture/conversations.md#saved-memory) use PostgreSQL and optional local Mem0 retrieval.

| Local check | Result |
|---|---|
| Workspace | Both locks checked, workspace synced, 115 files passed formatting, lint was clean, and 48 application and package sources plus 13 evaluation files passed strict type checking. Alembic upgraded, downgraded and returned to `0006_memory_feedback`. PostgreSQL reported 21 tables with forced row security. CLI help passed. |
| Python | 119 passed in the standard suite. One additional test passed against the installed Mem0 ranker, checking a paraphrase, scope isolation and deletion. |
| Desktop | 11 Chromium scenarios passed with PostgreSQL alone and again with Mem0 enabled. 2 Rust tests passed. The Linux Tauri release under WebKitGTK displayed the evaluation, saved and recalled a note, accepted Hide and omitted the note on the next query. |
| Container | Read-only root filesystem, UID 10001, CLI, imports and migration to head passed. |
| Recovery and evaluation | The mock inbox held one receipt after recovery with a Decimal drop of 0.027. All 31 behavior controls passed. The semantic run reproduced 216 rankings and 160 additional reader lookups, including 32 controls each for jobs, other readers and reset. The live activation check rejected the candidate with exit 2. A simulated winner exercised activation and rollback in temporary storage. [Request counts](../evals/reports/decision_costs.json) fell from five to two in each simulated route. |
| Load | [Three isolated fixture runs](architecture/benchmarks.md#local-routing-build) measured 7.18–7.80 jobs/s. Two missed the ingress p95 target. The initial series included an unrelated outbox backlog. |
| Product site | All ten desktop preview combinations worked at five widths from 320 to 1360 pixels. Both browser simulations finished with one delivery. |

The tests substitute local responses for live provider calls. No billing, provider quality, staging or production claims follow from them. The hosted [CI](../.github/workflows/ci.yml) and [Pages](../.github/workflows/pages.yml) workflows run independently.

## Earlier desktop and chat release checks

The expanded release suite passed **44 Python tests**, **2 Rust tests** and **6 Chromium scenarios** locally. Type checking covered 40 Python source files. The Linux Tauri debug build opened in WebKitGTK, and the [light](../site/assets/desktop-light.png) and [dark](../site/assets/desktop-dark.png) captures use local fixture data. The browser tests include WCAG rule checks on selected screens. A read-only, unprivileged container running CPython 3.13.18 passed the CLI, import and migration checks. The same image completed the worker restart and lost-response demo with one matching mock inbox receipt. The local workspace stays on 3.13.5.

- The desktop prioritizes jobs needing action, with a thread, timeline, signed evidence, review controls and receipt recovery. Comparison and draft artifacts retain immutable IDs after a missing measurement is supplied.
- [General chat](architecture/conversations.md) supports saved conversations, follow-ups, plain-text attachments, cancellation and job drafts. Context and history are scoped to the authenticated user. Two additional tables bring the forced-RLS total to 20. A loopback provider exercised the live-model protocol. Paid inference was disabled.
- The demo recovered one original receipt after worker restart, a lost response and duplicate submission. The exact drop was 0.027. The [deterministic evaluation](../evals/reports/latest_deterministic_eval.json) passed all gates.
- The product page ran locally at widths from 320 to 1360 pixels. Both simulator paths ended with one illustrated delivery. Hosted workflows, staging and production have separate verification scopes.

## v0.2 local baseline

The release candidate before the chat and review redesign passed **35 Python tests** and **2 Rust tests**. The Tauri 2.0 client follows SSE events and reopens signed evidence. PostgreSQL sends transactional wake-ups, the relay preserves per-workflow order within each batch, and the worker handles missing input, durable timers, approval and uncertain deliveries. The API returns a single-transaction job bundle. The model worker consults a decision cache, then uses the deterministic fast path or the configured route. Mistral Nano and Flash and Gemini 3 Flash have separate adapters. Previous provider probes check connectivity only. The release suite uses the fixture.

Both local runs used 20 jobs at concurrency 10 and zero inference spend. See the [measurement record](architecture/benchmarks.md) for the exact environment and limits.

| Local measurement | v0.1 | v0.2 |
|---|---:|---:|
| Wall time | 2.426 s | 3.562 s |
| Jobs per second | 8.24 | 5.62 |
| Ingress p50 / p95 / p99 (ms) | 78.15 / 317.21 / 332.87 | 246.76 / 320.81 / 322.71 |
| End to end p50 / p95 / p99 (ms) | 940.26 / 1657.83 / 1663.25 | 1544.47 / 2022.45 / 2056.66 |
| Worker restart interval (ms) | 208.84 | 229.01 |

The [product site](../site/index.html) is published by the [GitHub Pages workflow](../.github/workflows/pages.yml). [Continuous integration](../.github/workflows/ci.yml) has its own status. Both links point to the checked-in sources.

## Earlier milestone verification

| Milestone | Scope | Status | Key Evidence |
|---|---|---|---|
| **M1** | Workspace, CI, contracts, Alembic + PostgreSQL RLS, API->Relay->Temporal->Checkpoint vertical slice, restart recovery, `Continue-As-New` | **Verified** | `uv lock --check`, `uv sync --locked --all-packages --all-groups`, `alembic upgrade head`, AST import boundary tests, isolated wheel build (`uv build --all-packages`), `test_recorded_history_replay_and_continue_as_new_with_signals` |
| **M2** | Operation ledger, fencing tokens, DB-clock approvals, idempotent & non-idempotent mock inbox providers, Experiment-Monitor acceptance scenario | **Verified** | `./scripts/demo` PASS (`0.792 -> 0.765 = 0.027` Decimal drop, worker restart, lost response after commit, duplicate event -> 1 inbox item + original receipt + completed timeline); edge cases (`0.019`, `0.020`, mismatch, missing metric, non-idempotent reconciliation) |
| **M3** | Narrow Pydantic AI activity adapter, versioned prompts, anchor-preserving compaction, memory (FTS + flagged `pgvector` RRF + deletion), schedules, budgets, deterministic evals | **Verified** | `./scripts/eval` (`release_gates_passed: true`, 1.0 task success, 1.0 compaction anchor retention, 0 unauthorized writes, 0 unsupported claims; `evals/reports/latest_deterministic_eval.json`) |
| **M4** | Full operator API + resumable SSE + OpenAPI + Typer/Rich CLI, Hypothesis & fault injection suite, OTel/Prometheus/Grafana observability profile, RLS pooled isolation, local load benchmark | **Verified** | `pytest -q` (`27 passed in 6.09s`, 0 warnings); `docs/architecture/benchmarks.md` (`8.24 jobs/s` at concurrency=10, worker recovery `208.84 ms`); `docs/architecture/openapi.json` & `decision-schemas.json` |
| **M5** | Multi-stage production `Dockerfile` (read-only rootfs, arbitrary UID), GitHub Actions CI + SBOM/Trivy, Helm chart, local Postgres DR drill, future child-workflow design, full `README.md` | **Verified (Local)** | `docker build` (`sha256:e2d932f03e9cf1d68a208beb0399696c7a5c986e532cd9e0b89b00f528d49199`) + `--read-only --user 123456:0` smoke test; `alpine/helm:3.17.1 lint` & `template` (0 failed); local Postgres DR drill (`RTO = 2736 ms`) |

## Earlier local checks
- `uv lock --check`
- `uv sync --locked --all-packages --all-groups`
- `uv run --locked ruff format --check .`
- `uv run --locked ruff check .`
- `uv run --locked mypy apps packages` (34 source files, 0 issues)
- `uv run --locked alembic upgrade head`
- `uv run --locked pytest -q` (27 passed)
- `uv run --locked --package threadkeep-cli threadkeep --help`
- `./scripts/demo` (PASS)
- `./scripts/eval` (PASS)
- `uv run --locked python tests/load/run_benchmark.py` (PASS)
- `docker build -t threadkeep:local-prod .` + arbitrary-UID read-only rootfs smoke test (PASS)
- `docker run --rm -v "$(pwd)/deploy/helm/threadkeep:/chart:ro" alpine/helm:3.17.1 lint /chart` (PASS)

## Checks Not Run Locally (Staging / Production Gated)
- Live `kind` / Kubernetes / OpenShift cluster deployment (no `kind`, `kubectl`, or OpenShift cluster on host).
- Live paid LLM / OpenAI-compatible inference evaluation (requires external credentials and authorization; deterministic fixture model verified in CI).
- Cloud S3 bucket & OIDC IdP integration tests (local FS signed URLs and fail-closed local dev JWT verified locally).
- Container registry publication and deployment to a live cluster.

## Next Action
Promote the built image digest to a staging Kubernetes/OpenShift cluster with external PostgreSQL (WAL PITR), Temporal, OIDC, and S3 when staging credentials and authorization are available.
