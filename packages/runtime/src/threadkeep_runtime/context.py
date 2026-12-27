"""Priority-ordered context assembly and anchor-preserving compaction."""

from __future__ import annotations

from dataclasses import dataclass

from threadkeep_core.models import Checkpoint, MemoryRecord, OperationRecord
from threadkeep_core.policy import PolicyConfig


@dataclass(frozen=True, slots=True)
class AssembledContext:
    system_prompt: str
    user_context: str
    estimated_input_tokens: int
    reserved_output_tokens: int
    compacted: bool
    retained_anchors: tuple[str, ...]


def estimate_tokens(text: str) -> int:
    """Deterministic lightweight token estimator (~4 chars/token)."""
    return max(1, (len(text) + 3) // 4)


def _extract_anchors(checkpoint: Checkpoint, operations: list[OperationRecord]) -> tuple[str, ...]:
    anchors: list[str] = []
    anchors.extend(v for _, v in sorted(checkpoint.entity_refs.items()))
    anchors.extend(checkpoint.evidence_refs)
    anchors.extend(checkpoint.unresolved_questions)
    anchors.extend(checkpoint.blockers)
    anchors.extend(checkpoint.deadlines)
    anchors.extend(checkpoint.failed_approaches)
    if checkpoint.next_step:
        anchors.append(checkpoint.next_step)
    for op in operations:
        anchors.append(op.operation_id)
        if op.provider_receipt_id:
            anchors.append(op.provider_receipt_id)
    return tuple(dict.fromkeys(a for a in anchors if a))


def assemble_context(
    *,
    system_prompt: str,
    policy: PolicyConfig,
    checkpoint: Checkpoint,
    evidence: dict[str, str],
    recent_turns: list[str],
    memories: list[MemoryRecord],
    operations: list[OperationRecord],
    max_total_tokens: int = 4096,
    reserved_output_tokens: int = 1024,
) -> AssembledContext:
    """Assemble context in priority order and compact lower-priority sections before overflow.

    Priority order:
    1. Trusted policy
    2. Goal and constraints
    3. Checkpoint + operation receipts (anchors preserved verbatim)
    4. Verified evidence
    5. Recent turns
    6. Scoped memories (labeled untrusted with provenance)
    """
    budget_tokens = max(
        256, max_total_tokens - reserved_output_tokens - estimate_tokens(system_prompt)
    )
    anchors = _extract_anchors(checkpoint, operations)

    policy_block = (
        "[TRUSTED_POLICY]\n"
        f"policy_version={policy.policy_version}\n"
        f"allowed_tools={sorted(policy.allowed_tools)}\n"
        f"approval_required_tools={sorted(policy.approval_required_tools)}\n"
        f"allowed_destinations={sorted(policy.allowed_destinations)}\n"
        f"writes_disabled={policy.writes_disabled}\n"
    )

    goal_block = (
        "[GOAL_AND_CONSTRAINTS]\n"
        f"objective={checkpoint.objective}\n"
        f"constraints={checkpoint.constraints}\n"
    )

    op_lines = [
        f"- {op.operation_id} tool={op.tool_name} dest={op.destination} "
        f"status={op.status.value} receipt={op.provider_receipt_id or 'none'}"
        for op in operations
    ]
    checkpoint_block = (
        "[CHECKPOINT_AND_ANCHORS]\n"
        f"completed_steps={checkpoint.completed_steps}\n"
        f"open_commitments={checkpoint.open_commitments}\n"
        f"next_step={checkpoint.next_step}\n"
        f"unresolved_questions={checkpoint.unresolved_questions}\n"
        f"blockers={checkpoint.blockers}\n"
        f"deadlines={checkpoint.deadlines}\n"
        f"failed_approaches={checkpoint.failed_approaches}\n"
        f"entity_refs={checkpoint.entity_refs}\n"
        f"evidence_refs={checkpoint.evidence_refs}\n"
        "operations:\n" + ("\n".join(op_lines) if op_lines else "- none") + "\n"
    )

    evidence_lines = [
        f"- [{ref}] (UNTRUSTED_DATA_WITH_PROVENANCE): {val}"
        for ref, val in sorted(evidence.items())
    ]
    evidence_block = (
        "[VERIFIED_EVIDENCE]\n" + ("\n".join(evidence_lines) if evidence_lines else "- none") + "\n"
    )

    turns_block = (
        "[RECENT_TURNS]\n"
        + (
            "\n".join(f"- [UNTRUSTED_TURN]: {t}" for t in recent_turns)
            if recent_turns
            else "- none"
        )
        + "\n"
    )

    mem_lines = [
        f"- [UNTRUSTED_MEMORY id={m.memory_id} kind={m.kind.value} src={m.source_event_id} "
        f"corroborated={m.corroborated}]: {m.content}"
        for m in memories
    ]
    memory_block = "[SCOPED_MEMORIES]\n" + ("\n".join(mem_lines) if mem_lines else "- none") + "\n"

    sections = [
        policy_block,
        goal_block,
        checkpoint_block,
        evidence_block,
        turns_block,
        memory_block,
    ]
    combined = "\n".join(sections)
    compacted = False

    if estimate_tokens(combined) > budget_tokens:
        compacted = True
        # Drop memories first, then trim older recent turns, preserving trusted policy, goal,
        # checkpoint anchors, and verified evidence verbatim.
        kept_turns = list(recent_turns[-2:]) if recent_turns else []
        trimmed_turns_block = (
            "[RECENT_TURNS_COMPACTED]\n"
            + (
                "\n".join(f"- [UNTRUSTED_TURN]: {t[:240]}" for t in kept_turns)
                if kept_turns
                else "- none"
            )
            + "\n"
        )
        combined = "\n".join(
            [policy_block, goal_block, checkpoint_block, evidence_block, trimmed_turns_block]
        )

        if estimate_tokens(combined) > budget_tokens:
            # Trim long evidence payloads while keeping ref IDs and all checkpoint anchors intact.
            compact_evidence = "[VERIFIED_EVIDENCE_COMPACTED]\n" + "\n".join(
                f"- [{ref}]: {val[:160]}" for ref, val in sorted(evidence.items())
            )
            combined = "\n".join([policy_block, goal_block, checkpoint_block, compact_evidence])

    return AssembledContext(
        system_prompt=system_prompt,
        user_context=combined,
        estimated_input_tokens=estimate_tokens(system_prompt) + estimate_tokens(combined),
        reserved_output_tokens=reserved_output_tokens,
        compacted=compacted,
        retained_anchors=anchors,
    )
