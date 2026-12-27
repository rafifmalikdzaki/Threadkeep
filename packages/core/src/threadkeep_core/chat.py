"""Public chat data contracts. A suggestion never grants execution authority."""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator


class ChatData(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ChatModelOption(ChatData):
    id: str
    name: str
    provider: Literal["fixture", "mistral", "gemini", "openai_compatible"]
    live: bool


class ChatMessage(ChatData):
    message: str = Field(min_length=1, max_length=12000, pattern=r"^[^\x00]+$")
    model_id: str = Field(default="fixture", min_length=1, max_length=80)
    intent: Literal["chat", "draft"] = "chat"
    use_memory: StrictBool = False

    @model_validator(mode="after")
    def separate_drafts(self) -> ChatMessage:
        if self.intent == "draft" and self.use_memory:
            raise ValueError("Provide comparison inputs directly. Drafts cannot use saved notes.")
        return self


Score = Annotated[Decimal, Field(ge=0, le=1, allow_inf_nan=False)]


class JobDraft(ChatData):
    """Only suggestions, reviewed and submitted separately via normal job ingress."""

    dataset_revision: str | None = Field(default=None, max_length=120)
    baseline_macro_f1: Score | None = None
    candidate_macro_f1: Score | None = None
    threshold: Score | None = None


class ChatText(ChatData):
    text: str = Field(min_length=1, max_length=32000, pattern=r"^[^\x00]+$")


class ChatReply(ChatText):
    draft: JobDraft | None = None


class JobEvidence(ChatData):
    job_id: str
    revision: int
    status: str
    approval: str | None = None
    operation: str | None = None
    destination: str | None = None
    receipt_id: str | None = None
    comparison_ref: str | None = None
    comparison_digest: str | None = None
    comparable: bool | None = None
    dataset_revision: str | None = None
    baseline_macro_f1: Decimal | None = None
    candidate_macro_f1: Decimal | None = None
    macro_f1_drop: Decimal | None = None
    threshold: Decimal | None = None
    should_report: bool | None = None
    error_code: str | None = None


class Exchange(ChatData):
    message: str
    answer: str


class MemorySnippet(ChatData):
    id: str
    text: str = Field(max_length=320)


class ChatContext(ChatData):
    message: str
    intent: Literal["chat", "draft"]
    history: list[Exchange]
    evidence: JobEvidence | None = None
    untrusted_memory: list[MemorySnippet] | None = Field(default=None, max_length=3)


class ChatResult(ChatData):
    reply: ChatReply
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    estimated_cost_usd: Decimal | None = None


class ChatModel(Protocol):
    async def reply(self, context: ChatContext) -> ChatResult: ...
