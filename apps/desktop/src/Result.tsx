import {
  ArrowUpRight,
  FileText,
  ShieldCheck,
  SquareTerminal,
} from "lucide-react";
import type { Comparison, JobDetail } from "./api";
import { Mark, finished } from "./ui";
import { useSandbox } from "./sandbox/Host";
import { scoreDraft } from "./sandbox/comparison";
import { ReviewAction, type Decision } from "./Review";

export function ComparisonLine({ comparison: c }: { comparison: Comparison }) {
  if (!c.comparable || c.macro_f1_drop === null || c.threshold === null)
    return null;
  // Only the pixel position is scaled in the browser. Scores, drop and threshold
  // decision all come directly from the server's Decimal comparison artifact.
  const drop = Number(c.macro_f1_drop),
    limit = Number(c.threshold);
  if (
    !Number.isFinite(drop) ||
    !Number.isFinite(limit) ||
    drop < 0 ||
    limit <= 0
  )
    return null;
  const max = Math.max(drop, limit) * 1.12;
  const pos = (100 * drop) / max,
    threshold = (100 * limit) / max;
  return (
    <div
      className="comparison-meter"
      role="img"
      aria-label={`Macro-F1 drop ${c.macro_f1_drop}, threshold ${c.threshold}. ${c.should_report ? "Report required." : "Below threshold."}`}
    >
      <div className="meter-track">
        <i style={{ width: pos + "%" }} />
        {c.should_report && (
          <span
            className="meter-excess"
            style={{ left: threshold + "%", width: pos - threshold + "%" }}
          />
        )}
        <b style={{ left: threshold + "%" }} />
        <em style={{ left: pos + "%" }} />
      </div>
      <div className="meter-labels">
        <span>0</span>
        <span>
          <i />
          {c.threshold} threshold
        </span>
        <strong>{c.macro_f1_drop} drop</strong>
      </div>
    </div>
  );
}

export function Result({
  detail,
  comparison: c,
  decision,
  evidence,
}: {
  detail: JobDetail;
  comparison?: Comparison;
  decision: (d: Decision) => void;
  evidence: () => void;
}) {
  const sandbox = useSandbox();
  const experiment =
    c?.comparable && c.baseline_macro_f1 && c.candidate_macro_f1 && c.threshold
      ? scoreDraft(c.baseline_macro_f1, c.candidate_macro_f1, c.threshold)
      : undefined;
  const { job, operations, approvals, timeline } = detail;
  const receipt = operations.find(
    (o) => o.status === "confirmed" && o.provider_receipt_id,
  );
  const denied = approvals.some((a) => a.status === "denied");
  const end = finished(job.status);
  const recovery = job.status === "reconciling";
  const message = c?.comparable ? (
    <>
      Macro-F1 went from <strong>{c.baseline_macro_f1}</strong> to{" "}
      <strong>{c.candidate_macro_f1}</strong> on{" "}
      <strong>{c.dataset_revision}</strong>.{" "}
      {c.should_report
        ? "The drop reached the reporting threshold."
        : "The drop is below the reporting threshold."}
    </>
  ) : (
    c?.reason ||
    job.wake_condition ||
    timeline.at(-1)?.summary ||
    "Waiting for the first checkpoint."
  );
  return (
    <>
      <div className="user-message">{job.objective}</div>
      <section className="reply result">
        <Mark />
        <div>
          <div className="reply-label">
            <strong>Threadkeep</strong>
            {c && (
              <button className="inline-link" onClick={evidence}>
                <FileText size={14} />
                View evidence
              </button>
            )}
            {experiment && (
              <button
                className="inline-link"
                onClick={() => sandbox.open(experiment)}
              >
                <SquareTerminal size={14} />
                Explore in Sandbox
              </button>
            )}
          </div>
          <p>{message}</p>
          {c && <ComparisonLine comparison={c} />}
          {!end && <ReviewAction detail={detail} onClick={decision} />}
          {receipt && (
            <button className="receipt-link" onClick={evidence}>
              <ShieldCheck size={17} />
              {job.parent_job_id ? "Confirmed receipt" : "Delivered"} ·{" "}
              {receipt.destination} <ArrowUpRight size={14} />
            </button>
          )}
          {denied && (
            <p className="outcome">
              Delivery declined. The draft remains available.
            </p>
          )}
          {job.status === "cancelled" && (
            <p className="outcome">
              Cancelled. Check the ledger for earlier writes.
            </p>
          )}
          {job.status === "failed" && c?.comparable && (
            <p className="outcome">{timeline.at(-1)?.summary}</p>
          )}
          {recovery && (
            <p className="caption">
              A receipt check is required before this job can finish.
            </p>
          )}
        </div>
      </section>
    </>
  );
}
