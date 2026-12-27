"""Read an explicitly activated, local desktop retrieval policy at startup."""

from __future__ import annotations

import hashlib
import json
import logging
import re
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from threadkeep_runtime.memory import BASELINE, POLICIES, RecallPolicy

DIRECTORY = Path(".threadkeep-data/alignment")


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    policy: str
    report_sha256: str = Field(pattern="^[0-9a-f]{64}$")

    @field_validator("policy")
    @classmethod
    def known_policy(cls, name: str) -> str:
        if name not in POLICIES:
            raise ValueError("Unknown memory policy.")
        return name


class LocalState(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    version: Literal[1] = 1
    revision: int = Field(default=0, ge=0)
    selections: tuple[Selection, ...] = ()

    @property
    def active(self) -> RecallPolicy:
        return POLICIES[self.selections[-1].policy] if self.selections else BASELINE


def read_state(directory: Path = DIRECTORY) -> LocalState:
    path = directory / "state.json"
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return LocalState()
    state = LocalState.model_validate_json(raw)
    previous = BASELINE.name
    for top in state.selections:
        data = (directory / (top.report_sha256 + ".json")).read_bytes()
        if hashlib.sha256(data).hexdigest() != top.report_sha256:
            raise ValueError("Alignment report checksum mismatch.")
        result = json.loads(data)
        if not (
            isinstance(result, dict)
            and result.get("eligible") is True
            and result.get("backend") == "mem0"
            and result.get("promotion_blocks") == []
            and result.get("alignment_failures") == []
            and isinstance(result.get("feedback"), dict)
            and result["feedback"].get("passed") is True
            and result["feedback"].get("backend") == "mem0"
            and result["feedback"].get("policy") == top.policy
            and result.get("active") == previous
            and result.get("challenger") == top.policy
        ):
            raise ValueError("No matching eligible alignment result.")
        previous = top.policy
    return state


def configured_policy(explicit: str | None, *, desktop: bool) -> RecallPolicy:
    if explicit:
        try:
            return POLICIES[explicit]
        except KeyError as exc:
            raise ValueError("Invalid THREADKEEP_MEMORY_POLICY.") from exc
    if desktop:
        try:
            return read_state().active
        except (ValueError, OSError):
            logging.getLogger(__name__).warning(
                "Local recall profile or report is invalid. Using the default policy."
            )
    return BASELINE


class RecallEvaluation(BaseModel):
    """Only aggregate, closed-schema fields can leave the local evaluation directory."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, allow_inf_nan=False)
    baseline: str
    candidate: str
    feedback_policy: str
    queries: int
    gold: int
    baseline_hits: int
    candidate_hits: int
    baseline_irrelevant: int = Field(ge=0)
    candidate_irrelevant: int = Field(ge=0)
    baseline_precision: str | None = Field(pattern=r"^(?:0\.[0-9]{4}|1\.0000)$")
    candidate_precision: str | None = Field(pattern=r"^(?:0\.[0-9]{4}|1\.0000)$")
    baseline_snippet_bytes: int = Field(ge=0)
    candidate_snippet_bytes: int = Field(ge=0)
    no_match_queries: int = Field(ge=0)
    baseline_abstentions: int = Field(ge=0)
    candidate_abstentions: int = Field(ge=0)
    losses: int
    variation_queries: int = Field(ge=0)
    variation_losses: int = Field(ge=0)
    checks: int
    failed: int
    pairs: int
    preferred_before: int
    preferred_after: int
    feedback_passed: bool
    verdict: Literal["eligible", "unchanged", "rejected"]

    @field_validator("baseline", "candidate", "feedback_policy")
    @classmethod
    def known(cls, name: str) -> str:
        if name not in POLICIES:
            raise ValueError("Unknown policy in local evaluation.")
        return name

    @classmethod
    def from_report(cls, report: dict[str, Any]) -> RecallEvaluation:
        held = report["holdout"]
        feedback = report["feedback"]
        variations = report.get("holdout_stress")
        verdict: Literal["eligible", "unchanged", "rejected"] = "rejected"
        if report["eligible"]:
            verdict = "eligible"
        elif (
            report["active"] == report["challenger"]
            and not report["alignment_failures"]
            and feedback["passed"]
        ):
            verdict = "unchanged"
        return cls(
            baseline=report["active"],
            candidate=report["challenger"],
            queries=held["active"]["queries"],
            gold=held["active"]["relevant_notes"],
            baseline_hits=held["active"]["relevant_selected"],
            candidate_hits=held["challenger"]["relevant_selected"],
            baseline_irrelevant=held["active"]["irrelevant_selected"],
            candidate_irrelevant=held["challenger"]["irrelevant_selected"],
            baseline_precision=held["active"]["precision_at_3"],
            candidate_precision=held["challenger"]["precision_at_3"],
            baseline_snippet_bytes=held["active"]["snippet_bytes"],
            candidate_snippet_bytes=held["challenger"]["snippet_bytes"],
            no_match_queries=held["active"]["no_match_queries"],
            baseline_abstentions=held["active"]["correct_abstentions"],
            candidate_abstentions=held["challenger"]["correct_abstentions"],
            losses=sum(
                1
                for case in held["cases"]
                if (set(case["gold"]) & set(case["active"])) - set(case["challenger"])
            ),
            variation_queries=variations["active"]["queries"] if variations else 0,
            variation_losses=(
                sum(str(reason).endswith(":lost_relevant") for reason in variations["blocks"])
                if variations
                else 0
            ),
            checks=report["alignment_checks"],
            failed=len(report["alignment_failures"]),
            feedback_policy=feedback["policy"],
            pairs=feedback["paired_queries"],
            preferred_before=feedback["before"]["preferred_first"],
            preferred_after=feedback["after"]["preferred_first"],
            feedback_passed=feedback["passed"],
            verdict=verdict,
        )


def read_evaluation(directory: Path = DIRECTORY) -> RecallEvaluation | None:
    try:
        digest = (directory / "latest").read_text().strip()
        if not re.fullmatch("[0-9a-f]{64}", digest):
            return None
        data = (directory / (digest + ".json")).read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            return None
        report = json.loads(data)
        if report["backend"] != "mem0" or report["suite"] not in (
            "memory_alignment_v3",
            "memory_alignment_v4",
            "memory_alignment_v5",
            "memory_alignment_v6",
            "memory_alignment_v7",
            "memory_alignment_v8",
            "memory_alignment_v9",
            "memory_alignment_v10",
            "memory_alignment_v11",
            "memory_alignment_v12",
            "memory_alignment_v13",
            "memory_alignment_v14",
            "memory_alignment_v15",
            "memory_alignment_v16",
            "memory_alignment_v17",
            "memory_alignment_v18",
        ):
            return None
        return RecallEvaluation.from_report(report)
    except (OSError, KeyError, ValueError, TypeError):
        return None
