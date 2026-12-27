"""Explicit, deterministic job state transition table and guards."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from threadkeep_core.models import TERMINAL_JOB_STATUSES, JobStatus


class TransitionEvent(StrEnum):
    START = "start"
    REQUEST_USER_INPUT = "request_user_input"
    USER_INPUT_RECEIVED = "user_input_received"
    REQUEST_APPROVAL = "request_approval"
    APPROVAL_APPROVED = "approval_approved"
    APPROVAL_DENIED = "approval_denied"
    APPROVAL_EXPIRED = "approval_expired"
    ENTER_SLEEP = "enter_sleep"
    TIMER_FIRED = "timer_fired"
    EFFECT_UNKNOWN = "effect_unknown"
    RECONCILED_CONFIRMED = "reconciled_confirmed"
    RECONCILED_FAILED = "reconciled_failed"
    COMPLETE = "complete"
    FAIL = "fail"
    CANCEL = "cancel"


@dataclass(frozen=True, slots=True)
class TransitionRule:
    source: JobStatus
    event: TransitionEvent
    target: JobStatus
    wake_rule: str
    durable_writes: tuple[str, ...]
    requires_wake_condition: bool = False
    requires_evidence: bool = False


class InvalidTransitionError(ValueError):
    """Raised when a job transition violates the state table or guards."""

    def __init__(self, source: JobStatus, event: TransitionEvent, detail: str) -> None:
        super().__init__(f"Illegal transition {source.value} --({event.value})--> : {detail}")
        self.source = source
        self.event = event
        self.detail = detail


_RULES: tuple[TransitionRule, ...] = (
    # From QUEUED
    TransitionRule(
        source=JobStatus.QUEUED,
        event=TransitionEvent.START,
        target=JobStatus.RUNNING,
        wake_rule="Immediate workflow execution",
        durable_writes=("jobs.status", "timeline_events"),
    ),
    TransitionRule(
        source=JobStatus.QUEUED,
        event=TransitionEvent.CANCEL,
        target=JobStatus.CANCELLED,
        wake_rule="Terminal (never wakes)",
        durable_writes=("jobs.status", "timeline_events", "outbox_events"),
    ),
    # From RUNNING
    TransitionRule(
        source=JobStatus.RUNNING,
        event=TransitionEvent.REQUEST_USER_INPUT,
        target=JobStatus.WAITING_USER,
        wake_rule="Wakes on authenticated user input event for this job",
        durable_writes=("jobs.status", "jobs.wake_condition", "checkpoints", "timeline_events"),
        requires_wake_condition=True,
    ),
    TransitionRule(
        source=JobStatus.RUNNING,
        event=TransitionEvent.REQUEST_APPROVAL,
        target=JobStatus.WAITING_APPROVAL,
        wake_rule="Wakes on approval decision (approved/denied) or approval expiry timer",
        durable_writes=(
            "jobs.status",
            "jobs.wake_condition",
            "approvals",
            "operations",
            "checkpoints",
            "timeline_events",
        ),
        requires_wake_condition=True,
    ),
    TransitionRule(
        source=JobStatus.RUNNING,
        event=TransitionEvent.ENTER_SLEEP,
        target=JobStatus.SLEEPING,
        wake_rule="Wakes on durable Temporal timer or relevant external feed event",
        durable_writes=("jobs.status", "jobs.wake_condition", "checkpoints", "timeline_events"),
        requires_wake_condition=True,
    ),
    TransitionRule(
        source=JobStatus.RUNNING,
        event=TransitionEvent.EFFECT_UNKNOWN,
        target=JobStatus.RECONCILING,
        wake_rule="Wakes on provider receipt confirmation or restricted operator reconciliation",
        durable_writes=(
            "jobs.status",
            "jobs.wake_condition",
            "operations",
            "checkpoints",
            "timeline_events",
            "outbox_events",
        ),
        requires_wake_condition=True,
    ),
    TransitionRule(
        source=JobStatus.RUNNING,
        event=TransitionEvent.COMPLETE,
        target=JobStatus.COMPLETED,
        wake_rule="Terminal (never wakes)",
        durable_writes=("jobs.status", "checkpoints", "timeline_events", "outbox_events"),
        requires_evidence=True,
    ),
    TransitionRule(
        source=JobStatus.RUNNING,
        event=TransitionEvent.FAIL,
        target=JobStatus.FAILED,
        wake_rule="Terminal (never wakes)",
        durable_writes=("jobs.status", "checkpoints", "timeline_events", "outbox_events"),
    ),
    TransitionRule(
        source=JobStatus.RUNNING,
        event=TransitionEvent.CANCEL,
        target=JobStatus.CANCELLED,
        wake_rule="Terminal (never wakes)",
        durable_writes=("jobs.status", "checkpoints", "timeline_events", "outbox_events"),
    ),
    # From WAITING_USER
    TransitionRule(
        source=JobStatus.WAITING_USER,
        event=TransitionEvent.USER_INPUT_RECEIVED,
        target=JobStatus.RUNNING,
        wake_rule="Resumes decision loop with new user evidence",
        durable_writes=("jobs.status", "jobs.wake_condition", "timeline_events"),
    ),
    TransitionRule(
        source=JobStatus.WAITING_USER,
        event=TransitionEvent.CANCEL,
        target=JobStatus.CANCELLED,
        wake_rule="Terminal (never wakes)",
        durable_writes=("jobs.status", "timeline_events", "outbox_events"),
    ),
    # From WAITING_APPROVAL
    TransitionRule(
        source=JobStatus.WAITING_APPROVAL,
        event=TransitionEvent.APPROVAL_APPROVED,
        target=JobStatus.RUNNING,
        wake_rule="Resumes to dispatch authorized operation",
        durable_writes=(
            "jobs.status",
            "jobs.wake_condition",
            "approvals",
            "operations",
            "timeline_events",
        ),
    ),
    TransitionRule(
        source=JobStatus.WAITING_APPROVAL,
        event=TransitionEvent.APPROVAL_DENIED,
        target=JobStatus.RUNNING,
        wake_rule="Resumes to record denial and choose next step or finish",
        durable_writes=(
            "jobs.status",
            "jobs.wake_condition",
            "approvals",
            "operations",
            "timeline_events",
        ),
    ),
    TransitionRule(
        source=JobStatus.WAITING_APPROVAL,
        event=TransitionEvent.APPROVAL_EXPIRED,
        target=JobStatus.RUNNING,
        wake_rule="Resumes to record expiry and require fresh approval if still needed",
        durable_writes=(
            "jobs.status",
            "jobs.wake_condition",
            "approvals",
            "operations",
            "timeline_events",
        ),
    ),
    TransitionRule(
        source=JobStatus.WAITING_APPROVAL,
        event=TransitionEvent.CANCEL,
        target=JobStatus.CANCELLED,
        wake_rule="Terminal (never wakes)",
        durable_writes=("jobs.status", "timeline_events", "outbox_events"),
    ),
    # From SLEEPING
    TransitionRule(
        source=JobStatus.SLEEPING,
        event=TransitionEvent.TIMER_FIRED,
        target=JobStatus.RUNNING,
        wake_rule="Resumes decision loop on durable timer",
        durable_writes=("jobs.status", "jobs.wake_condition", "timeline_events"),
    ),
    TransitionRule(
        source=JobStatus.SLEEPING,
        event=TransitionEvent.USER_INPUT_RECEIVED,
        target=JobStatus.RUNNING,
        wake_rule="Resumes early on relevant external event",
        durable_writes=("jobs.status", "jobs.wake_condition", "timeline_events"),
    ),
    TransitionRule(
        source=JobStatus.SLEEPING,
        event=TransitionEvent.CANCEL,
        target=JobStatus.CANCELLED,
        wake_rule="Terminal (never wakes)",
        durable_writes=("jobs.status", "timeline_events", "outbox_events"),
    ),
    # From RECONCILING
    TransitionRule(
        source=JobStatus.RECONCILING,
        event=TransitionEvent.RECONCILED_CONFIRMED,
        target=JobStatus.RUNNING,
        wake_rule="Resumes with confirmed external receipt",
        durable_writes=("jobs.status", "jobs.wake_condition", "operations", "timeline_events"),
    ),
    TransitionRule(
        source=JobStatus.RECONCILING,
        event=TransitionEvent.RECONCILED_FAILED,
        target=JobStatus.FAILED,
        wake_rule="Terminal (never wakes)",
        durable_writes=("jobs.status", "operations", "timeline_events", "outbox_events"),
    ),
    TransitionRule(
        source=JobStatus.RECONCILING,
        event=TransitionEvent.CANCEL,
        target=JobStatus.CANCELLED,
        wake_rule="Terminal (never wakes); in-flight effect remains audited",
        durable_writes=("jobs.status", "timeline_events", "outbox_events"),
    ),
)

TRANSITION_TABLE: dict[tuple[JobStatus, TransitionEvent], TransitionRule] = {
    (rule.source, rule.event): rule for rule in _RULES
}


def apply_transition(
    current_status: JobStatus,
    event: TransitionEvent,
    *,
    wake_condition: str | None = None,
    has_verified_evidence: bool = False,
) -> TransitionRule:
    """Validate and return the transition rule for (current_status, event)."""
    if current_status in TERMINAL_JOB_STATUSES:
        raise InvalidTransitionError(
            current_status,
            event,
            "Terminal jobs are immutable; create a linked retry job instead.",
        )

    rule = TRANSITION_TABLE.get((current_status, event))
    if rule is None:
        raise InvalidTransitionError(current_status, event, "Event not permitted in current state")

    if rule.requires_wake_condition and not (wake_condition and wake_condition.strip()):
        raise InvalidTransitionError(
            current_status,
            event,
            "Paused/waiting transitions must explain what will wake the job",
        )

    if rule.requires_evidence and not has_verified_evidence:
        raise InvalidTransitionError(
            current_status,
            event,
            "Completed jobs require at least one verified evidence reference",
        )

    return rule
