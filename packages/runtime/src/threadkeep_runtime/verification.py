"""Task-specific verification predicates and postcondition checks."""

from __future__ import annotations

from dataclasses import dataclass

from threadkeep_core.models import (
    CompleteDecision,
    ExperimentComparisonResult,
    OperationRecord,
    OperationStatus,
)


@dataclass(frozen=True, slots=True)
class VerificationOutcome:
    passed: bool
    reason: str
    missing_evidence: tuple[str, ...] = ()


def verify_write_postcondition(operation: OperationRecord | None) -> VerificationOutcome:
    """Require a confirmed status and observable provider receipt for external writes."""
    if operation is None:
        return VerificationOutcome(passed=False, reason="Operation ledger record is missing.")
    if operation.status != OperationStatus.CONFIRMED:
        return VerificationOutcome(
            passed=False,
            reason=f"Operation {operation.operation_id} is in state '{operation.status.value}', not confirmed.",
        )
    if not (operation.provider_receipt_id or "").strip():
        return VerificationOutcome(
            passed=False,
            reason=f"Operation {operation.operation_id} lacks a provider receipt ID.",
        )
    return VerificationOutcome(
        passed=True,
        reason=f"Verified confirmed operation {operation.operation_id} with receipt {operation.provider_receipt_id}.",
    )


def verify_completion_decision(
    decision: CompleteDecision,
    *,
    available_evidence_refs: set[str],
    comparison: ExperimentComparisonResult | None = None,
    operations: list[OperationRecord] | None = None,
) -> VerificationOutcome:
    """Verify completion claims reference real evidence and no unresolved external writes remain."""
    missing = tuple(ref for ref in decision.evidence_refs if ref not in available_evidence_refs)
    if missing:
        return VerificationOutcome(
            passed=False,
            reason=f"Completion cites unknown evidence reference(s): {', '.join(missing)}.",
            missing_evidence=missing,
        )

    if decision.unresolved_items:
        return VerificationOutcome(passed=False, reason="Completion has unresolved items.")
    if comparison is not None and not comparison.comparable:
        return VerificationOutcome(passed=False, reason="The comparison is incomplete.")

    ops = operations or []
    for op in ops:
        if op.status != OperationStatus.REJECTED:
            outcome = verify_write_postcondition(op)
            if not outcome.passed:
                return outcome

    if comparison is not None and comparison.should_report:
        confirmed_posts = [
            op
            for op in ops
            if op.tool_name == "inbox.post" and op.status == OperationStatus.CONFIRMED
        ]
        rejected_posts = [
            op
            for op in ops
            if op.tool_name == "inbox.post" and op.status == OperationStatus.REJECTED
        ]
        if not confirmed_posts and not rejected_posts:
            return VerificationOutcome(
                passed=False,
                reason="Macro-F1 drop met threshold, but inbox report was neither confirmed nor explicitly declined.",
            )

    return VerificationOutcome(passed=True, reason="Completion evidence verified.")
