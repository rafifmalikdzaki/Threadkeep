"""Deterministic Decimal experiment comparison for the Threadkeep acceptance scenario."""

from __future__ import annotations

from decimal import Decimal

from threadkeep_core.models import ExperimentComparisonResult, ExperimentRunRecord

DEFAULT_DROP_THRESHOLD = Decimal("0.020")


def compare_experiment_runs(
    baseline: ExperimentRunRecord | None,
    candidate: ExperimentRunRecord | None,
    *,
    threshold: Decimal = DEFAULT_DROP_THRESHOLD,
) -> ExperimentComparisonResult:
    """Compare baseline and candidate macro-F1 using exact Decimal arithmetic.

    Never invents missing metrics and rejects mismatched dataset revisions.
    """
    if baseline is None or candidate is None:
        missing = []
        if baseline is None:
            missing.append("baseline")
        if candidate is None:
            missing.append("candidate")
        return ExperimentComparisonResult(
            comparable=False,
            should_report=False,
            baseline_run_id=baseline.run_id if baseline else None,
            candidate_run_id=candidate.run_id if candidate else None,
            threshold=threshold,
            reason=f"Missing required experiment run record(s): {', '.join(missing)}.",
            error_code="MISSING_RUN",
        )

    digests = {
        baseline.run_id: baseline.artifact_digest,
        candidate.run_id: candidate.artifact_digest,
    }

    if baseline.dataset_revision != candidate.dataset_revision:
        return ExperimentComparisonResult(
            comparable=False,
            should_report=False,
            baseline_run_id=baseline.run_id,
            candidate_run_id=candidate.run_id,
            dataset_revision=None,
            baseline_macro_f1=baseline.macro_f1,
            candidate_macro_f1=candidate.macro_f1,
            threshold=threshold,
            artifact_digests=digests,
            reason=(
                f"Dataset revision mismatch: baseline={baseline.dataset_revision} "
                f"vs candidate={candidate.dataset_revision}. Refusing comparison."
            ),
            error_code="DATASET_MISMATCH",
        )

    if baseline.macro_f1 is None or candidate.macro_f1 is None:
        missing_metrics = []
        if baseline.macro_f1 is None:
            missing_metrics.append(f"baseline({baseline.run_id}).macro_f1")
        if candidate.macro_f1 is None:
            missing_metrics.append(f"candidate({candidate.run_id}).macro_f1")
        return ExperimentComparisonResult(
            comparable=False,
            should_report=False,
            baseline_run_id=baseline.run_id,
            candidate_run_id=candidate.run_id,
            dataset_revision=baseline.dataset_revision,
            baseline_macro_f1=baseline.macro_f1,
            candidate_macro_f1=candidate.macro_f1,
            threshold=threshold,
            artifact_digests=digests,
            reason=(
                f"Missing macro_f1 measurement(s): {', '.join(missing_metrics)}. "
                "Cannot compute drop without fabricating metrics."
            ),
            error_code="MISSING_METRIC",
        )

    drop = baseline.macro_f1 - candidate.macro_f1
    should_report = drop >= threshold
    if should_report:
        reason = (
            f"Macro-F1 dropped by {drop:.3f} absolute "
            f"(baseline {baseline.macro_f1:.3f} -> candidate {candidate.macro_f1:.3f} "
            f"on dataset {baseline.dataset_revision}), meeting threshold {threshold:.3f}."
        )
    else:
        reason = (
            f"Macro-F1 delta is {drop:.3f} absolute "
            f"(baseline {baseline.macro_f1:.3f} -> candidate {candidate.macro_f1:.3f} "
            f"on dataset {baseline.dataset_revision}), below reporting threshold {threshold:.3f}."
        )

    return ExperimentComparisonResult(
        comparable=True,
        should_report=should_report,
        baseline_run_id=baseline.run_id,
        candidate_run_id=candidate.run_id,
        dataset_revision=baseline.dataset_revision,
        baseline_macro_f1=baseline.macro_f1,
        candidate_macro_f1=candidate.macro_f1,
        macro_f1_drop=drop,
        threshold=threshold,
        artifact_digests=digests,
        reason=reason,
    )
