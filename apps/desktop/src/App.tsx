import { useCallback, useEffect, useMemo, useState } from "react";
import {
  ApprovalItem,
  InboxItem,
  JobDetail,
  JobSummary,
  RuntimeInfo,
  ThreadkeepClient,
  getDesktopConfig,
} from "./api";

type ActiveTab = "inspector" | "approvals" | "inbox";

interface ExperimentPreset {
  label: string;
  baselineF1: string;
  candidateF1: string;
  baselineRev: string;
  candidateRev: string;
  providerMode: "idempotent" | "non_idempotent";
}

const PRESETS: ExperimentPreset[] = [
  {
    label: "0.027 drop (alert)",
    baselineF1: "0.792",
    candidateF1: "0.765",
    baselineRev: "ds-rev-2026-12",
    candidateRev: "ds-rev-2026-12",
    providerMode: "idempotent",
  },
  {
    label: "0.020 exact",
    baselineF1: "0.792",
    candidateF1: "0.772",
    baselineRev: "ds-rev-2026-12",
    candidateRev: "ds-rev-2026-12",
    providerMode: "idempotent",
  },
  {
    label: "0.019 safe",
    baselineF1: "0.792",
    candidateF1: "0.773",
    baselineRev: "ds-rev-2026-12",
    candidateRev: "ds-rev-2026-12",
    providerMode: "idempotent",
  },
  {
    label: "Dataset mismatch",
    baselineF1: "0.792",
    candidateF1: "0.740",
    baselineRev: "ds-rev-v1",
    candidateRev: "ds-rev-v2",
    providerMode: "idempotent",
  },
  {
    label: "Missing metric",
    baselineF1: "0.792",
    candidateF1: "",
    baselineRev: "ds-rev-2026-12",
    candidateRev: "ds-rev-2026-12",
    providerMode: "idempotent",
  },
];

export function App() {
  const [apiUrl, setApiUrl] = useState("http://127.0.0.1:8000");
  const [tenantId, setTenantId] = useState("local-desktop");
  const [token, setToken] = useState("");
  const [runtime, setRuntime] = useState<RuntimeInfo | null>(null);
  const [probeMsg, setProbeMsg] = useState<string>("");
  const [errorMsg, setErrorMsg] = useState<string>("");
  const [busy, setBusy] = useState(false);

  const [tab, setTab] = useState<ActiveTab>("inspector");
  const [jobs, setJobs] = useState<JobSummary[]>([]);
  const [selectedJobId, setSelectedJobId] = useState<string>("");
  const [jobDetail, setJobDetail] = useState<JobDetail | null>(null);
  const [approvals, setApprovals] = useState<ApprovalItem[]>([]);
  const [inboxItems, setInboxItems] = useState<InboxItem[]>([]);

  // Job submission state
  const [threadId, setThreadId] = useState("experiment-feed-1");
  const [baselineF1, setBaselineF1] = useState("0.792");
  const [candidateF1, setCandidateF1] = useState("0.765");
  const [baselineRev, setBaselineRev] = useState("ds-rev-2026-12");
  const [candidateRev, setCandidateRev] = useState("ds-rev-2026-12");
  const [providerMode, setProviderMode] = useState<"idempotent" | "non_idempotent">("idempotent");

  const client = useMemo(() => new ThreadkeepClient(apiUrl, token), [apiUrl, token]);

  useEffect(() => {
    void getDesktopConfig().then((cfg) => {
      if (cfg?.api_url) {
        setApiUrl(cfg.api_url);
      }
    });
  }, []);

  const refreshAll = useCallback(async () => {
    if (!token) return;
    try {
      const [rt, jobList, apprList, inbox] = await Promise.all([
        client.runtimeInfo(),
        client.listJobs(),
        client.listApprovals(),
        client.listInbox(),
      ]);
      setRuntime(rt);
      setJobs(jobList);
      setApprovals(apprList);
      setInboxItems(inbox);
      setErrorMsg("");

      const activeId = selectedJobId || jobList[0]?.job_id || "";
      if (activeId) {
        setSelectedJobId(activeId);
        const detail = await client.getJob(activeId);
        setJobDetail(detail);
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    }
  }, [client, selectedJobId, token]);

  const connectLocalDev = async () => {
    setBusy(true);
    setErrorMsg("");
    try {
      const anon = new ThreadkeepClient(apiUrl, "");
      const [rt, tok] = await Promise.all([
        anon.runtimeInfo(),
        anon.mintDevToken(tenantId, "research-engineer"),
      ]);
      setRuntime(rt);
      setToken(tok.token);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  useEffect(() => {
    if (!token) return;
    void refreshAll();
    const timer = window.setInterval(() => {
      void refreshAll();
    }, 2500);
    return () => window.clearInterval(timer);
  }, [token, refreshAll]);

  const handleSubmitJob = async () => {
    if (!token) {
      setErrorMsg("Connect first to mint a local dev token.");
      return;
    }
    setBusy(true);
    setErrorMsg("");
    try {
      const nowIso = new Date().toISOString();
      const res = await client.submitJob({
        thread_id: threadId,
        objective: `Compare candidate vs baseline on ${baselineRev} and draft report if macro-F1 drops >= 0.020`,
        idempotency_key: `desktop-${crypto.randomUUID()}`,
        input_payload: {
          threshold: "0.020",
          destination: "local-review",
          provider_mode: providerMode,
          runs: [
            {
              run_id: `run_base_${baselineF1 || "missing"}`,
              model_name: "classifier-baseline",
              role: "baseline",
              dataset_revision: baselineRev,
              macro_f1: baselineF1.trim() ? baselineF1.trim() : null,
              artifact_digest: "sha256:baseline-artifact-digest",
              recorded_at: nowIso,
            },
            {
              run_id: `run_cand_${candidateF1 || "missing"}`,
              model_name: "classifier-candidate",
              role: "candidate",
              dataset_revision: candidateRev,
              macro_f1: candidateF1.trim() ? candidateF1.trim() : null,
              artifact_digest: "sha256:candidate-artifact-digest",
              recorded_at: nowIso,
            },
          ],
        },
      });
      setSelectedJobId(res.job_id);
      setTab("inspector");
      await refreshAll();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const handleDecideApproval = async (appr: ApprovalItem, decision: "approved" | "denied") => {
    setBusy(true);
    setErrorMsg("");
    try {
      await client.decideApproval(
        appr.approval_id,
        decision,
        appr.payload_digest,
        `Decided from Threadkeep Desktop (${decision})`,
      );
      await refreshAll();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const [probeTarget, setProbeTarget] = useState<string>("mistral:mistral-5-flash");

  const handleProbeModel = async () => {
    if (!token) return;
    const [prov, mod] = probeTarget.split(":") as ["mistral" | "gemini", string];
    setBusy(true);
    setProbeMsg(`Testing ${mod} structured-output probe...`);
    try {
      const res = await client.probeModel(prov, mod);
      setProbeMsg(res.ok ? `OK: ${res.detail}` : `Failed: ${res.detail}`);
    } catch (err) {
      setProbeMsg(`Error: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setBusy(false);
    }
  };

  const pendingApprovals = approvals.filter((a) => a.status === "pending");

  return (
    <div className="shell">
      <header className="topbar">
        <div className="brand">
          <h1>Threadkeep</h1>
          <span>
            {runtime ? `${runtime.model_provider} · ${runtime.model_name}` : "Operator Workbench"}
          </span>
        </div>
        <div className="controls">
          <input
            aria-label="API URL"
            value={apiUrl}
            onChange={(e) => setApiUrl(e.target.value)}
            placeholder="http://127.0.0.1:8000"
          />
          <input
            aria-label="Tenant ID"
            value={tenantId}
            onChange={(e) => setTenantId(e.target.value)}
            style={{ minWidth: 130 }}
          />
          <button className="btn btn-primary" onClick={connectLocalDev} disabled={busy}>
            {token ? "Reconnect" : "Connect"}
          </button>
          <select
            aria-label="Model Probe Target"
            value={probeTarget}
            onChange={(e) => setProbeTarget(e.target.value)}
            className="btn"
          >
            <option value="mistral:mistral-5-flash">mistral-5-flash</option>
            <option value="mistral:mistral-5-nano">mistral-5-nano</option>
            <option value="gemini:gemini-3-flash-preview">gemini-3-flash-preview</option>
          </select>
          <button
            className="btn"
            onClick={handleProbeModel}
            disabled={busy || !token}
            title="Verify live structured-output capability using API key in .env"
          >
            Probe Model
          </button>
        </div>
      </header>

      <div className="workspace">
        <aside className="sidebar">
          <section className="panel">
            <h2>Submit Experiment Monitor Job</h2>
            <div className="preset-row">
              {PRESETS.map((p) => (
                <button
                  key={p.label}
                  className="btn"
                  type="button"
                  onClick={() => {
                    setBaselineF1(p.baselineF1);
                    setCandidateF1(p.candidateF1);
                    setBaselineRev(p.baselineRev);
                    setCandidateRev(p.candidateRev);
                    setProviderMode(p.providerMode);
                  }}
                >
                  {p.label}
                </button>
              ))}
            </div>
            <div className="field">
              <label>Thread ID</label>
              <input value={threadId} onChange={(e) => setThreadId(e.target.value)} />
            </div>
            <div className="row-2">
              <div className="field">
                <label>Baseline macro-F1</label>
                <input value={baselineF1} onChange={(e) => setBaselineF1(e.target.value)} />
              </div>
              <div className="field">
                <label>Candidate macro-F1</label>
                <input value={candidateF1} onChange={(e) => setCandidateF1(e.target.value)} />
              </div>
            </div>
            <div className="row-2">
              <div className="field">
                <label>Baseline dataset rev</label>
                <input value={baselineRev} onChange={(e) => setBaselineRev(e.target.value)} />
              </div>
              <div className="field">
                <label>Candidate dataset rev</label>
                <input value={candidateRev} onChange={(e) => setCandidateRev(e.target.value)} />
              </div>
            </div>
            <div className="field">
              <label>Mock Inbox Provider Mode</label>
              <select
                value={providerMode}
                onChange={(e) => setProviderMode(e.target.value as "idempotent" | "non_idempotent")}
              >
                <option value="idempotent">Idempotent (key + receipt lookup)</option>
                <option value="non_idempotent">Non-idempotent (reconcile on lost response)</option>
              </select>
            </div>
            <button
              className="btn btn-primary"
              style={{ width: "100%" }}
              onClick={handleSubmitJob}
              disabled={busy || !token}
            >
              Submit Durable Job
            </button>
          </section>

          <section className="panel" style={{ flex: 1 }}>
            <h2>Jobs ({jobs.length})</h2>
            <div className="job-list">
              {jobs.length === 0 ? (
                <p className="muted">Connect and submit a job to begin.</p>
              ) : (
                jobs.map((j) => (
                  <button
                    key={j.job_id}
                    type="button"
                    className={`job-item ${j.job_id === selectedJobId ? "selected" : ""}`}
                    onClick={() => {
                      setSelectedJobId(j.job_id);
                      setTab("inspector");
                    }}
                  >
                    <div className="job-item-head">
                      <span className="mono">{j.job_id.slice(0, 16)}</span>
                      <span className={`status-text status-${j.status}`}>{j.status}</span>
                    </div>
                    <div className="muted" style={{ fontSize: 12 }}>
                      {j.thread_id} · rev {j.revision}
                    </div>
                    {j.wake_condition && (
                      <div style={{ fontSize: 12, marginTop: 4 }}>{j.wake_condition}</div>
                    )}
                  </button>
                ))
              )}
            </div>
          </section>
        </aside>

        <main className="main">
          {errorMsg && <div className="notice notice-error">{errorMsg}</div>}
          {probeMsg && (
            <div className={`notice ${probeMsg.startsWith("OK:") ? "notice-ok" : ""}`}>
              {probeMsg}
            </div>
          )}

          <nav className="tabs">
            <button
              type="button"
              className={`tab ${tab === "inspector" ? "active" : ""}`}
              onClick={() => setTab("inspector")}
            >
              Job Inspector
            </button>
            <button
              type="button"
              className={`tab ${tab === "approvals" ? "active" : ""}`}
              onClick={() => setTab("approvals")}
            >
              Approvals ({pendingApprovals.length} pending)
            </button>
            <button
              type="button"
              className={`tab ${tab === "inbox" ? "active" : ""}`}
              onClick={() => setTab("inbox")}
            >
              Mock Inbox Receipts ({inboxItems.length})
            </button>
          </nav>

          {tab === "inspector" && (
            <section className="panel">
              {!jobDetail ? (
                <p className="muted">Select a job to inspect its durable timeline, evidence, and operations.</p>
              ) : (
                <>
                  <div className="job-item-head">
                    <h2>{jobDetail.job.job_id}</h2>
                    <span className={`status-text status-${jobDetail.job.status}`}>
                      {jobDetail.job.status}
                    </span>
                  </div>
                  <p style={{ marginTop: 0 }}>{jobDetail.job.objective}</p>
                  {jobDetail.job.wake_condition && (
                    <div className="notice" style={{ marginBottom: 12 }}>
                      <strong>Wake condition:</strong> {jobDetail.job.wake_condition}
                    </div>
                  )}

                  <h2>Timeline ({jobDetail.timeline.length})</h2>
                  <table className="grid">
                    <thead>
                      <tr>
                        <th>Seq</th>
                        <th>Event</th>
                        <th>Summary</th>
                      </tr>
                    </thead>
                    <tbody>
                      {jobDetail.timeline.map((ev) => (
                        <tr key={ev.seq}>
                          <td className="mono">{ev.seq}</td>
                          <td className="mono">{ev.event_type}</td>
                          <td>{ev.summary}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>

                  {jobDetail.operations.length > 0 && (
                    <>
                      <h2 style={{ marginTop: 18 }}>Operation Ledger</h2>
                      <table className="grid">
                        <thead>
                          <tr>
                            <th>Operation</th>
                            <th>Destination</th>
                            <th>Status</th>
                            <th>Receipt</th>
                            <th>Action</th>
                          </tr>
                        </thead>
                        <tbody>
                          {jobDetail.operations.map((op) => (
                            <tr key={op.operation_id}>
                              <td className="mono">{op.operation_id}</td>
                              <td>{op.destination}</td>
                              <td className="mono">{op.status}</td>
                              <td className="mono">{op.provider_receipt_id ?? "—"}</td>
                              <td>
                                {op.status === "unknown" && (
                                  <button
                                    className="btn"
                                    onClick={async () => {
                                      await client.reconcileOperation(
                                        op.operation_id,
                                        "confirmed",
                                        `rcpt_manual_${Date.now()}`,
                                        "Reconciled via Threadkeep Desktop",
                                      );
                                      await refreshAll();
                                    }}
                                  >
                                    Reconcile Confirmed
                                  </button>
                                )}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </>
                  )}
                </>
              )}
            </section>
          )}

          {tab === "approvals" && (
            <section className="panel">
              <h2>External Write Approvals</h2>
              {approvals.length === 0 ? (
                <p className="muted">No approval requests recorded yet.</p>
              ) : (
                approvals.map((a) => (
                  <div
                    key={a.approval_id}
                    className="panel"
                    style={{ marginBottom: 12, background: "var(--surface-subtle)" }}
                  >
                    <div className="job-item-head">
                      <span className="mono">
                        {a.approval_id} · {a.tool_name} → {a.destination}
                      </span>
                      <span className={`status-text status-${a.status}`}>{a.status}</span>
                    </div>
                    <div className="muted" style={{ fontSize: 12 }}>
                      Digest: <span className="mono">{a.payload_digest}</span> · Policy:{" "}
                      {a.policy_version}
                    </div>
                    <p style={{ margin: "8px 0 4px" }}>
                      <strong>Rationale:</strong> {a.rationale}
                    </p>
                    <p style={{ margin: "0 0 8px" }}>
                      <strong>If declined:</strong> {a.decline_consequences}
                    </p>
                    <pre className="code-box">{a.redacted_preview}</pre>
                    {a.status === "pending" && (
                      <div className="controls">
                        <button
                          className="btn btn-primary"
                          disabled={busy}
                          onClick={() => handleDecideApproval(a, "approved")}
                        >
                          Approve (Digest-Bound)
                        </button>
                        <button
                          className="btn btn-danger"
                          disabled={busy}
                          onClick={() => handleDecideApproval(a, "denied")}
                        >
                          Deny
                        </button>
                      </div>
                    )}
                  </div>
                ))
              )}
            </section>
          )}

          {tab === "inbox" && (
            <section className="panel">
              <h2>Local Mock Inbox Receipts ({inboxItems.length})</h2>
              {inboxItems.length === 0 ? (
                <p className="muted">No messages posted to the local mock inbox yet.</p>
              ) : (
                inboxItems.map((item) => (
                  <div key={item.receipt_id} className="panel" style={{ marginBottom: 12 }}>
                    <div className="job-item-head">
                      <span className="mono">{item.receipt_id}</span>
                      <span className="muted">{item.destination}</span>
                    </div>
                    <div className="muted mono" style={{ fontSize: 11 }}>
                      idempotency_key={item.provider_idempotency_key ?? "none"}
                    </div>
                    <pre className="code-box">{JSON.stringify(item.payload, null, 2)}</pre>
                  </div>
                ))
              )}
            </section>
          )}
        </main>
      </div>
    </div>
  );
}
