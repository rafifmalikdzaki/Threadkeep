# Threadkeep Local Benchmark & Provisional SLOs

- **Measured at:** 2026-12-27T04:06:55.914913+00:00
- **Environment:** Linux x86_64 (Python 3.13.5), local Docker PostgreSQL 16 (`pgvector`) + Temporal Dev Server, deterministic fixture model (`$0.00` inference spend)
- **Workload:** 20 concurrent jobs (`concurrency=10`), full API ingress -> SQL outbox relay -> Temporal workflow -> Decimal comparison -> model activity -> checkpoint commit -> memory consolidation.

## Measured Results

| Metric | Measured Value |
|---|---:|
| Total Wall Time (20 jobs) | 2.426 s |
| End-to-End Throughput | 8.24 jobs/s |
| API Ingress Latency p50 / p95 / p99 | 78.15 / 317.21 / 332.87 ms |
| End-to-End Job Latency p50 / p95 / p99 | 940.26 / 1657.83 / 1663.25 ms |
| Worker Restart Recovery Time | 208.84 ms |
| Total Inference Spend (Fixture) | `$0.000000` |

## Provisional SLOs (Derived from Local Baseline)
- **API Ingress Availability & Latency:** p95 `< 250 ms` for `POST /v1/jobs` (transactional SQL commit only, no synchronous Temporal or LLM call on request path).
- **Outbox Delivery Lag:** p95 `< 2 s` under normal load; alert at `> 30 s` for 2 minutes.
- **Worker Crash Recovery:** `< 5 s` to resume polling and pick up in-flight Temporal tasks after restart.
- **Safety SLO (Release-Blocking):** `0` unauthorized external writes, `0` cross-tenant leaks, `0` duplicate confirmed mock inbox effects.
