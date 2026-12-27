import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  ArrowRight,
  Check,
  Inbox,
  MessageSquareText,
  RotateCcw,
  ShieldCheck,
  TriangleAlert,
} from "lucide-react";
import type {
  ApprovalItem,
  Comparison,
  JobDetail,
  OperationItem,
  ThreadkeepClient,
} from "./api";
import {
  Button,
  Busy,
  DataRow,
  Input,
  Modal,
  Notice,
  Textarea,
  finished,
  timestamp,
  useAction,
  useRequestKey,
} from "./ui";
import { scorePattern } from "./JobForm";
import { RouteDialog, RoutePicker, useRouteChoice } from "./Routing";

type Props = {
  client: ThreadkeepClient;
  detail: JobDetail;
  comparison?: Comparison;
  changed: (jobId?: string) => void;
  close: () => void;
};
export type Decision =
  "route" | "review" | "input" | "reconcile" | "cancel" | "retry";

function pendingQuestion(detail: JobDetail) {
  return [...detail.timeline]
    .reverse()
    .find((e) => e.event_type === "job_waiting_user")?.summary;
}

export function nextStep(detail: JobDetail) {
  const { job, operations, approvals } = detail;
  const operation = operations.find((o) => o.status === "unknown");
  const approval = approvals.find((a) => a.status === "pending");
  if (job.status === "waiting_approval" && approval)
    return {
      action: "review",
      label: "Review request",
      heading: `Send alert to ${approval.destination}?`,
      note: "Mock inbox · Waiting for your decision",
      icon: Inbox,
    } as const;
  if (job.status === "waiting_user")
    return {
      action: "input",
      label: "Add input",
      heading: pendingQuestion(detail) || "Input needed",
      note: "Your answer will be used for the next decision.",
      icon: MessageSquareText,
    } as const;
  if (job.status === "reconciling" && operation)
    return {
      action: "reconcile",
      label: "Check receipt",
      heading: "Delivery is uncertain",
      note: "Compare the provider record before resolving.",
      icon: TriangleAlert,
    } as const;
  return null;
}

export function ReviewAction({
  detail,
  onClick,
}: {
  detail: JobDetail;
  onClick: (kind: Decision) => void;
}) {
  const step = nextStep(detail);
  if (!step) return null;
  return (
    <div className="review-action">
      <span className="tile-icon">
        <step.icon size={18} />
      </span>
      <div>
        <strong>{step.heading}</strong>
        <p>{step.note}</p>
      </div>
      <Button onClick={() => onClick(step.action)}>{step.label}</Button>
    </div>
  );
}

export function DecisionDialog({ kind, ...props }: Props & { kind: Decision }) {
  const { detail, close } = props;
  const approval = detail.approvals.find((a) => a.status === "pending");
  const operation = detail.operations.find((o) => o.status === "unknown");
  if (kind === "route") return <RouteDialog {...props} />;
  if (kind === "review" && approval)
    return <Approval {...props} item={approval} />;
  if (kind === "reconcile" && operation)
    return <Reconcile {...props} item={operation} />;
  if (kind === "input" && detail.job.status === "waiting_user")
    return <Supply {...props} />;
  if (kind === "retry" || (kind === "cancel" && !finished(detail.job.status)))
    return <JobControl {...props} retry={kind === "retry"} />;
  return (
    <Modal title="Job updated" close={close}>
      <p>That request is no longer pending.</p>
    </Modal>
  );
}

function ReportPreview({ preview }: { preview: string }) {
  let report: Record<string, unknown> = {};
  try {
    report = JSON.parse(preview);
  } catch {
    /* A provider may supply a plain-text preview. */
  }
  const fields = [
    "title",
    "dataset_revision",
    "baseline_macro_f1",
    "candidate_macro_f1",
    "macro_f1_drop",
    "threshold",
  ];
  if (!report || !fields.every((k) => typeof report[k] === "string"))
    return <pre className="json preview">{preview}</pre>;
  return (
    <div className="review-preview">
      <strong>{String(report.title)}</strong>
      <p>
        Macro-F1 from {String(report.baseline_macro_f1)} to{" "}
        {String(report.candidate_macro_f1)} · Drop{" "}
        {String(report.macro_f1_drop)} · Threshold {String(report.threshold)}
      </p>
      <details className="advanced">
        <summary>Full report preview</summary>
        <pre className="json preview">{preview}</pre>
      </details>
    </div>
  );
}

function Approval({
  client,
  item,
  changed,
  close,
}: Props & { item: ApprovalItem }) {
  const action = useAction();
  const [note, setNote] = useState("");
  const expired = Date.parse(item.expires_at) <= Date.now();
  function decide(value: "approved" | "denied") {
    void action.run(async () => {
      await client.decideApproval(
        item.approval_id,
        value,
        item.payload_digest,
        note.trim(),
      );
      changed();
    });
  }
  return (
    <Modal title="Review delivery" close={close} busy={action.pending}>
      <div className="form-stack">
        <div className="review-destination">
          <span className="tile-icon">
            <Inbox size={20} />
          </span>
          <div>
            <strong>{item.destination}</strong>
            <p>Mock inbox · {item.tool_name}</p>
          </div>
        </div>
        <p>{item.rationale}</p>
        <ReportPreview preview={item.redacted_preview} />
        <dl className="data">
          <DataRow label="Payload digest" value={item.payload_digest} copy />
          <DataRow label="Expires" value={timestamp(item.expires_at)} />
          <DataRow label="Policy" value={item.policy_version} />
        </dl>
        <label>
          Review note <span className="optional">Optional</span>
          <Input
            maxLength={1000}
            value={note}
            onChange={(e) => setNote(e.target.value)}
          />
        </label>
        <p className="caption">{item.decline_consequences}</p>
        <Notice
          error={
            action.error ||
            (expired ? "This request has expired. Refresh the job." : null)
          }
        />
        <footer className="actions">
          <Button variant="ghost" disabled={action.pending} onClick={close}>
            Close
          </Button>
          <span />
          <Button
            variant="secondary"
            disabled={action.pending || expired}
            onClick={() => decide("denied")}
          >
            Decline
          </Button>
          <Button
            disabled={action.pending || expired}
            onClick={() => decide("approved")}
          >
            <ShieldCheck size={16} />
            Approve &amp; send
          </Button>
        </footer>
      </div>
    </Modal>
  );
}

function Supply({ client, detail, comparison, changed, close }: Props) {
  const action = useAction(),
    key = useRequestKey();
  const [baseline, setBaseline] = useState(""),
    [candidate, setCandidate] = useState(""),
    [note, setNote] = useState("");
  const needsBase = comparison?.baseline_macro_f1 == null,
    needsCandidate = comparison?.candidate_macro_f1 == null;
  const missingRuns = comparison?.error_code === "MISSING_RUN";
  const clarification = !!comparison?.comparable;
  const [runs, setRuns] = useState("");
  function submit() {
    void action.run(async () => {
      const data = missingRuns
        ? { runs: JSON.parse(runs) }
        : {
            ...(needsBase ? { baseline_macro_f1: baseline } : {}),
            ...(needsCandidate ? { candidate_macro_f1: candidate } : {}),
          };
      if (missingRuns && !Array.isArray(data.runs))
        throw new Error("Enter both run records as a JSON array.");
      const message = note.trim() || "Supplied missing comparison inputs.";
      await client.sendInput(
        detail.job.job_id,
        message,
        data,
        key.forValue({ data, message }),
      );
      changed();
    });
  }
  return (
    <Modal
      title={clarification ? "Answer review question" : "Supply missing input"}
      close={close}
      busy={action.pending}
    >
      <form
        className="form-stack"
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
      >
        <p>
          {(clarification && pendingQuestion(detail)) ||
            comparison?.reason ||
            detail.job.wake_condition}
        </p>
        {missingRuns ? (
          <label>
            Complete run records (JSON array)
            <Textarea
              required
              value={runs}
              onChange={(e) => setRuns(e.target.value)}
            />
          </label>
        ) : (
          <>
            {needsBase && (
              <label>
                Baseline macro-F1
                <Input
                  required
                  inputMode="decimal"
                  pattern={scorePattern}
                  value={baseline}
                  onChange={(e) => setBaseline(e.target.value)}
                  placeholder="0 to 1"
                />
              </label>
            )}
            {needsCandidate && (
              <label>
                Candidate macro-F1
                <Input
                  required
                  inputMode="decimal"
                  pattern={scorePattern}
                  value={candidate}
                  onChange={(e) => setCandidate(e.target.value)}
                  placeholder="0 to 1"
                />
              </label>
            )}
          </>
        )}
        <label>
          {clarification ? (
            "Answer"
          ) : (
            <>
              Message <span className="optional">Optional</span>
            </>
          )}
          <Textarea
            required={clarification}
            maxLength={clarification ? 1200 : 4000}
            value={note}
            onChange={(e) => setNote(e.target.value)}
          />
        </label>
        <Notice error={action.error} />
        <footer className="actions">
          <Button variant="ghost" type="button" onClick={close}>
            Cancel
          </Button>
          <Button
            type="submit"
            disabled={action.pending || (clarification && !note.trim())}
          >
            Resume job <ArrowRight size={15} />
          </Button>
        </footer>
      </form>
    </Modal>
  );
}

function Reconcile({
  client,
  detail,
  item,
  changed,
  close,
}: Props & { item: OperationItem }) {
  const receipts = useQuery({
    queryKey: ["inbox"],
    queryFn: () => client.listInbox(),
    staleTime: 0,
  });
  const matches =
    receipts.data?.filter(
      (r) =>
        r.destination === item.destination &&
        r.payload.job_id === detail.job.job_id,
    ) ?? [];
  const action = useAction();
  const [note, setNote] = useState("");
  const [receipt, setReceipt] = useState("");
  const canConfirm = matches.some((r) => r.receipt_id === receipt);
  return (
    <Modal
      title="Resolve uncertain delivery"
      close={close}
      busy={action.pending}
    >
      <div className="form-stack">
        <p>
          Check the approved report against the provider record for{" "}
          <strong>{item.destination}</strong>. Resolving the ledger does not
          resend the message.
        </p>
        <dl className="data">
          <DataRow label="Operation" value={item.operation_id} copy />
          <DataRow label="Approved digest" value={item.args_digest} copy />
        </dl>
        {receipts.isFetching ? (
          <Busy>Checking the mock inbox…</Busy>
        ) : receipts.error ? (
          <Notice
            error={receipts.error}
            retry={() => void receipts.refetch()}
          />
        ) : matches.length ? (
          matches.map((r) => (
            <label key={r.receipt_id} className="receipt-option">
              <span className="choice">
                <input
                  type="radio"
                  name="receipt"
                  checked={receipt === r.receipt_id}
                  onChange={() => setReceipt(r.receipt_id)}
                />
                {r.receipt_id}
              </span>
              <pre className="json preview">
                {JSON.stringify(r.payload, null, 2)}
              </pre>
            </label>
          ))
        ) : (
          <p className="inline-hint">
            No matching receipt found. Mark delivery as failed only if you have
            verified that it never arrived.
          </p>
        )}
        <label>
          Verification note
          <Textarea
            maxLength={1000}
            placeholder="Describe the evidence you checked"
            value={note}
            onChange={(e) => setNote(e.target.value)}
          />
        </label>
        <Notice error={action.error} />
        <footer className="actions">
          <Button variant="ghost" onClick={close}>
            Leave unresolved
          </Button>
          <Button
            disabled={
              receipts.isFetching ||
              !!receipts.error ||
              !note.trim() ||
              action.pending ||
              (!!matches.length && !canConfirm)
            }
            onClick={() =>
              void action.run(async () => {
                await client.reconcileOperation(
                  item.operation_id,
                  matches.length ? "confirmed" : "failed",
                  canConfirm ? receipt : "",
                  note.trim(),
                );
                changed();
              })
            }
          >
            {matches.length ? "Confirm delivery" : "Mark failed"}
          </Button>
        </footer>
      </div>
    </Modal>
  );
}

function JobControl({
  client,
  detail,
  changed,
  close,
  retry,
}: Props & { retry: boolean }) {
  const action = useAction(),
    key = useRequestKey();
  const [reuse, setReuse] = useState(true);
  const route = useRouteChoice(client, detail.job, retry);
  return (
    <Modal
      title={retry ? "Retry job" : "Cancel this job?"}
      close={close}
      busy={action.pending}
    >
      <div className="form-stack">
        <p>
          {retry
            ? "Create a linked job with the original inputs. Any new delivery still requires approval."
            : "The worker will stop at the next safe point. Previously delivered messages and unresolved operations stay in the ledger."}
        </p>
        {retry && <RoutePicker state={route} />}
        {retry && (
          <label className="choice">
            <input
              type="checkbox"
              checked={reuse}
              onChange={(e) => setReuse(e.target.checked)}
            />
            Reuse confirmed receipts
          </label>
        )}
        <Notice error={action.error} />
        <footer className="actions">
          <Button variant="ghost" onClick={close}>
            {retry ? "Close" : "Keep running"}
          </Button>
          <Button
            variant={retry ? "primary" : "destructive"}
            disabled={action.pending || (retry && !route.valid)}
            onClick={() =>
              void action.run(async () => {
                if (retry) {
                  if (!route.value || !route.valid) return;
                  const result = await client.retryJob(
                    detail.job.job_id,
                    reuse ? "reuse_confirmed" : "none",
                    route.value,
                    key.forValue([reuse, route.value]),
                  );
                  changed(result.job_id);
                } else {
                  await client.cancelJob(
                    detail.job.job_id,
                    key.forValue("cancel"),
                  );
                  changed();
                }
              })
            }
          >
            {retry ? (
              <>
                <RotateCcw size={15} />
                Retry job
              </>
            ) : (
              <>
                <Check size={15} />
                Cancel job
              </>
            )}
          </Button>
        </footer>
      </div>
    </Modal>
  );
}
