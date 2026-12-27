import { invoke } from "@tauri-apps/api/core";

export interface RuntimeInfo {
  env: string;
  auth_mode: string;
  model_provider: string;
  model_name: string;
  mistral_configured: boolean;
  mistral_model: string;
  gemini_configured: boolean;
  gemini_model: string;
  gemini_thinking_level: string;
  writes_disabled: boolean;
  allowed_destinations: string[];
}

export interface JobSummary {
  job_id: string;
  tenant_id: string;
  thread_id: string;
  workflow_id: string;
  temporal_run_id: string | null;
  status: string;
  revision: number;
  objective: string;
  wake_condition: string | null;
  created_at: string;
  updated_at: string;
}

export interface ApprovalItem {
  approval_id: string;
  job_id: string;
  operation_id: string;
  tool_name: string;
  destination: string;
  payload_digest: string;
  redacted_preview: string;
  rationale: string;
  decline_consequences: string;
  policy_version: string;
  status: string;
  reviewer_id: string | null;
  expires_at: string;
  created_at: string;
}

export interface OperationItem {
  operation_id: string;
  job_id: string;
  tool_name: string;
  destination: string;
  status: string;
  fencing_token: number;
  provider_idempotency_key: string | null;
  provider_receipt_id: string | null;
  error_message: string | null;
}

export interface TimelineEvent {
  seq: number;
  event_type: string;
  summary: string;
  payload: Record<string, unknown>;
  created_at: string;
}

export interface JobDetail {
  job: JobSummary;
  checkpoint: Record<string, unknown> | null;
  operations: OperationItem[];
  approvals: ApprovalItem[];
  timeline: TimelineEvent[];
}

export interface InboxItem {
  receipt_id: string;
  destination: string;
  provider_idempotency_key: string | null;
  payload: Record<string, unknown>;
  created_at: string;
}

export interface DesktopRuntimeConfig {
  api_url: string;
  platform: string;
  arch: string;
  app_version: string;
}

export async function getDesktopConfig(): Promise<DesktopRuntimeConfig | null> {
  try {
    return await invoke<DesktopRuntimeConfig>("get_desktop_runtime_config");
  } catch {
    return null;
  }
}

export class ThreadkeepClient {
  constructor(
    public readonly baseUrl: string,
    public readonly token: string,
  ) {}

  private headers(extra?: Record<string, string>): HeadersInit {
    return {
      "Content-Type": "application/json",
      ...(this.token ? { Authorization: `Bearer ${this.token}` } : {}),
      ...extra,
    };
  }

  private async request<T>(path: string, init?: RequestInit): Promise<T> {
    const resp = await fetch(`${this.baseUrl.replace(/\/$/, "")}${path}`, init);
    if (!resp.ok) {
      const text = await resp.text();
      throw new Error(`HTTP ${resp.status}: ${text}`);
    }
    return (await resp.json()) as T;
  }

  async runtimeInfo(): Promise<RuntimeInfo> {
    return this.request<RuntimeInfo>("/v1/runtime/info");
  }

  async mintDevToken(tenantId: string, principalId: string): Promise<{ token: string }> {
    const q = new URLSearchParams({ tenant_id: tenantId, principal_id: principalId });
    return this.request<{ token: string }>(`/v1/dev/token?${q.toString()}`, { method: "POST" });
  }

  async probeModel(
    provider?: "mistral" | "gemini",
    model?: string,
  ): Promise<{ ok: boolean; provider: string; model: string; detail: string }> {
    const q = new URLSearchParams();
    if (provider) q.set("provider", provider);
    if (model) q.set("model", model);
    const suffix = q.toString() ? `?${q.toString()}` : "";
    return this.request(`/v1/runtime/probe-model${suffix}`, {
      method: "POST",
      headers: this.headers(),
    });
  }

  async listJobs(): Promise<JobSummary[]> {
    const res = await this.request<{ items: JobSummary[] }>("/v1/jobs", {
      headers: this.headers(),
    });
    return res.items;
  }

  async getJob(jobId: string): Promise<JobDetail> {
    return this.request<JobDetail>(`/v1/jobs/${encodeURIComponent(jobId)}`, {
      headers: this.headers(),
    });
  }

  async submitJob(params: {
    thread_id: string;
    objective: string;
    input_payload: Record<string, unknown>;
    idempotency_key: string;
  }): Promise<{ job_id: string; event_id: string; thread_seq: number; replayed: boolean }> {
    return this.request("/v1/jobs", {
      method: "POST",
      headers: this.headers({ "Idempotency-Key": params.idempotency_key }),
      body: JSON.stringify({
        thread_id: params.thread_id,
        objective: params.objective,
        input_payload: params.input_payload,
      }),
    });
  }

  async listApprovals(): Promise<ApprovalItem[]> {
    const res = await this.request<{ items: ApprovalItem[] }>("/v1/approvals", {
      headers: this.headers(),
    });
    return res.items;
  }

  async decideApproval(
    approvalId: string,
    decision: "approved" | "denied",
    expectedDigest: string,
    note?: string,
  ): Promise<ApprovalItem> {
    return this.request<ApprovalItem>(`/v1/approvals/${encodeURIComponent(approvalId)}/decide`, {
      method: "POST",
      headers: this.headers(),
      body: JSON.stringify({
        decision,
        expected_payload_digest: expectedDigest,
        note: note || undefined,
      }),
    });
  }

  async reconcileOperation(
    operationId: string,
    status: "confirmed" | "failed",
    receiptId: string,
    note: string,
  ): Promise<OperationItem> {
    return this.request<OperationItem>(
      `/v1/operations/${encodeURIComponent(operationId)}/reconcile`,
      {
        method: "POST",
        headers: this.headers(),
        body: JSON.stringify({
          status,
          provider_receipt_id: receiptId || null,
          note,
        }),
      },
    );
  }

  async listInbox(): Promise<InboxItem[]> {
    const res = await this.request<{ items: InboxItem[] }>("/v1/mock-inbox", {
      headers: this.headers(),
    });
    return res.items;
  }
}
