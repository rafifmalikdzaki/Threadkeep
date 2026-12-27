"""Compare provider requests on the existing five fixtures. No DB, provider, or keys required."""

from __future__ import annotations

import argparse
import asyncio
import json
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

from evals.run_evals import CASES, NOW, Case
from threadkeep_adapters.attempts import Claim, Step
from threadkeep_adapters.config import ThreadkeepSettings
from threadkeep_adapters.routing import resolve_route
from threadkeep_core import Checkpoint, ExperimentRunRecord, compare_experiment_runs
from threadkeep_core.models import (
    AskUserDecision,
    CompleteDecision,
    Decision,
    FailDecision,
    ProposeToolDecision,
)
from threadkeep_core.ports import ModelTurnRequest, ModelTurnResponse
from threadkeep_core.routing import DecisionChoice
from threadkeep_worker.decisions import DecisionRunner

REPORT = Path(__file__).parent / "reports" / "decision_costs.json"


async def measure(case: Case, primary: str, economy: bool) -> dict[str, Any]:
    name, base, candidate, revision, second, expected = case
    comparison = compare_experiment_runs(
        ExperimentRunRecord(
            run_id="baseline",
            role="baseline",
            model_name="base",
            dataset_revision=revision,
            macro_f1=Decimal(base),
            artifact_digest="sha256:base",
            recorded_at=NOW,
        ),
        ExperimentRunRecord(
            run_id="candidate",
            role="candidate",
            model_name="candidate",
            dataset_revision=second,
            macro_f1=Decimal(candidate) if candidate else None,
            artifact_digest="sha256:candidate",
            recorded_at=NOW,
        ),
    )
    cfg = ThreadkeepSettings(
        enable_live_decisions=True, gemini_api_key="offline", mistral_api_key="offline"
    )
    route = resolve_route(cfg, DecisionChoice(primary=primary, economy=economy))
    checkpoint = Checkpoint(
        objective="Compare macro-F1 and request approval for a regression.",
        next_step="Inspect incoming evidence and evaluate acceptance criteria.",
    )
    draft = "draft_job_" + ("0" * 32) + "_" + ("1" * 64)
    destination = "local-review"
    summary = {
        "comparison": f"comparable={comparison.comparable} should_report={comparison.should_report} drop={comparison.macro_f1_drop} error_code={comparison.error_code} reason={comparison.reason}",
        "destination": f"destination={destination}",
    }
    if comparison.should_report:
        summary["draft"] = f"draft_ref={draft} digest=sha256:" + "2" * 64

    # The runner, local rules, validation, full and compact prompts are production code.
    # Substitute only persistence and provider I/O. This cannot score provider quality.
    repo = MagicMock(
        database=None,
        get_decision=AsyncMock(return_value=None),
        decision_state=AsyncMock(return_value=(checkpoint, route, "owner", [])),
    )
    runner = DecisionRunner(cfg, repo)
    requests: list[ModelTurnRequest] = []

    async def reply(request: ModelTurnRequest) -> ModelTurnResponse:
        requests.append(request)
        choices: dict[str, Decision] = {
            "ask_user": AskUserDecision(
                question="Supply the missing score.", reason="Metric missing."
            ),
            "complete": CompleteDecision(
                summary="Below threshold.", evidence_refs=["comparison"], reason="No alert."
            ),
            "fail": FailDecision(
                error_code="DATASET_MISMATCH",
                summary="Incompatible datasets.",
                reason="Revision mismatch.",
            ),
            "propose_tool": ProposeToolDecision(
                tool="inbox.post",
                args={"draft_ref": draft, "destination": destination},
                evidence_refs=["comparison", draft],
                reason="Threshold reached.",
            ),
        }
        return ModelTurnResponse(
            decision=choices[expected],
            model_version=request.model_name,
            input_tokens=0,
            output_tokens=0,
            estimated_cost_usd=Decimal(0),
            usage_known=False,
        )

    async def finish(
        step: Step, *, result: ModelTurnResponse | None = None, **kwargs: Any
    ) -> dict[str, Any]:
        assert result is not None, kwargs
        return {
            "decision": result.decision.model_dump(mode="json"),
            "model_version": result.model_version,
        }

    runner.ledger = MagicMock(claim=AsyncMock(return_value=Claim("claimed", "test")), finish=finish)
    with patch(
        "threadkeep_worker.decisions.target_model", return_value=SimpleNamespace(decide=reply)
    ):
        result = await runner.run(
            {
                "tenant_id": "offline",
                "job_id": name,
                "decision_id": name + ":step1",
                "step_index": 1,
                "comparison": comparison.model_dump(mode="json"),
                "destination": destination,
                "draft_ref": draft if comparison.should_report else None,
                "evidence_summary": summary,
            }
        )
    assert result["decision"]["kind"] == expected
    if expected == "propose_tool":
        assert result["decision"]["args"] == {"destination": destination, "draft_ref": draft}
    return {
        "case": name,
        "kind": expected,
        "requests": len(requests),
        "prompt_bytes": sum(
            len(req.system_prompt.encode()) + len(req.user_context.encode()) for req in requests
        ),
        "output_token_limit": sum(req.max_output_tokens for req in requests),
    }


async def evaluate() -> dict[str, Any]:
    profiles: dict[str, Any] = {}
    for mode in ("full", "economy"):
        rows = [await measure(case, "mistral-nano", mode == "economy") for case in CASES]
        for model in ("gemini", "mistral-flash"):
            assert rows == [await measure(case, model, mode == "economy") for case in CASES]
        profiles[mode] = {
            "totals": {
                k: sum(row[k] for row in rows)
                for k in ("requests", "prompt_bytes", "output_token_limit")
            },
            "cases": rows,
        }
    full = profiles["full"]["totals"]
    economy = profiles["economy"]["totals"]
    assert economy["requests"] == 2 and full["requests"] == 5
    return {
        "sample_count_per_route": len(CASES),
        "routes": ["mistral-nano", "mistral-flash", "gemini"],
        "method": "First decisions only. Simulated replies and storage. Per-route totals are identical. UTF-8 system and user prompt bytes exclude SDK schemas. Output limits are caps. No measured model accuracy, billed tokens or dollar savings.",
        "profiles": profiles,
        "reduction_percent": {
            key: str(
                ((Decimal(total - economy[key]) * 100) / Decimal(total)).quantize(Decimal("0.01"))
            )
            for key, total in full.items()
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="Check the recorded measurements without writing files.",
    )
    args = parser.parse_args()
    report = asyncio.run(evaluate())
    if args.check:
        if json.loads(REPORT.read_text()) != report:
            raise SystemExit(
                "Decision traffic changed. Re-run the evaluation and review the report."
            )
    else:
        REPORT.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report["reduction_percent"]))
