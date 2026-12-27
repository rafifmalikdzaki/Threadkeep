import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  ArrowUpRight,
  ChevronsDownUp,
  ChevronRight,
  FileJson,
  ReceiptText,
  ShieldCheck,
} from "lucide-react";
import type {
  ArtifactLink,
  Comparison,
  JobDetail,
  ThreadkeepClient,
} from "./api";
import {
  Busy,
  Button,
  CopyButton,
  DataRow,
  Notice,
  Status,
  timestamp,
  words,
} from "./ui";
import { ComparisonLine } from "./Result";
import { canChange, targetLabel } from "./Routing";
import { ReviewAction, type Decision } from "./Review";

export function Timeline({ detail }: { detail: JobDetail }) {
  const [reverse, setReverse] = useState(false);
  const events = reverse ? detail.timeline.slice().reverse() : detail.timeline;
  return (
    <section className="inspector timeline-view">
      <div className="section-heading">
        <h2>
          Activity <span>{events.length}</span>
        </h2>
        <Button
          variant="ghost"
          size="compact"
          onClick={() => setReverse(!reverse)}
        >
          <ChevronsDownUp size={15} />
          {reverse ? "Newest first" : "Oldest first"}
        </Button>
      </div>
      {detail.job.wake_condition && (
        <p className="wait-reason">{detail.job.wake_condition}</p>
      )}
      <ol className="timeline">
        {events.map((event) => (
          <li key={event.seq}>
            <div className="event-head">
              <strong>{words(event.event_type)}</strong>
              <time dateTime={event.created_at}>
                {timestamp(event.created_at)}
              </time>
            </div>
            <p>{event.summary}</p>
            {Object.keys(event.payload).length > 0 && (
              <details>
                <summary>Event {event.seq}</summary>
                <pre className="json">
                  {JSON.stringify(event.payload, null, 2)}
                </pre>
              </details>
            )}
          </li>
        ))}
      </ol>
      {!events.length && <p className="subtle">No events recorded yet.</p>}
    </section>
  );
}

type ArtifactProps = {
  current?: boolean;
  client: ThreadkeepClient;
  link: ArtifactLink;
  refresh: () => void;
};
function Artifact({ client, link, refresh, current }: ArtifactProps) {
  const [open, setOpen] = useState(false);
  const query = useQuery({
    queryKey: ["artifact", link.artifact_id, link.signed_url],
    queryFn: () => client.fetchSignedArtifact(link.signed_url),
    enabled: open,
  });
  return (
    <div className="artifact">
      <button
        className="list-row"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
      >
        <FileJson size={18} />
        <div>
          <strong>
            {link.artifact_id.startsWith("comparison_")
              ? current
                ? "Run comparison"
                : "Earlier comparison"
              : "Report draft"}
          </strong>
          <p className="mono">{link.artifact_id}</p>
        </div>
        <ChevronRight className={open ? "turned" : ""} size={16} />
      </button>
      {open && (
        <div className="artifact-body">
          {query.isPending ? (
            <Busy />
          ) : query.error ? (
            <Notice error={query.error} retry={refresh} />
          ) : (
            <>
              <div className="hash">
                <ShieldCheck size={16} />
                Verified against response digest
              </div>
              <p className="mono">{query.data.sha256}</p>
              <div className="section-heading">
                <h4>JSON</h4>
                <CopyButton value={query.data.body} label="Copy JSON" />
              </div>
              <pre className="json">{query.data.body}</pre>
            </>
          )}
        </div>
      )}
    </div>
  );
}

export function Evidence({
  detail,
  comparison,
  decision,
  client,
  refresh,
}: {
  detail: JobDetail;
  comparison?: Comparison;
  decision: (kind: Decision) => void;
  client: ThreadkeepClient;
  refresh: () => void;
}) {
  const {
    job,
    checkpoint,
    operations,
    decisions,
    approvals,
    artifact_links: links,
    usage_summary: usage,
  } = detail;
  return (
    <div className="inspector evidence">
      <h2>Job evidence</h2>
      <p className="objective">{job.objective}</p>
      {comparison && (
        <section>
          <h3>Macro-F1 comparison</h3>
          {comparison.comparable ? (
            <>
              <div className="measurements">
                <div>
                  <span>Baseline</span>
                  <strong>{comparison.baseline_macro_f1}</strong>
                </div>
                <div>
                  <span>Candidate</span>
                  <strong>{comparison.candidate_macro_f1}</strong>
                </div>
                <div>
                  <span>Drop</span>
                  <strong>{comparison.macro_f1_drop}</strong>
                </div>
                <div>
                  <span>Threshold</span>
                  <strong>{comparison.threshold}</strong>
                </div>
              </div>
              <ComparisonLine comparison={comparison} />
            </>
          ) : null}
          <p>{comparison.reason}</p>
        </section>
      )}
      <ReviewAction detail={detail} onClick={decision} />
      <section>
        <h3>Signed artifacts</h3>
        {links?.length ? (
          links.map((link) => (
            <Artifact
              key={link.artifact_id}
              current={link.artifact_id === detail.comparison_ref}
              link={link}
              client={client}
              refresh={refresh}
            />
          ))
        ) : (
          <p className="subtle">No artifacts linked at this checkpoint.</p>
        )}
      </section>
      <section>
        <h3>Operation ledger</h3>
        {!operations.length && (
          <p className="subtle">No external writes proposed.</p>
        )}
        {operations.map((op) => {
          const review = approvals.find(
            (a) => a.operation_id === op.operation_id,
          );
          return (
            <div className="ledger" key={op.operation_id}>
              <div className="section-heading">
                <strong>
                  <ReceiptText size={16} />
                  {op.destination} · {op.tool_name}
                </strong>
                <Status value={op.status} />
              </div>
              <dl className="data">
                <DataRow label="Operation" value={op.operation_id} copy />
                <DataRow
                  label="Fencing token"
                  value={String(op.fencing_token)}
                />
                <DataRow label="Payload digest" value={op.args_digest} copy />
                {review && (
                  <>
                    <DataRow
                      label="Approval"
                      value={
                        review.status +
                        (review.reviewer_id ? ` · ${review.reviewer_id}` : "")
                      }
                    />
                    <DataRow
                      label="Approval ID"
                      value={review.approval_id}
                      copy
                    />
                  </>
                )}
                <DataRow
                  label="Provider receipt"
                  value={op.provider_receipt_id ?? "No receipt recorded"}
                  copy={!!op.provider_receipt_id}
                />
              </dl>
              {op.error_message && (
                <p className="inline-hint">{op.error_message}</p>
              )}
            </div>
          );
        })}
      </section>
      <section>
        <div className="section-heading">
          <h3>Model decisions</h3>
          {canChange(job) && (
            <Button
              size="compact"
              variant="secondary"
              onClick={() => decision("route")}
            >
              Change decision model
            </Button>
          )}
        </div>
        {job.decision_route && (
          <div className="job-route">
            <span>{targetLabel(job.decision_route.primary)}</span>
            {job.decision_route.fallback && (
              <>
                <ChevronRight size={14} />
                <span>{targetLabel(job.decision_route.fallback)}</span>
              </>
            )}
            {job.decision_route.primary.provider !== "fixture" &&
              job.decision_route.economy && (
                <span className="route-tag">Economy</span>
              )}
            {job.decision_route.use_memory && (
              <span className="route-tag">Shared memory</span>
            )}
          </div>
        )}
        {usage && (
          <p className="subtle">
            {usage.decision_count} decisions · {usage.total_input_tokens} input
            / {usage.total_output_tokens} output tokens · $
            {usage.total_cost_usd}
          </p>
        )}
        {usage && Number(usage.unknown_usd) > 0 && (
          <p className="inline-hint">
            ${usage.unknown_usd} reserved for requests with unknown charges.
          </p>
        )}
        {!!usage?.local_decisions && (
          <p className="caption">
            {usage.local_decisions} resolved locally · {usage.provider_attempts}{" "}
            provider requests
          </p>
        )}
        {detail.decision_attempts?.map((a) => (
          <div className="attempt-row" key={a.decision_id + a.number}>
            <span>{a.number === 1 ? "Primary" : "Fallback"}</span>
            <strong>{targetLabel(a.target)}</strong>
            {a.input_tokens != null && a.output_tokens != null && (
              <span>
                {a.input_tokens} in / {a.output_tokens} out
              </span>
            )}
            <span className={a.outcome === "accepted" ? "accepted" : ""}>
              {words(a.outcome)}
            </span>
            <span>
              {a.actual_usd !== null
                ? "$" + a.actual_usd
                : a.status === "unknown"
                  ? "Cost unknown"
                  : "$" + a.reserved_usd + " reserved"}
            </span>
          </div>
        ))}
        {decisions?.map((d) => (
          <details className="advanced" key={d.decision_id}>
            <summary>
              {d.step_index}. {words(d.decision_kind)} ·{" "}
              {d.source === "local"
                ? "Local rules"
                : d.source === "fixture"
                  ? "Offline"
                  : d.model_version}
            </summary>
            <dl className="data">
              <DataRow label="Decision ID" value={d.decision_id} copy />
              <DataRow label="Resolved by" value={words(d.source)} />
              <DataRow label="Prompt" value={d.prompt_version} />
              <DataRow
                label="Saved notes used"
                value={String(d.memory_count)}
              />
              <DataRow
                label="Usage"
                value={`${d.input_tokens} in / ${d.output_tokens} out · $${d.cost_usd}`}
              />
            </dl>
          </details>
        ))}
      </section>
      <section>
        <h3>Execution details</h3>
        <dl className="data">
          <DataRow label="Thread" value={job.thread_id} copy />
          <DataRow label="Job" value={job.job_id} copy />
          {job.parent_job_id && (
            <DataRow label="Parent" value={job.parent_job_id} copy />
          )}
          <DataRow label="Workflow" value={job.workflow_id} copy />
          <DataRow label="Revision" value={String(job.revision)} />
          <DataRow label="Started" value={timestamp(job.created_at)} />
          <DataRow label="Updated" value={timestamp(job.updated_at)} />
        </dl>
        {checkpoint && (
          <details className="advanced">
            <summary>
              Checkpoint <ArrowUpRight size={13} />
            </summary>
            <pre className="json">{JSON.stringify(checkpoint, null, 2)}</pre>
          </details>
        )}
      </section>
    </div>
  );
}
