# Threadkeep Implementation Progress & Resumption Record

- **Current Milestone:** Milestone 5 Complete (All locally verifiable milestones M1–M5 implemented and verified)
- **Date:** 2026-12-27
- **Python / uv:** CPython `3.13.5` / `uv 0.13.7`

## Milestone Verification Summary

| Milestone | Scope | Status | Key Evidence |
|---|---|---|---|
| **M1** | Workspace, CI, contracts, Alembic + PostgreSQL RLS, API->Relay->Temporal->Checkpoint vertical slice, restart recovery, `Continue-As-New` | **Verified** | `uv lock --check`, `uv sync --locked --all-packages --all-groups`, `alembic upgrade head`, AST import boundary tests, isolated wheel build (`uv build --all-packages`), `test_recorded_history_replay_and_continue_as_new_with_signals` |
| **M2** | Operation ledger, fencing tokens, DB-clock approvals, idempotent & non-idempotent mock inbox providers, Experiment-Monitor acceptance scenario | **Verified** | `./scripts/demo` PASS (`0.792 -> 0.765 = 0.027` Decimal drop, worker restart, lost response after commit, duplicate event -> 1 inbox item + original receipt + completed timeline); edge cases (`0.019`, `0.020`, mismatch, missing metric, non-idempotent reconciliation) |
| **M3** | Narrow Pydantic AI activity adapter, versioned prompts, anchor-preserving compaction, memory (FTS + flagged `pgvector` RRF + deletion), schedules, budgets, deterministic evals | **Verified** | `./scripts/eval` (`release_gates_passed: true`, 1.0 task success, 1.0 compaction anchor retention, 0 unauthorized writes, 0 unsupported claims; `evals/reports/latest_deterministic_eval.json`) |
| **M4** | Full operator API + resumable SSE + OpenAPI + Typer/Rich CLI, Hypothesis & fault injection suite, OTel/Prometheus/Grafana observability profile, RLS pooled isolation, local load benchmark | **Verified** | `pytest -q` (`27 passed in 6.09s`, 0 warnings); `docs/architecture/benchmarks.md` (`8.24 jobs/s` at concurrency=10, worker recovery `208.84 ms`); `docs/architecture/openapi.json` & `decision-schemas.json` |
| **M5** | Multi-stage production `Dockerfile` (read-only rootfs, arbitrary UID), GitHub Actions CI + SBOM/Trivy, Helm chart, local Postgres DR drill, future child-workflow design, full `README.md` | **Verified (Local)** | `docker build` (`sha256:e2d932f03e9cf1d68a208beb0399696c7a5c986e532cd9e0b89b00f528d49199`) + `--read-only --user 123456:0` smoke test; `alpine/helm:3.17.1 lint` & `template` (0 failed); local Postgres DR drill (`RTO = 2736 ms`) |

## Verified Commands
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
- GitHub Actions remote workflow execution & container registry push (no remote push without explicit authorization).

## Next Action
Promote the built image digest to a staging Kubernetes/OpenShift cluster with external PostgreSQL (WAL PITR), Temporal, OIDC, and S3 when staging credentials and authorization are available.
