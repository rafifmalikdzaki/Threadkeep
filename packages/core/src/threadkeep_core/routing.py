"""Operator choices and frozen, non-secret model identities for job decisions."""

from __future__ import annotations

from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

ModelId = Literal[
    "fixture", "mistral-nano", "mistral-flash", "gemini", "gemini-medium", "openai-compatible"
]


class DecisionChoice(BaseModel):
    """Public input. URLs, prices, model names and credentials are server-controlled."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    primary: ModelId
    fallback: ModelId | None = None
    economy: StrictBool = True
    use_memory: StrictBool = False

    @model_validator(mode="after")
    def valid_pair(self) -> Self:
        if self.primary == "fixture" and self.use_memory:
            raise ValueError("Offline job decisions cannot use shared memory.")
        if self.fallback is not None and (
            self.primary == self.fallback or "fixture" in {self.primary, self.fallback}
        ):
            raise ValueError("A fallback requires two different live models.")
        return self


class DecisionTarget(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: ModelId
    provider: Literal["fixture", "gemini", "mistral", "openai_compatible"]
    name: str = Field(min_length=1, max_length=200)
    thinking: Literal["minimal", "low", "medium", "high"] | None = None


class DecisionRoute(BaseModel):
    """Persist exact model names and thinking levels, never provider secrets."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    primary: DecisionTarget
    fallback: DecisionTarget | None = None
    economy: bool = True
    use_memory: bool = False

    def choice(self) -> DecisionChoice:
        return DecisionChoice(
            primary=self.primary.id,
            fallback=self.fallback.id if self.fallback else None,
            economy=self.economy,
            use_memory=self.use_memory,
        )

    @property
    def targets(self) -> tuple[DecisionTarget, ...]:
        return (self.primary, self.fallback) if self.fallback else (self.primary,)

    @property
    def live(self) -> bool:
        return self.primary.provider != "fixture"
