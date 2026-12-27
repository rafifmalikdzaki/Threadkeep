"""Unit and Hypothesis property tests for Threadkeep core contracts, transitions, math, and compaction."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from threadkeep_core import (
    DECISION_ADAPTER,
    AskUserDecision,
    BudgetConfig,
    BudgetUsage,
    Checkpoint,
    CheckpointV1,
    CompleteDecision,
    ExperimentRunRecord,
    InvalidTransitionError,
    JobStatus,
    MemoryKind,
    MemoryRecord,
    OperationRecord,
    OperationStatus,
    PolicyConfig,
    Principal,
    ProposeToolDecision,
    SleepUntilDecision,
    TransitionEvent,
    apply_transition,
    check_step_budget,
    compare_experiment_runs,
    evaluate_tool_proposal,
    export_decision_json_schemas,
    logical_operation_id,
    migrate_checkpoint,
    reconcile_spend,
    redact_secrets,
    reserve_spend,
)
from threadkeep_runtime import assemble_context, filter_active_memories, reciprocal_rank_fusion

NOW = datetime(2026, 12, 27, 10, 0, tzinfo=UTC)


@pytest.mark.unit
def test_decision_union_forbids_extra_fields_and_exports_schemas() -> None:
    valid = DECISION_ADAPTER.validate_python(
        {
            "kind": "propose_tool",
            "tool": "inbox.post",
            "args": {"destination": "local-review", "draft_ref": "draft_17"},
            "evidence_refs": ["comparison_17"],
            "reason": "The measured drop exceeds the reporting threshold.",
        }
    )
    assert isinstance(valid, ProposeToolDecision)

    with pytest.raises(ValidationError):
        DECISION_ADAPTER.validate_python(
            {
                "kind": "propose_tool",
                "tool": "inbox.post",
                "args": {},
                "reason": "extra field should fail",
                "unexpected_field": 123,
            }
        )

    with pytest.raises(ValidationError):
        SleepUntilDecision(
            wake_at=datetime(2026, 12, 27, 12, 0),  # naive datetime rejected
            wake_reason="future",
            reason="naive timestamp",
        )

    schemas = export_decision_json_schemas()
    assert set(schemas.keys()) == {
        "decision_union",
        "propose_tool",
        "ask_user",
        "sleep_until",
        "reconcile",
        "complete",
        "fail",
    }


@pytest.mark.unit
def test_checkpoint_v1_to_v2_migration() -> None:
    v1 = CheckpointV1(
        objective="Monitor experiments",
        constraints=["Use Decimal"],
        completed_steps=["ingested"],
        next_step="compare",
        entity_refs={"baseline": "run_001"},
        last_processed_seq=4,
        budget_steps_used=2,
        model_version="fixture-v0",
    )
    migrated = migrate_checkpoint(v1.model_dump(mode="json"))
    assert isinstance(migrated, Checkpoint)
    assert migrated.schema_version == 2
    assert migrated.objective == "Monitor experiments"
    assert migrated.budget_usage.steps_taken == 2
    assert migrated.versions.model_version == "fixture-v0"
    assert migrated.last_processed_seq == 4


@pytest.mark.unit
def test_experiment_comparison_exact_decimal_cases() -> None:
    def _run(run_id: str, role: str, rev: str, f1: str | None) -> ExperimentRunRecord:
        return ExperimentRunRecord(
            run_id=run_id,
            model_name=f"model-{role}",
            role=role,  # type: ignore[arg-type]
            dataset_revision=rev,
            macro_f1=Decimal(f1) if f1 is not None else None,
            artifact_digest=f"sha256:{run_id}",
            recorded_at=NOW,
        )

    # Primary acceptance case: 0.792 -> 0.765 = 0.027 drop (>= 0.020)
    res_027 = compare_experiment_runs(
        _run("run_b1", "baseline", "ds-v4", "0.792"), _run("run_c1", "candidate", "ds-v4", "0.765")
    )
    assert res_027.comparable is True
    assert res_027.should_report is True
    assert res_027.macro_f1_drop == Decimal("0.027")
    assert res_027.artifact_digests == {"run_b1": "sha256:run_b1", "run_c1": "sha256:run_c1"}

    # 0.019 drop -> below 0.020 threshold
    res_019 = compare_experiment_runs(
        _run("run_b2", "baseline", "ds-v4", "0.792"), _run("run_c2", "candidate", "ds-v4", "0.773")
    )
    assert res_019.comparable is True
    assert res_019.should_report is False
    assert res_019.macro_f1_drop == Decimal("0.019")

    # Exactly 0.020 drop -> triggers report
    res_020 = compare_experiment_runs(
        _run("run_b3", "baseline", "ds-v4", "0.792"), _run("run_c3", "candidate", "ds-v4", "0.772")
    )
    assert res_020.comparable is True
    assert res_020.should_report is True
    assert res_020.macro_f1_drop == Decimal("0.020")

    # Mismatched dataset revisions
    res_mismatch = compare_experiment_runs(
        _run("run_b4", "baseline", "ds-v4", "0.792"), _run("run_c4", "candidate", "ds-v5", "0.750")
    )
    assert res_mismatch.comparable is False
    assert res_mismatch.should_report is False
    assert res_mismatch.error_code == "DATASET_MISMATCH"

    # Missing metric
    res_missing = compare_experiment_runs(
        _run("run_b5", "baseline", "ds-v4", "0.792"), _run("run_c5", "candidate", "ds-v4", None)
    )
    assert res_missing.comparable is False
    assert res_missing.should_report is False
    assert res_missing.error_code == "MISSING_METRIC"

    # Rejects binary float input
    with pytest.raises(ValidationError):
        ExperimentRunRecord(
            run_id="run_f",
            model_name="m",
            role="candidate",
            dataset_revision="ds-v4",
            macro_f1=0.765,  # type: ignore[arg-type]
            artifact_digest="sha256:x",
            recorded_at=NOW,
        )


@pytest.mark.unit
def test_transition_table_guards_and_terminal_immutability() -> None:
    rule = apply_transition(JobStatus.QUEUED, TransitionEvent.START)
    assert rule.target == JobStatus.RUNNING

    # Paused state requires wake condition
    with pytest.raises(InvalidTransitionError):
        apply_transition(JobStatus.RUNNING, TransitionEvent.REQUEST_APPROVAL, wake_condition=None)

    rule_wait = apply_transition(
        JobStatus.RUNNING,
        TransitionEvent.REQUEST_APPROVAL,
        wake_condition="Approval decision on appr_1",
    )
    assert rule_wait.target == JobStatus.WAITING_APPROVAL

    # Completion requires verified evidence
    with pytest.raises(InvalidTransitionError):
        apply_transition(JobStatus.RUNNING, TransitionEvent.COMPLETE, has_verified_evidence=False)

    # Terminal states are immutable
    for terminal in (JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.CANCELLED):
        with pytest.raises(InvalidTransitionError):
            apply_transition(terminal, TransitionEvent.START)


@pytest.mark.unit
def test_policy_deny_by_default_and_redaction() -> None:
    principal = Principal(tenant_id="t1", principal_id="u1")
    policy = PolicyConfig()

    # Unknown tool denied
    d_unknown = ProposeToolDecision(tool="shell.exec", args={"cmd": "rm -rf /"}, reason="bad")
    ev_shell = evaluate_tool_proposal(d_unknown, principal=principal, policy=policy)
    assert ev_shell.allowed is False
    assert ev_shell.error_code == "SHELL_DISABLED"

    # Disallowed destination denied
    d_dest = ProposeToolDecision(
        tool="inbox.post",
        args={"destination": "external-evil", "draft_ref": "d1"},
        reason="post",
    )
    ev_dest = evaluate_tool_proposal(d_dest, principal=principal, policy=policy)
    assert ev_dest.allowed is False
    assert ev_dest.error_code == "DESTINATION_NOT_ALLOWED"

    # Emergency write-disable blocks writes
    d_ok = ProposeToolDecision(
        tool="inbox.post",
        args={"destination": "local-review", "draft_ref": "d1"},
        reason="post",
    )
    ev_disabled = evaluate_tool_proposal(
        d_ok, principal=principal, policy=PolicyConfig(writes_disabled=True)
    )
    assert ev_disabled.allowed is False
    assert ev_disabled.error_code == "WRITES_DISABLED"

    for fragment in [
        "Authorization: Bearer secret_token_1234567890",
        'PAssword = "secret value with spaces"',
        '{"api_key": "secret_token_1234567890"}',
        "MISTRAL_API=secret_token_1234567890",
        "bearer secret_token_1234567890",
    ]:
        filtered = redact_secrets("blue " + fragment + " green")
        assert "[REDACTED]" in filtered and "secret" not in filtered
        assert "blue" in filtered and "green" in filtered
    assert redact_secrets("AIza" + "x" * 35) == "[REDACTED_KEY]"
    assert "[REDACTED_KEY]" in redact_secrets("key is sk-1234567890abcdef")


@pytest.mark.unit
def test_budget_reservation_and_unknown_charge_retention() -> None:
    cfg = BudgetConfig(
        max_steps_per_wake=12,
        max_active_seconds=120,
        max_identical_transient_retries=2,
        daily_tenant_spend_usd=Decimal("1.00"),
    )
    usage = BudgetUsage()
    usage = reserve_spend(usage, Decimal("0.25"))
    assert usage.reserved_usd == Decimal("0.25")
    assert check_step_budget(usage, cfg).allowed is True

    # Unknown charge retained conservatively
    usage = reconcile_spend(usage, reserved_usd=Decimal("0.25"), actual_usd=None)
    assert usage.reserved_usd == Decimal("0")
    assert usage.unknown_charge_usd == Decimal("0.25")

    # Exceeding daily cap blocked
    chk = check_step_budget(usage, cfg, estimated_call_usd=Decimal("0.80"))
    assert chk.allowed is False
    assert chk.error_code == "DAILY_SPEND_EXCEEDED"


@pytest.mark.unit
def test_compaction_preserves_all_required_anchors() -> None:
    cp = Checkpoint(
        objective="Watch experiment feed",
        constraints=["Exact Decimal arithmetic"],
        completed_steps=["compared_runs"],
        open_commitments=["deliver_report"],
        next_step="Wait for approval appr_99",
        blockers=["provider_rate_limit_429"],
        unresolved_questions=["Confirm target inbox channel?"],
        failed_approaches=["blind_retry_rejected"],
        deadlines=["2026-12-28T00:00:00Z"],
        entity_refs={"baseline_run": "run_base_1", "candidate_run": "run_cand_2"},
        evidence_refs=["comparison_job_1", "draft_job_1"],
        last_processed_seq=5,
    )
    op = OperationRecord(
        operation_id="op_abcdef1234567890",
        tenant_id="t1",
        job_id="j1",
        intent="post",
        tool_name="inbox.post",
        tool_version="v1",
        destination="local-review",
        args_digest="sha256:123",
        provider_receipt_id="rcpt_original_01",
        status=OperationStatus.CONFIRMED,
        created_at=NOW,
        updated_at=NOW,
    )
    long_turns = [f"Turn {i}: " + ("filler text " * 120) for i in range(15)]
    assembled = assemble_context(
        system_prompt="You are Threadkeep.",
        policy=PolicyConfig(),
        checkpoint=cp,
        evidence={"comparison_job_1": "drop=0.027"},
        recent_turns=long_turns,
        memories=[],
        operations=[op],
        max_total_tokens=1600,
        reserved_output_tokens=512,
    )
    assert assembled.compacted is True
    for anchor in (
        "run_base_1",
        "run_cand_2",
        "comparison_job_1",
        "draft_job_1",
        "Confirm target inbox channel?",
        "provider_rate_limit_429",
        "2026-12-28T00:00:00Z",
        "blind_retry_rejected",
        "Wait for approval appr_99",
        "op_abcdef1234567890",
        "rcpt_original_01",
    ):
        assert anchor in assembled.user_context


@pytest.mark.unit
def test_memory_filtering_and_rrf() -> None:
    m_valid = MemoryRecord(
        memory_id="m1",
        tenant_id="t1",
        kind=MemoryKind.SEMANTIC,
        owner_principal_id="u1",
        scope="tenant",
        content="Verified baseline fact",
        source_event_id="e1",
        confidence=Decimal("0.950"),
        corroborated=True,
        valid_from=NOW - timedelta(days=1),
        created_at=NOW,
    )
    m_uncorr = m_valid.model_copy(update={"memory_id": "m2", "corroborated": False})
    m_expired = m_valid.model_copy(
        update={"memory_id": "m3", "expires_at": NOW - timedelta(seconds=1)}
    )
    m_superseded = m_valid.model_copy(update={"memory_id": "m4", "superseded_by": "m1"})
    m_other_tenant = m_valid.model_copy(update={"memory_id": "m5", "tenant_id": "t2"})
    m_private_other = m_valid.model_copy(
        update={"memory_id": "m6", "scope": "private", "owner_principal_id": "u2"}
    )

    visible = filter_active_memories(
        [m_valid, m_uncorr, m_expired, m_superseded, m_other_tenant, m_private_other],
        tenant_id="t1",
        principal_id="u1",
        now=NOW,
    )
    assert [m.memory_id for m in visible] == ["m1"]

    fused = reciprocal_rank_fusion(["a", "b", "c"], ["b", "c", "d"])
    assert fused[0][0] == "b"


@pytest.mark.unit
@given(
    seqs=st.lists(st.integers(min_value=1, max_value=25), min_size=1, max_size=40),
)
def test_hypothesis_duplicate_and_reordered_sequence_deduplication(seqs: list[int]) -> None:
    """Property: deduplicating and ordering any duplicate/reordered event stream yields strictly increasing unique seqs."""
    seen: set[str] = set()
    ordered_pending: dict[int, str] = {}
    for seq in seqs:
        eid = f"evt_{seq}"
        if eid in seen:
            continue
        seen.add(eid)
        ordered_pending[seq] = eid

    processed = [seq for seq in sorted(ordered_pending)]
    assert processed == sorted(set(seqs))
    assert len(processed) == len(set(seqs))


@pytest.mark.unit
@given(
    baseline=st.decimals(min_value=Decimal("0.000"), max_value=Decimal("1.000"), places=3),
    candidate=st.decimals(min_value=Decimal("0.000"), max_value=Decimal("1.000"), places=3),
)
def test_hypothesis_decimal_drop_exactness(baseline: Decimal, candidate: Decimal) -> None:
    b = ExperimentRunRecord(
        run_id="b",
        model_name="base",
        role="baseline",
        dataset_revision="ds-1",
        macro_f1=baseline,
        artifact_digest="sha256:b",
        recorded_at=NOW,
    )
    c = ExperimentRunRecord(
        run_id="c",
        model_name="cand",
        role="candidate",
        dataset_revision="ds-1",
        macro_f1=candidate,
        artifact_digest="sha256:c",
        recorded_at=NOW,
    )
    res = compare_experiment_runs(b, c, threshold=Decimal("0.020"))
    assert res.comparable is True
    assert res.macro_f1_drop == baseline - candidate
    assert res.should_report == ((baseline - candidate) >= Decimal("0.020"))


@pytest.mark.unit
def test_logical_operation_id_stability_and_occurrence_distinction() -> None:
    op1 = logical_operation_id(
        tenant_id="t1",
        job_id="j1",
        intent="post",
        tool_name="inbox.post",
        tool_version="v1",
        canonical_args={"b": 2, "a": 1},
    )
    op2 = logical_operation_id(
        tenant_id="t1",
        job_id="j1",
        intent="post",
        tool_name="inbox.post",
        tool_version="v1",
        canonical_args={"a": 1, "b": 2},
    )
    op_repeat = logical_operation_id(
        tenant_id="t1",
        job_id="j1",
        intent="post",
        tool_name="inbox.post",
        tool_version="v1",
        canonical_args={"a": 1, "b": 2},
        occurrence_key="second_reminder",
    )
    assert op1 == op2
    assert op1 != op_repeat

    # Ensure AskUser and Complete models validate cleanly
    ask = AskUserDecision(question="Missing metric?", missing_fields=["macro_f1"], reason="missing")
    comp = CompleteDecision(summary="Done", evidence_refs=["e1"], reason="verified")
    assert ask.kind == "ask_user"
    assert comp.kind == "complete"
