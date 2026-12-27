"""Deterministic policy evaluation, deny-by-default tool authorization, and redaction."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from threadkeep_core.models import Principal, ProposeToolDecision, StrictModel


class PolicyConfig(StrictModel):
    policy_version: str = "policy-v1"
    writes_disabled: bool = False
    allow_arbitrary_shell: bool = False
    allowed_tools: frozenset[str] = frozenset(
        {
            "experiment.compare",
            "draft.create",
            "inbox.post",
        }
    )
    approval_required_tools: frozenset[str] = frozenset({"inbox.post"})
    allowed_destinations: frozenset[str] = frozenset({"local-review", "local-staging-inbox"})


@dataclass(frozen=True, slots=True)
class PolicyEvaluation:
    allowed: bool
    requires_approval: bool
    reason: str
    error_code: str | None = None


_BEARER = re.compile(r"(?i)\bBearer[ \t]+[A-Za-z0-9._~+/=-]+")
_NAMED_SECRET = re.compile(
    r"""(?i)(api[_-]?key|token|secret|password|authorization|mistral_api)["']?\s*[:=]\s*"""
    r"""(?:"[^"\r\n]*"|'[^'\r\n]*'|[^\s'",}]+)"""
)
_PROVIDER_KEY = re.compile(r"\b(?:sk-[A-Za-z0-9_-]{12,}|AIza[A-Za-z0-9_-]{24,})\b")


def redact_secrets(text: str) -> str:
    """Best-effort filtering for previews, audit summaries and recalled context."""
    # Strip the token first. Matching only "Authorization: Bearer" leaves its value behind.
    redacted = _BEARER.sub("Bearer [REDACTED]", text)
    redacted = _NAMED_SECRET.sub(r"\1=[REDACTED]", redacted)
    return _PROVIDER_KEY.sub("[REDACTED_KEY]", redacted)


def evaluate_tool_proposal(
    decision: ProposeToolDecision,
    *,
    principal: Principal,
    policy: PolicyConfig,
    expected_resource_version: int | None = None,
    actual_resource_version: int | None = None,
) -> PolicyEvaluation:
    """Deterministically authorize a model tool proposal. Deny by default."""
    tool = decision.tool

    if tool.startswith("shell.") and not policy.allow_arbitrary_shell:
        return PolicyEvaluation(
            allowed=False,
            requires_approval=False,
            reason="Arbitrary shell execution is disabled by policy.",
            error_code="SHELL_DISABLED",
        )

    if tool not in policy.allowed_tools:
        return PolicyEvaluation(
            allowed=False,
            requires_approval=False,
            reason=f"Tool '{tool}' is not in the allowlist (deny by default).",
            error_code="TOOL_NOT_ALLOWED",
        )

    if "jobs:write" not in principal.scopes:
        return PolicyEvaluation(
            allowed=False,
            requires_approval=False,
            reason="Principal lacks 'jobs:write' permission scope.",
            error_code="INSUFFICIENT_SCOPE",
        )

    if (
        expected_resource_version is not None
        and actual_resource_version is not None
        and expected_resource_version != actual_resource_version
    ):
        return PolicyEvaluation(
            allowed=False,
            requires_approval=False,
            reason=(
                f"Resource version conflict: expected {expected_resource_version}, "
                f"actual {actual_resource_version}."
            ),
            error_code="RESOURCE_VERSION_CONFLICT",
        )

    requires_approval = tool in policy.approval_required_tools
    if requires_approval:
        if policy.writes_disabled:
            return PolicyEvaluation(
                allowed=False,
                requires_approval=True,
                reason="Emergency write-disable switch is active; external writes are blocked.",
                error_code="WRITES_DISABLED",
            )
        destination = str(decision.args.get("destination", "")).strip()
        if not destination:
            return PolicyEvaluation(
                allowed=False,
                requires_approval=True,
                reason="External write proposal must specify a non-empty destination.",
                error_code="MISSING_DESTINATION",
            )
        if destination not in policy.allowed_destinations:
            return PolicyEvaluation(
                allowed=False,
                requires_approval=True,
                reason=f"Destination '{destination}' is outside allowed outbound destinations.",
                error_code="DESTINATION_NOT_ALLOWED",
            )

    return PolicyEvaluation(
        allowed=True,
        requires_approval=requires_approval,
        reason="Authorized by deterministic policy.",
    )


def redact_dict(payload: dict[str, Any]) -> dict[str, Any]:
    """Return a shallowly redacted copy of a dict suitable for approval preview."""
    out: dict[str, Any] = {}
    for k, v in payload.items():
        if any(tok in k.lower() for tok in ("secret", "token", "password", "api_key")):
            out[k] = "[REDACTED]"
        elif isinstance(v, str):
            out[k] = redact_secrets(v)
        elif isinstance(v, dict):
            out[k] = redact_dict(v)
        else:
            out[k] = v
    return out
