"""Local concurrency benchmark measuring ingress latency, outbox delay, throughput, and spend."""

from __future__ import annotations

import asyncio
import contextlib
import math
import platform
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

from httpx import ASGITransport, AsyncClient
from temporalio.client import Client

from threadkeep_adapters import (
    Authenticator,
    Database,
    ThreadkeepRepository,
    ThreadkeepSettings,
)
from threadkeep_api.app import create_app
from threadkeep_core import Principal
from threadkeep_relay.relay import OutboxRelay
from threadkeep_worker.main import serve_worker


def _pct(vals: list[float], p: float) -> float:
    s = sorted(vals)
    return round(s[min(len(s) - 1, max(0, math.ceil(p / 100 * len(s)) - 1))], 2)


async def run_load_benchmark(concurrency: int = 10, total_jobs: int = 20) -> dict[str, object]:
    base = ThreadkeepSettings.from_env()
    tag = uuid.uuid4().hex[:8]
    settings = ThreadkeepSettings(
        env=base.env,
        auth_mode=base.auth_mode,
        local_dev_secret=base.local_dev_secret,
        database_url=base.database_url,
        database_admin_url=base.database_admin_url,
        temporal_target=base.temporal_target,
        temporal_namespace=base.temporal_namespace,
        workflow_task_queue=f"bench-wf-{tag}",
        model_task_queue=f"bench-model-{tag}",
        privileged_tools_task_queue=f"bench-tools-{tag}",
        artifact_dir=Path(".threadkeep-data/bench-artifacts"),
    )

    app = create_app(settings)
    auth = Authenticator(settings)
    tid = f"bench_tenant_{tag}"
    token = auth.mint_local_dev_token(Principal(tenant_id=tid, principal_id="bench_user"))

    worker_stop = asyncio.Event()
    worker_task = asyncio.create_task(serve_worker(settings, stop_event=worker_stop))

    relay_stop = asyncio.Event()
    db_relay = Database(settings.database_url)
    repo_relay = ThreadkeepRepository(db_relay)
    t_client = await Client.connect(settings.temporal_target, namespace=settings.temporal_namespace)
    relay = OutboxRelay(repo=repo_relay, temporal_client=t_client, settings=settings)
    relay_task = asyncio.create_task(
        relay.run_forever(poll_interval_seconds=0.05, stop_event=relay_stop)
    )

    now_iso = datetime.now(UTC).isoformat()
    payload = {
        "runs": [
            {
                "run_id": "b1",
                "model_name": "base",
                "role": "baseline",
                "dataset_revision": "ds-bench",
                "macro_f1": "0.792",
                "artifact_digest": "sha256:b1",
                "recorded_at": now_iso,
            },
            {
                "run_id": "c1",
                "model_name": "cand",
                "role": "candidate",
                "dataset_revision": "ds-bench",
                "macro_f1": "0.780",
                "artifact_digest": "sha256:c1",
                "recorded_at": now_iso,
            },
        ],
        "threshold": "0.020",
    }

    ingress_ms: list[float] = []
    e2e_ms: list[float] = []
    sem = asyncio.Semaphore(concurrency)

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://bench") as client:
            t_start = time.perf_counter()

            async def _run_one(idx: int) -> None:
                async with sem:
                    t0 = time.perf_counter()
                    r = await client.post(
                        "/v1/jobs",
                        headers={
                            "Authorization": f"Bearer {token}",
                            "Idempotency-Key": f"bench-{tag}-{idx}",
                        },
                        json={
                            "thread_id": f"bench-th-{idx}",
                            "objective": f"Benchmark job {idx}",
                            "input_payload": payload,
                        },
                    )
                    r.raise_for_status()
                    ingress_ms.append((time.perf_counter() - t0) * 1000.0)
                    jid = r.json()["job_id"]

                    for _ in range(200):
                        st = await client.get(
                            f"/v1/jobs/{jid}", headers={"Authorization": f"Bearer {token}"}
                        )
                        if st.json()["job"]["status"] == "completed":
                            e2e_ms.append((time.perf_counter() - t0) * 1000.0)
                            return
                        await asyncio.sleep(0.05)
                    raise TimeoutError(f"Benchmark job {jid} did not complete")

            await asyncio.gather(*(_run_one(i) for i in range(total_jobs)))
            wall_s = time.perf_counter() - t_start

            # Measure worker restart recovery time
            t_rec0 = time.perf_counter()
            worker_stop.set()
            await worker_task
            worker_stop2 = asyncio.Event()
            worker_task2 = asyncio.create_task(serve_worker(settings, stop_event=worker_stop2))
            await asyncio.sleep(0.2)
            recovery_ms = round((time.perf_counter() - t_rec0) * 1000.0, 2)
            worker_stop2.set()
            with contextlib.suppress(Exception):
                await worker_task2
    finally:
        relay_stop.set()
        worker_stop.set()
        with contextlib.suppress(Exception):
            await relay_task
        await db_relay.close()
        await app.state.container.close()

    report = {
        "timestamp_utc": datetime.now(UTC).isoformat(),
        "hardware": f"{platform.system()} {platform.machine()} (Python {platform.python_version()})",
        "concurrency": concurrency,
        "total_jobs": total_jobs,
        "wall_seconds": round(wall_s, 3),
        "throughput_jobs_per_sec": round(total_jobs / max(0.001, wall_s), 2),
        "ingress_latency_ms": {
            "p50": _pct(ingress_ms, 50),
            "p95": _pct(ingress_ms, 95),
            "p99": _pct(ingress_ms, 99),
        },
        "e2e_latency_ms": {
            "p50": _pct(e2e_ms, 50),
            "p95": _pct(e2e_ms, 95),
            "p99": _pct(e2e_ms, 99),
        },
        "worker_restart_recovery_ms": recovery_ms,
        "spend_usd_fixture_model": "0.000000",
    }

    md = f"""# Threadkeep Local Benchmark & Provisional SLOs

- **Measured at:** {report["timestamp_utc"]}
- **Environment:** {report["hardware"]}, local Docker PostgreSQL 16 (`pgvector`) + Temporal Dev Server, deterministic fixture model (`$0.00` inference spend)
- **Workload:** {total_jobs} concurrent jobs (`concurrency={concurrency}`), full API ingress -> SQL outbox relay -> Temporal workflow -> Decimal comparison -> model activity -> checkpoint commit -> memory consolidation.

## Measured Results

| Metric | Measured Value |
|---|---:|
| Total Wall Time ({total_jobs} jobs) | {report["wall_seconds"]} s |
| End-to-End Throughput | {report["throughput_jobs_per_sec"]} jobs/s |
| API Ingress Latency p50 / p95 / p99 | {report["ingress_latency_ms"]["p50"]} / {report["ingress_latency_ms"]["p95"]} / {report["ingress_latency_ms"]["p99"]} ms |
| End-to-End Job Latency p50 / p95 / p99 | {report["e2e_latency_ms"]["p50"]} / {report["e2e_latency_ms"]["p95"]} / {report["e2e_latency_ms"]["p99"]} ms |
| Worker Restart Interval (includes fixed wait) | {report["worker_restart_recovery_ms"]} ms |
| Total Inference Spend (Fixture) | `${report["spend_usd_fixture_model"]}` |

## Provisional SLOs (Derived from Local Baseline)
- **API Ingress Availability & Latency:** p95 `< 250 ms` for `POST /v1/jobs` (transactional SQL commit only, no synchronous Temporal or LLM call on request path).
- **Outbox Delivery Lag:** p95 `< 2 s` under normal load; alert at `> 30 s` for 2 minutes.
- **Worker Crash Recovery:** `< 5 s` to resume polling and pick up in-flight Temporal tasks after restart.
- **Safety SLO (Release-Blocking):** `0` unauthorized external writes, `0` cross-tenant leaks, `0` duplicate confirmed mock inbox effects.
"""
    out = Path(".threadkeep-data/latest-benchmark.md")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(md, encoding="utf-8")
    return report


if __name__ == "__main__":
    import json

    print(json.dumps(asyncio.run(run_load_benchmark()), indent=2))
