"""Read an explicitly activated, local desktop retrieval policy at startup."""

from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path
from typing import Literal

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
