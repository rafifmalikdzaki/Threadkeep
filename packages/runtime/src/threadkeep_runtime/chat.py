"""Evidence-only fixture and validation for editable experiment suggestions."""

from __future__ import annotations

import re
from decimal import Decimal

from threadkeep_core.chat import ChatContext, ChatReply, ChatResult, JobDraft, JobEvidence

_SCORE = r"(?<![\w.+-])(?:0?\.\d+|1\.0+|[01])(?!\w|\.\d|%)"


def checked_draft(context: ChatContext, suggestion: JobDraft | None = None) -> JobDraft:
    """Reject novel quantities. A provider may map existing values to fields, never invent them."""
    source = "\n".join([*(pair.message for pair in context.history), context.message])
    scores = {Decimal(token) for token in re.findall(_SCORE, source)}
    draft = suggestion or JobDraft()

    def extract(field: str, suggested: Decimal | None) -> Decimal | None:
        matches = re.findall(
            rf"\b{field}(?:\s+macro[-_ ]?f1)?(?:\s+(?:is|of|at|was))?\s*[:=]?\s*({_SCORE})",
            source,
            flags=re.IGNORECASE,
        )
        if matches:
            return Decimal(matches[-1])
        return suggested if suggested in scores else None

    revisions = re.findall(
        r"\bdataset(?:\s+revision)?(?:\s+is)?\s*[:=]?\s+([\w./-]{1,120})", source, re.IGNORECASE
    )
    dataset = (
        draft.dataset_revision
        if draft.dataset_revision and draft.dataset_revision in source
        else None
    )
    if revisions:
        dataset = revisions[-1].rstrip(".")
    return JobDraft(
        baseline_macro_f1=extract("baseline", draft.baseline_macro_f1),
        candidate_macro_f1=extract("candidate", draft.candidate_macro_f1),
        threshold=extract("threshold", draft.threshold),
        dataset_revision=dataset,
    )


def fixture_reply(context: ChatContext) -> ChatResult:
    """Useful offline job guidance with no simulated general-purpose model responses."""
    evidence = context.evidence
    draft = None
    if context.intent == "draft":
        draft = checked_draft(context)
        missing = [
            name
            for name, value in (
                ("dataset revision", draft.dataset_revision),
                ("baseline score", draft.baseline_macro_f1),
                ("candidate score", draft.candidate_macro_f1),
                ("threshold", draft.threshold),
            )
            if value is None
        ]
        text = "I prepared an editable comparison. "
        if missing:
            text += "Still needed: " + ", ".join(missing) + ". "
        text += "Review the inputs and destination before starting the job."
    elif evidence:
        text = _about_job(context.message.casefold(), evidence)
    elif context.untrusted_memory is not None:
        text = ""
    else:
        text = (
            "Offline mode can prepare a comparison or summarize an open job. "
            "For general questions, select a configured live model.\n\n"
            "To try a draft, choose **Draft job** and enter the dataset revision, baseline, "
            "candidate and threshold. You can fill in missing details before you start."
        )
    if context.intent == "chat" and context.untrusted_memory is not None:
        # Indent as literal Markdown so saved links cannot become active controls.
        notes = "\n\n".join("    " + item.text for item in context.untrusted_memory)
        summary = (
            "Matching saved notes (unverified)\n\n" + notes if notes else "No matching saved notes."
        )
        text = (text + "\n\n" if text else "") + summary
    return ChatResult(
        reply=ChatReply(text=text, draft=draft),
        input_tokens=0,
        output_tokens=0,
        estimated_cost_usd=Decimal("0"),
    )


def _about_job(question: str, evidence: JobEvidence) -> str:
    """Answer supported questions from recorded values and make any limits explicit."""
    if evidence.operation == "unknown":
        return "Delivery is uncertain. Check the provider inbox against the draft before resolving it. Do not resend."
    if evidence.status == "waiting_user":
        if evidence.error_code == "MISSING_RUN":
            return "A run record is missing. Choose **Add input** to supply the baseline and candidate records."
        missing = [
            role
            for role, score in (
                ("baseline", evidence.baseline_macro_f1),
                ("candidate", evidence.candidate_macro_f1),
            )
            if score is None
        ]
        return f"The {' and '.join(missing)} macro-F1 is missing. Choose **Add input** to provide the score and resume."
    if evidence.error_code == "DATASET_MISMATCH":
        return "The runs use different dataset revisions, so there is no valid comparison. Use matching revisions for both runs."
    if evidence.receipt_id and any(
        word in question for word in ("sent", "delivery", "receipt", "posted", "next")
    ):
        return f"The ledger confirms delivery to **{evidence.destination}** with receipt `{evidence.receipt_id}`."
    if evidence.approval == "denied" and any(
        word in question for word in ("sent", "delivery", "posted", "next")
    ):
        return "The reviewer declined the delivery. The draft is still available in Evidence."
    if evidence.approval == "pending" and any(
        word in question for word in ("what would", "what will", "destination", "report contain")
    ):
        return (
            f"The draft for **{evidence.destination}** includes the run IDs, dataset revision, "
            "scores, threshold, comparison digest and source digests. Open **Review request** for the full payload. Nothing has been sent."
        )
    if evidence.approval == "pending" and any(
        word in question for word in ("next", "approve", "decline", "send")
    ):
        return (
            f"Delivery to **{evidence.destination}** is waiting for approval. Choose **Review request** "
            "to check the payload and decide. A message here cannot approve it."
        )
    if (
        evidence.comparable
        and evidence.macro_f1_drop is not None
        and evidence.threshold is not None
    ):
        difference = evidence.macro_f1_drop - evidence.threshold
        position = (
            "exactly at"
            if difference == 0
            else f"**{abs(difference)}** {'above' if difference > 0 else 'below'}"
        )
        if any(
            word in question
            for word in (
                "why",
                "trigger",
                "explain",
                "threshold",
                "score",
                "alert",
                "drop",
                "result",
            )
        ):
            return (
                f"The baseline minus the candidate is **{evidence.macro_f1_drop}** "
                f"({evidence.baseline_macro_f1} - {evidence.candidate_macro_f1}). "
                f"That is {position} the {evidence.threshold} threshold."
            )
        if any(word in question for word in ("status", "happen", "summary", "summar")):
            return (
                f"The job is **{evidence.status.replace('_', ' ')}**. "
                f"The recorded macro-F1 drop is **{evidence.macro_f1_drop}** against a {evidence.threshold} threshold."
            )
    return (
        "That is unknown from the available records. Offline mode can explain the comparison, "
        "the pending action, or a recorded delivery."
    )
