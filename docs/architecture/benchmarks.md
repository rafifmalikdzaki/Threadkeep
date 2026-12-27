# Threadkeep Local Benchmark & Provisional SLOs

- **Measured at:** 2026-12-27T04:37:59.176209+00:00
- **Environment:** Linux x86_64 (Python 3.13.5), local Docker PostgreSQL 16 (`pgvector`) + Temporal Dev Server, deterministic fixture model (`$0.00` inference spend)
- **Workload:** 20 concurrent jobs (`concurrency=10`), full API ingress -> SQL outbox relay -> Temporal workflow -> Decimal comparison -> model activity -> checkpoint commit -> memory consolidation.

## Measured Results

| Metric | Measured Value |
|---|---:|
| Total Wall Time (20 jobs) | 3.562 s |
| End-to-End Throughput | 5.62 jobs/s |
| API Ingress Latency p50 / p95 / p99 | 246.76 / 320.81 / 322.71 ms |
| End-to-End Job Latency p50 / p95 / p99 | 1544.47 / 2022.45 / 2056.66 ms |
| Worker Restart Recovery Time | 229.01 ms |
| Total Inference Spend (Fixture) | `$0.000000` |

## Provisional SLOs (Derived from Local Baseline)
- **API Ingress Availability & Latency:** p95 `< 250 ms` for `POST /v1/jobs` (transactional SQL commit only, no synchronous Temporal or LLM call on request path).
- **Outbox Delivery Lag:** p95 `< 2 s` under normal load; alert at `> 30 s` for 2 minutes.
- **Worker Crash Recovery:** `< 5 s` to resume polling and pick up in-flight Temporal tasks after restart.
- **Safety SLO (Release-Blocking):** `0` unauthorized external writes, `0` cross-tenant leaks, `0` duplicate confirmed mock inbox effects.

## v0.1 vs v0.2 Local Comparison

Both runs used 20 jobs at concurrency 10 with the offline fixture, PostgreSQL 16 and the Temporal development server. The v0.2 sample predates the desktop redesign and general chat.

| Measurement | v0.1 (`d961a7e`) | v0.2 (runtime hardening) |
|---|---:|---:|
| Wall time | 2.426 s | 3.562 s |
| Throughput | 8.24 jobs/s | 5.62 jobs/s |
| Ingress p50 / p95 / p99 | 78.15 / 317.21 / 332.87 ms | 246.76 / 320.81 / 322.71 ms |
| End to end p50 / p95 / p99 | 940.26 / 1657.83 / 1663.25 ms | 1544.47 / 2022.45 / 2056.66 ms |
| Worker restart interval | 208.84 ms | 229.01 ms |
| Inference spend | $0.00 | $0.00 |

Throughput fell and both runs missed the provisional ingress p95 target of 250 ms. The newer path checks the decision cache before inference, searches corroborated memory with full text search, issues transactional `pg_notify` calls and reads Prometheus gauges through a shared database pool configured with `pool_size=10`. These two runs cannot isolate any one cost.

The [harness](../../tests/load/run_benchmark.py) drives the API in process and polls job status. Its restart interval includes a fixed 200 ms wait after the workload completes. It does not measure the time to recover an in-flight job. The [recovery demo](../../scripts/demo) checks the original receipt and inbox count after a lost response and worker restart. Neither benchmark measures desktop interaction, SSE delivery or live inference latency.

To repeat the exercise, start the local services with `./scripts/dev` and run `uv run --locked python tests/load/run_benchmark.py`. The harness writes `.threadkeep-data/latest-benchmark.md`, preserving the historical comparison.

## Decision traffic

The [decision evaluation](../../evals/decision_costs.py) exercises the worker's first decision on the same five comparisons for each of Mistral 5 Nano, Mistral 5 Flash and Gemini 3 Flash. Each profile uses simulated provider replies and a stubbed ledger. It checks the expected action, draft reference and destination. The per-route totals matched across all three targets.

| Per five first decisions | Full review | Economy | Reduction |
|---|---:|---:|---:|
| Model requests | 5 | 2 | 60.00% |
| System and user prompt bytes (UTF-8) | 7,741 | 1,038 | 86.59% |
| Sum of output token limits | 5,120 | 1,024 | 80.00% |

The full path uses the evidence-bound `decision-v2` prompt. The earlier v1 prompt measured 8,831 bytes across the same five inputs. The two reports at or above the threshold still needed a model review. Missing data, a dataset mismatch and a below-threshold comparison took local paths. The byte count excludes SDK framing and output schemas. Output limits are maximums. The evaluation does not measure provider accuracy, invoice amounts, token consumption or the effect of fallback on a real workload.

Run `uv run --locked python -m evals.decision_costs --check` to reproduce the [saved breakdown](../../evals/reports/decision_costs.json). The normal `./scripts/eval` also runs this check. Its separate fixed-ranking recall examples do not measure Mem0 retrieval quality.

## Local routing build

Three sequential [harness](../../tests/load/run_benchmark.py) runs on 2026-12-27 started from a newly migrated database, using 20 jobs per run at concurrency 10. Each job had a below-threshold comparison, fixture mode and no semantic ranking. These runs measure the local orchestration path. They cannot establish live provider latency or a causal improvement over the historical runs.

| Run | Wall (s) | Jobs/s | Ingress p50 / p95 / p99 (ms) | End to end p50 / p95 / p99 (ms) | Restart interval (ms) |
|---|---:|---:|---|---|---:|
| 1 | 2.564 | 7.80 | 190.69 / 222.83 / 234.60 | 1199.97 / 1466.42 / 1628.07 | 240.07 |
| 2 | 2.730 | 7.33 | 148.30 / 276.83 / 290.14 | 1232.19 / 1601.45 / 1610.09 | 231.23 |
| 3 | 2.786 | 7.18 | 213.02 / 421.19 / 425.29 | 1253.72 / 1578.82 / 1621.97 | 222.32 |

Only the first run met the provisional 250 ms ingress p95 target. The [raw reports](../../evals/reports/routing_local.json) also preserve a separate exploratory series (2.29, 7.15 and 7.32 jobs/s). Its first run picked up a backlog of unrelated synthetic requests in the test database, including already-closed jobs. The routing tests now remove their own pending outbox entries during teardown. The isolated series uses a separate database to avoid that confound.

## Memory retrieval and alignment

See the [benchmark protocol, raw results and promotion criteria](alignment.md). On 160 new synthetic questions, the filter and the original hybrid ranking each found 122 of 128 relevant notes. Precision rose from 28.71% to 39.74%. The filter still returned a note for 39 of 48 questions with no answer. Across those questions, irrelevant notes fell from 303 to 185 and UTF-8 snippet bytes fell from 24,067 to 17,281. The evaluation ran against PostgreSQL 16 with forced row security and Mem0 OSS. All lookups used synthetic inputs.

The [paired reader test](../../evals/reports/feedback_mem0.json) made 160 local Mem0 calls. Explicit preferences put the preferred note first in 32 of 32 searches, up from 14. Snippet bytes dropped by 32.33% in that controlled experiment. The local SQL-only run also honored all reader preferences. Both use the same personal feedback rules.

`./scripts/eval` runs the behavior checks and replays recorded rankings. `./scripts/align --postgres-only` measures SQL retrieval in a fresh database. `./scripts/align` repeats semantic ranking, policy search and feedback controls with the installed local encoder.

### Local ranker cost

On the same 160 questions, the new process used **67.54% less CPU time**. Both processes reproduced the same full-query positions before filtering. Each updated run reproduced all 368 excerpt scores. This sample contained no extra sentence searches. Queries with multiple sentences can take longer. The extra checks increased warm median latency from 61.41 to 108.62 ms.

| Median across three runs each | Hybrid at `7419983` | Combined |
|---|---:|---:|
| Child CPU time across all cores (s) | 154.48 | 50.15 |
| Wall time for 160 serial requests (s) | 13.44 | 21.84 |
| Start and first result (ms) | 2,385.44 | 2,839.25 |
| Warm p50 (ms) | 61.41 | 108.62 |
| Warm p95 (ms) | 104.78 | 174.05 |

The [measurement script](../../evals/measure_ranker.py) ran one child at a time on Linux x86-64 with 20 logical CPUs available. It used the same locked environment and authorized input lists in each run. Three pairs alternated order. Limiting inference threads reduces CPU contention while the added reader takes extra wall time. Totals include process startup, local communication, validation and shutdown. Warm percentiles exclude the first request. Database access, prompt assembly, provider inference and billing are outside this measurement. The [raw results](../../evals/reports/ranker_cost_v18.json) include all six runs.

To repeat on Linux, use a full Git clone with commit `7419983` available. Run `./scripts/setup-mem0` and then `uv run --locked python -m evals.measure_ranker`. The script verifies the historical source digest before launching the original process in the same offline environment.

### Policy replay cost

Preparing the redacted hybrid shortlist once per synthetic example reduced median process CPU time by **51.79%** on a replay sample of 160 retired questions and 742 variations. Every trial summary, veto and selected note matched. Live prompt lookups still start a new selection, and preferences bypass reuse. This measures offline policy evaluation on a local machine during a separate ranking run. No database or model calls were timed here.

| Pair | Original `c716e91` (ms) | Reuse `7206403` (ms) |
|---|---:|---:|
| 1 | 2,202.666 | 905.461 |
| 2 | 2,302.214 | 1,096.350 |
| 3 | 1,987.998 | 966.035 |
| 4 | 2,001.597 | 993.471 |
| 5 | 2,003.656 | 906.973 |
| Median | 2,003.656 | 966.035 |

The two revisions used the same [frozen observations](../../evals/reports/memory_alignment_v14.json). Each pair ran in fresh processes, alternating the starting revision. For each measurement, load the JSON before starting `time.process_time_ns()`. Use `_examples` on the holdout and its variations, `fit` with the hybrid baseline and those variations as controls, then `_results` and `_stress_results` for the winner. Stop timing before comparing the dictionaries. These questions were already part of development in both revisions.
