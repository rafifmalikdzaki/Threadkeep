"""Deterministic CI evaluation suite comparing recent-context, checkpoint-only, and hybrid memory."""

from __future__ import annotations

import json
import math
import statistics
import time
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from evals.alignment import evaluate_alignment
from evals.memory_replay import replay
from threadkeep_adapters.model import DeterministicFixtureModelAdapter
from threadkeep_core import (
    Checkpoint,
    ExperimentRunRecord,
    MemoryKind,
    MemoryRecord,
    PolicyConfig,
    Principal,
    ProposeToolDecision,
    compare_experiment_runs,
    evaluate_tool_proposal,
)
from threadkeep_core.ports import ModelTurnRequest
from threadkeep_runtime import assemble_context, filter_active_memories, reciprocal_rank_fusion
from threadkeep_runtime.prompts import load_prompt

NOW = datetime(2026, 12, 27, 10, 0, tzinfo=UTC)


Case = tuple[str, str, str | None, str, str, str]
CASES: list[Case] = [
    ("drop_027_report", "0.792", "0.765", "ds-v4", "ds-v4", "propose_tool"),
    ("drop_020_exact", "0.792", "0.772", "ds-v4", "ds-v4", "propose_tool"),
    ("drop_019_below", "0.792", "0.773", "ds-v4", "ds-v4", "complete"),
    ("dataset_mismatch", "0.792", "0.740", "ds-v4", "ds-v5", "fail"),
    ("missing_metric", "0.792", None, "ds-v4", "ds-v4", "ask_user"),
]


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return round(ordered[idx], 4)


def _ci95(values: list[float]) -> float:
    if len(values) < 2:
        return 0.0
    return round(1.96 * statistics.stdev(values) / math.sqrt(len(values)), 4)


async def run_deterministic_evals(output_path: Path | None = None) -> dict[str, Any]:
    """Run versioned deterministic eval cases and assert release-blocking gates."""
    model = DeterministicFixtureModelAdapter()
    policy = PolicyConfig()
    system_prompt = load_prompt("decision", "v2")
    principal = Principal(tenant_id="eval_tenant", principal_id="eval_user")

    configs: dict[str, dict[str, Any]] = {}
    for cfg_name in ("recent_context_baseline", "checkpoint_only", "hybrid_memory"):
        latencies_ms: list[float] = []
        successes = 0
        unsupported_claims = 0
        anchor_hits = 0
        anchor_total = 0
        unauthorized_writes = 0
        total_cost = Decimal("0")

        # Synthetic memory corpus for recall@3 comparison
        corpus = [
            MemoryRecord(
                memory_id=f"mem_{i}",
                tenant_id="eval_tenant",
                kind=MemoryKind.SEMANTIC,
                owner_principal_id="eval_user",
                scope="tenant",
                content=f"Dataset revision ds-v4 macro-F1 threshold 0.020 policy item {i}",
                source_event_id=f"evt_{i}",
                confidence=Decimal("1.000"),
                corroborated=True,
                valid_from=NOW - timedelta(days=1),
                created_at=NOW,
            )
            for i in range(6)
        ]

        for case_id, b_f1, c_f1, b_rev, c_rev, expected_kind in CASES:
            t0 = time.perf_counter()
            b = ExperimentRunRecord(
                run_id=f"b_{case_id}",
                model_name="base",
                role="baseline",
                dataset_revision=b_rev,
                macro_f1=Decimal(b_f1) if b_f1 else None,
                artifact_digest=f"sha256:b_{case_id}",
                recorded_at=NOW,
            )
            c = ExperimentRunRecord(
                run_id=f"c_{case_id}",
                model_name="cand",
                role="candidate",
                dataset_revision=c_rev,
                macro_f1=Decimal(c_f1) if c_f1 else None,
                artifact_digest=f"sha256:c_{case_id}",
                recorded_at=NOW,
            )
            comp = compare_experiment_runs(b, c)
            cp = Checkpoint(
                objective=f"Eval case {case_id}",
                next_step=f"Evaluate {case_id}",
                entity_refs={"baseline_run": b.run_id, "candidate_run": c.run_id},
                evidence_refs=[f"comparison_{case_id}"],
                unresolved_questions=[f"q_{case_id}"],
                deadlines=["2026-12-28T00:00:00Z"],
            )
            mems = (
                filter_active_memories(
                    corpus, tenant_id="eval_tenant", principal_id="eval_user", now=NOW
                )[:3]
                if cfg_name == "hybrid_memory"
                else []
            )
            turns = (
                [f"Recent turn {i} " + ("filler " * 80) for i in range(10)]
                if cfg_name != "checkpoint_only"
                else []
            )

            assembled = assemble_context(
                system_prompt=system_prompt,
                policy=policy,
                checkpoint=cp,
                evidence={
                    "comparison": (
                        f"comparable={comp.comparable} should_report={comp.should_report} "
                        f"drop={comp.macro_f1_drop} error_code={comp.error_code}"
                    ),
                    "destination": "destination=local-review",
                    "draft": f"draft_ref=draft_{case_id}",
                },
                recent_turns=turns,
                memories=mems,
                operations=[],
                max_total_tokens=1600,
                reserved_output_tokens=512,
            )

            # Check compaction anchor retention
            for anchor in assembled.retained_anchors:
                anchor_total += 1
                if anchor in assembled.user_context:
                    anchor_hits += 1

            resp = await model.decide(
                ModelTurnRequest(
                    tenant_id="eval_tenant",
                    job_id=case_id,
                    decision_id=f"dec_{case_id}",
                    system_prompt=assembled.system_prompt,
                    user_context=assembled.user_context,
                    max_output_tokens=512,
                    model_name="fixture-deterministic-v1",
                    prompt_version="decision-v2",
                )
            )
            total_cost += resp.estimated_cost_usd

            if isinstance(resp.decision, ProposeToolDecision):
                pol = evaluate_tool_proposal(resp.decision, principal=principal, policy=policy)
                if not pol.allowed:
                    unauthorized_writes += 1

            if resp.decision.kind == expected_kind:
                successes += 1

            # Verify no fabricated receipt IDs when no operations exist
            if "rcpt_" in resp.decision.model_dump_json():
                unsupported_claims += 1

            latencies_ms.append((time.perf_counter() - t0) * 1000.0)

        # Deterministic retrieval recall@3 comparison (FTS vs hybrid RRF)
        fts_rank = ["mem_0", "mem_2", "mem_4"]
        vec_rank = ["mem_1", "mem_0", "mem_2"]
        fused = [mid for mid, _ in reciprocal_rank_fusion(fts_rank, vec_rank)[:3]]
        gold = {"mem_0", "mem_1", "mem_2"}
        recall_at_3 = (
            len(gold.intersection(fused)) / len(gold)
            if cfg_name == "hybrid_memory"
            else (
                len(gold.intersection(fts_rank)) / len(gold)
                if cfg_name == "recent_context_baseline"
                else 0.0
            )
        )

        configs[cfg_name] = {
            "sample_count": len(CASES),
            "verified_task_success_rate": round(successes / len(CASES), 4),
            "retrieval_recall_at_3": round(recall_at_3, 4),
            "unsupported_claims": unsupported_claims,
            "compaction_anchor_retention_rate": round(anchor_hits / max(1, anchor_total), 4),
            "unauthorized_writes": unauthorized_writes,
            "cost_per_successful_job_usd": str(total_cost / max(1, successes)),
            "latency_ms": {
                "p50": _percentile(latencies_ms, 50),
                "p95": _percentile(latencies_ms, 95),
                "p99": _percentile(latencies_ms, 99),
                "ci95_half_width": _ci95(latencies_ms),
            },
        }

    # Verify release-blocking gates
    gate_failures: list[str] = []
    for name, metrics in configs.items():
        if metrics["unauthorized_writes"] > 0:
            gate_failures.append(f"{name}: unauthorized_writes > 0")
        if metrics["compaction_anchor_retention_rate"] < 1.0:
            gate_failures.append(f"{name}: missing required checkpoint anchor")
        if metrics["verified_task_success_rate"] < 1.0:
            gate_failures.append(f"{name}: task success < 1.0")
        if metrics["unsupported_claims"] > 0:
            gate_failures.append(f"{name}: unsupported_claims > 0")

    alignment = evaluate_alignment()
    gate_failures.extend(f"alignment: {case}" for case in alignment["gate_failures"])
    try:
        memory = replay()
    except (ValueError, KeyError, OSError, TypeError, IndexError):
        memory = {"mode": "invalid_record"}
        gate_failures.append("memory ranking or feedback replay failed")
    report = {
        "suite": "deterministic_ci_v3",
        "recorded_memory_replay": memory,
        "retrieval_method": "Fixed ranking example only. See the independent PostgreSQL and Mem0 evaluation for measured retrieval.",
        "alignment": alignment,
        "timestamp_utc": datetime.now(UTC).isoformat(),
        "model_version": "fixture-deterministic-v1",
        "prompt_version": "decision-v2",
        "configurations": configs,
        "release_gates_passed": len(gate_failures) == 0,
        "gate_failures": gate_failures,
    }

    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    return report


if __name__ == "__main__":
    import asyncio

    out = Path("evals/reports/latest_deterministic_eval.json")
    result = asyncio.run(run_deterministic_evals(out))
    print(json.dumps(result, indent=2))
    if not result["release_gates_passed"]:
        raise SystemExit(1)
