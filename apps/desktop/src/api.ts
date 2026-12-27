import { invoke } from "@tauri-apps/api/core";

export interface RoutingTiers {
  tier0_fast_path: boolean;
  tier1_model: string;
  tier2_escalation_model: string | null;
}

export interface RuntimeInfo {
  env: string;
  auth_mode: string;
  model_provider: string;
  model_name: string;
  routing_tiers?: RoutingTiers;
  mistral_configured: boolean;
  mistral_nano_model?: string;
  mistral_flash_model?: string;
  mistral_model: string;
  gemini_configured: boolean;
  gemini_model: string;
  gemini_thinking_level: string;
  writes_disabled: boolean;
  allowed_destinations: string[];
}

export interface DecisionModel {
  id: string;
  name: string;
  provider: "fixture" | "mistral" | "gemini" | "openai_compatible";
  thinking: string | null;
  input_per_million?: string | null;
  output_per_million?: string | null;
}
export interface DecisionRoute<T = string> {
  primary: T;
  fallback: T | null;
  economy: boolean;
  use_memory: boolean;
}
export interface DecisionCatalog {
  default: DecisionRoute;
  models: DecisionModel[];
  economy_available: boolean;
  memory_available: boolean;
  memory_writable: boolean;
}
export interface DecisionAttempt {
  decision_id: string;
  number: number;
  target: DecisionModel;
  input_tokens: number | null;
  output_tokens: number | null;
  outcome: string;
  status: string;
  actual_usd: string | null;
  reserved_usd: string;
}

export interface JobSummary {
  decision_route: DecisionRoute<DecisionModel> | null;
  route_revision: number;
  job_id: string;
  tenant_id: string;
  thread_id: string;
  workflow_id: string;
  temporal_run_id: string | null;
  status: string;
  revision: number;
  objective: string;
  wake_condition: string | null;
  parent_job_id?: string | null;
  effect_reuse_policy?: string;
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
  args_digest: string;
  draft_artifact_id: string | null;
  fencing_token: number;
  provider_idempotency_key: string | null;
  provider_receipt_id: string | null;
  error_message: string | null;
}

export interface DecisionSummary {
  decision_id: string;
  step_index: number;
  model_version: string;
  prompt_version: string;
  decision_kind: string;
  source: string;
  memory_count: number;
  input_tokens: number;
  output_tokens: number;
  cost_usd: string;
  created_at: string;
}

export interface UsageSummary {
  local_decisions: number;
  provider_attempts: number;
  unknown_usd: string;
  total_input_tokens: number;
  total_output_tokens: number;
  total_cost_usd: string;
  decision_count: number;
}

export interface ArtifactLink {
  artifact_id: string;
  signed_url: string;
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
  comparison_ref: string | null;
  checkpoint: Record<string, unknown> | null;
  operations: OperationItem[];
  approvals: ApprovalItem[];
  decisions?: DecisionSummary[];
  decision_attempts: DecisionAttempt[];
  usage_summary?: UsageSummary;
  artifact_links?: ArtifactLink[];
  timeline: TimelineEvent[];
}

export interface InboxItem {
  receipt_id: string;
  destination: string;
  provider_idempotency_key: string | null;
  payload: Record<string, unknown>;
  created_at: string;
}

export interface RecallEvaluation {
  baseline: string;
  candidate: string;
  feedback_policy: string;
  queries: number;
  gold: number;
  baseline_hits: number;
  candidate_hits: number;
  baseline_irrelevant: number;
  candidate_irrelevant: number;
  baseline_precision?: string | null;
  candidate_precision?: string | null;
  baseline_snippet_bytes?: number;
  candidate_snippet_bytes?: number;
  no_match_queries: number;
  baseline_abstentions: number;
  candidate_abstentions: number;
  losses: number;
  variation_queries: number;
  variation_losses: number;
  checks: number;
  failed: number;
  pairs: number;
  preferred_before: number;
  preferred_after: number;
  feedback_passed: boolean;
  verdict: "eligible" | "unchanged" | "rejected";
}

export type MemoryPreference = "normal" | "prefer" | "hide";
export type RecallBackend = "postgres" | "postgres-fallback" | "mem0";
export interface MemorySource {
  memory_id: string;
  content: string;
  scope: "private" | "tenant";
  preference: MemoryPreference;
}
export interface MemoryItem {
  memory_id: string;
  kind: string;
  scope: "private" | "tenant";
  can_delete?: boolean;
  content: string;
  source_event_id: string;
  confidence: string;
  corroborated: boolean;
  created_at: string;
}

export interface ScheduleItem {
  schedule_id: string;
  thread_id: string;
  cron_expression: string;
  timezone: string;
  overlap_policy: string;
  catchup_window_seconds: number;
  objective: string;
  active: boolean;
  temporal_synced?: boolean;
  created_at?: string;
}

export interface BudgetSummary {
  tenant_id: string;
  daily_limit_usd: string;
  actual_usd: string;
  reserved_usd: string;
  unknown_usd: string;
  remaining_usd: string;
  chat_turn_count: number;
  max_concurrent_jobs: number;
  decision_count: number;
  input_tokens: number;
  output_tokens: number;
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

export interface JobDraft {
  baseline_macro_f1: string | null;
  candidate_macro_f1: string | null;
  threshold: string | null;
  dataset_revision: string | null;
}

export interface Comparison extends JobDraft {
  comparable: boolean;
  should_report: boolean;
  macro_f1_drop: string | null;
  baseline_run_id: string | null;
  candidate_run_id: string | null;
  error_code: string | null;
  reason: string;
}

export interface EvidenceSnapshot extends Partial<Comparison> {
  job_id: string;
  revision: number;
  status: string;
  comparison_digest?: string;
  comparison_ref?: string;
  destination?: string;
  receipt_id?: string;
  approval?: string;
  operation?: string;
}

export interface ChatModel {
  id: string;
  name: string;
  live: boolean;
  provider: "mistral" | "gemini" | "openai_compatible" | "fixture";
}

export type Intent = "chat" | "draft";
export type TurnStatus =
  "queued" | "running" | "completed" | "failed" | "cancelled";
export interface Turn {
  turn_id: string;
  thread_seq: number;
  intent: Intent;
  use_memory: boolean;
  memory_count: number;
  message: string;
  status: TurnStatus;
  model_id: string;
  model_name: string;
  answer: string | null;
  error: string | null;
  evidence: EvidenceSnapshot | null;
  draft: JobDraft | null;
  created_at: string;
  input_tokens: number;
  output_tokens: number;
  estimated_cost_usd: string | null;
}

export interface ChatSummary {
  thread_id: string;
  job_id: string | null;
  title: string;
  revision: number;
  updated_at: string;
}
export interface Conversation extends ChatSummary {
  turns: Turn[];
  has_older: boolean;
}

export type SendTurn = {
  message: string;
  use_memory: boolean;
  intent: Intent;
  model_id: string;
  job_id?: string;
};

export function errorText(error: unknown) {
  if (
    error instanceof TypeError &&
    /fetch|network|load failed/i.test(error.message)
  )
    return "The API is unreachable. Check the server and your connection.";
  return error instanceof Error
    ? error.message
    : "The request could not be completed.";
}

export async function digest(value: string | ArrayBuffer) {
  const bytes =
    typeof value === "string" ? new TextEncoder().encode(value) : value;
  const hash = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
  return (
    "sha256:" +
    Array.from(hash, (n) => n.toString(16).padStart(2, "0")).join("")
  );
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
    const resp = await fetch(`${this.baseUrl.replace(/\/$/, "")}${path}`, {
      cache: "no-store",
      redirect: "error",
      ...init,
    });
    if (!resp.ok) {
      const payload = await resp.json().catch(() => null);
      const detail = payload?.detail;
      const message =
        typeof detail === "string"
          ? detail
          : Array.isArray(detail)
            ? detail[0]?.msg
            : detail?.message;
      throw new Error(message || `Request failed (${resp.status}).`);
    }
    if (resp.status === 204) return undefined as T;
    return (await resp.json()) as T;
  }

  async runtimeInfo(): Promise<RuntimeInfo> {
    return this.request<RuntimeInfo>("/v1/runtime/info");
  }

  async mintDevToken(
    tenantId: string,
    principalId: string,
  ): Promise<{ token: string }> {
    const q = new URLSearchParams({
      tenant_id: tenantId,
      principal_id: principalId,
    });
    return this.request<{ token: string }>(`/v1/dev/token?${q.toString()}`, {
      method: "POST",
    });
  }

  async probeModel(
    provider?: "mistral" | "gemini" | "openai_compatible",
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
    const res = await this.request<{ items: JobSummary[] }>(
      "/v1/jobs?limit=200",
      {
        headers: this.headers(),
      },
    );
    return res.items;
  }

  async getJob(jobId: string): Promise<JobDetail> {
    return this.request<JobDetail>(`/v1/jobs/${encodeURIComponent(jobId)}`, {
      headers: this.headers(),
    });
  }

  async decisionCatalog(): Promise<DecisionCatalog> {
    return this.request("/v1/decision-models", { headers: this.headers() });
  }

  async changeRoute(
    job: JobSummary,
    route: DecisionRoute,
  ): Promise<JobSummary> {
    return this.request(
      `/v1/jobs/${encodeURIComponent(job.job_id)}/decision-route`,
      {
        method: "PUT",
        headers: this.headers(),
        body: JSON.stringify({
          decision_route: route,
          expected_revision: job.revision,
          expected_route_revision: job.route_revision,
        }),
      },
    );
  }

  async submitJob(params: {
    decision_route: DecisionRoute;
    thread_id: string;
    objective: string;
    input_payload: Record<string, unknown>;
    idempotency_key: string;
  }): Promise<{
    job_id: string;
    event_id: string;
    thread_seq: number;
    replayed: boolean;
  }> {
    return this.request("/v1/jobs", {
      method: "POST",
      headers: this.headers({ "Idempotency-Key": params.idempotency_key }),
      body: JSON.stringify({
        thread_id: params.thread_id,
        objective: params.objective,
        input_payload: params.input_payload,
        decision_route: params.decision_route,
      }),
    });
  }

  async sendInput(
    jobId: string,
    message: string,
    data: Record<string, unknown>,
    key = crypto.randomUUID() as string,
  ): Promise<{ event_id: string; thread_seq: number }> {
    return this.request(`/v1/jobs/${encodeURIComponent(jobId)}/input`, {
      method: "POST",
      headers: this.headers({ "Idempotency-Key": `desktop-in-${key}` }),
      body: JSON.stringify({ message, data }),
    });
  }

  async cancelJob(
    jobId: string,
    key = crypto.randomUUID() as string,
  ): Promise<{ status: string }> {
    return this.request(`/v1/jobs/${encodeURIComponent(jobId)}/cancel`, {
      method: "POST",
      headers: this.headers({ "Idempotency-Key": `desktop-cancel-${key}` }),
    });
  }

  async retryJob(
    jobId: string,
    effectReusePolicy: "reuse_confirmed" | "none",
    route: DecisionRoute,
    key = crypto.randomUUID() as string,
  ): Promise<{ job_id: string; parent_job_id: string }> {
    return this.request(`/v1/jobs/${encodeURIComponent(jobId)}/retry`, {
      method: "POST",
      headers: this.headers({ "Idempotency-Key": `desktop-retry-${key}` }),
      body: JSON.stringify({
        effect_reuse_policy: effectReusePolicy,
        decision_route: route,
      }),
    });
  }

  async fetchSignedArtifact(
    signedUrl: string,
  ): Promise<{ sha256: string; body: string }> {
    if (!signedUrl.startsWith("/v1/artifacts/"))
      throw new Error("Unexpected artifact URL.");
    const resp = await fetch(`${this.baseUrl}${signedUrl}`, {
      headers: this.headers(),
      redirect: "error",
      cache: "no-store",
    });
    if (!resp.ok)
      throw new Error(
        "Evidence unavailable. Refresh the job to request a new link.",
      );
    const bytes = await resp.arrayBuffer();
    const sha256 = await digest(bytes);
    if (sha256 !== resp.headers.get("X-Content-SHA256"))
      throw new Error("The evidence digest does not match.");
    return { sha256, body: new TextDecoder().decode(bytes) };
  }

  async models() {
    return this.request<ChatModel[]>("/v1/chat/models", {
      headers: this.headers(),
    });
  }
  async conversations(job?: string, offset = 0) {
    const query = new URLSearchParams({ limit: "100", offset: String(offset) });
    if (job) query.set("job_id", job);
    return this.request<ChatSummary[]>(`/v1/conversations?${query}`, {
      headers: this.headers(),
    });
  }
  async conversation(id: string, before?: number) {
    return this.request<Conversation>(
      `/v1/conversations/${encodeURIComponent(id)}${before ? "?before=" + before : ""}`,
      { headers: this.headers() },
    );
  }
  async sendTurn(id: string | undefined, turn: SendTurn, key: string) {
    const path = id
      ? `/v1/conversations/${encodeURIComponent(id)}/turns`
      : "/v1/conversations";
    return this.request<{
      thread_id: string;
      turn_id: string;
      replayed: boolean;
    }>(path, {
      method: "POST",
      headers: this.headers({ "Idempotency-Key": key }),
      body: JSON.stringify(turn),
    });
  }
  async stopTurn(id: string, turn: string) {
    return this.request<void>(
      `/v1/conversations/${encodeURIComponent(id)}/turns/${encodeURIComponent(turn)}/cancel`,
      { method: "POST", headers: this.headers() },
    );
  }
  async changeChat(id: string, title?: string) {
    return this.request<void>(`/v1/conversations/${encodeURIComponent(id)}`, {
      method: title ? "PATCH" : "DELETE",
      headers: this.headers(),
      body: title ? JSON.stringify({ title }) : undefined,
    });
  }

  async stream(
    kind: "jobs" | "conversations",
    id: string,
    cursor: number,
    signal: AbortSignal,
    onEvent: (sequence: number, event: string) => void,
    onOpen: () => void,
  ) {
    const response = await fetch(
      `${this.baseUrl}/v1/${kind}/${encodeURIComponent(id)}/events`,
      {
        headers: this.headers({
          Accept: "text/event-stream",
          "Last-Event-ID": String(cursor),
        }),
        signal,
        cache: "no-store",
        redirect: "error",
      },
    );
    if (!response.ok || !response.body)
      throw new Error(`Event stream unavailable (${response.status}).`);
    onOpen();
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    try {
      while (!signal.aborted) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        // A CRLF delimiter or multi-byte character can be split across network reads.
        const frames = buffer.split(/\r?\n\r?\n/);
        buffer = frames.pop() ?? "";
        for (const frame of frames) {
          const lines = frame.split(/\r?\n/);
          if (!lines.some((line) => line.startsWith("data:"))) continue;
          const field = (name: string) =>
            lines
              .find((line) => line.startsWith(name + ":"))
              ?.slice(name.length + 1)
              .trim();
          onEvent(Number(field("id") ?? 0), field("event") ?? "message");
        }
      }
    } finally {
      reader.releaseLock();
    }
  }

  async listApprovals(): Promise<ApprovalItem[]> {
    const res = await this.request<{ items: ApprovalItem[] }>(
      "/v1/approvals?limit=200",
      {
        headers: this.headers(),
      },
    );
    return res.items;
  }

  async decideApproval(
    approvalId: string,
    decision: "approved" | "denied",
    expectedDigest: string,
    note?: string,
  ): Promise<ApprovalItem> {
    return this.request<ApprovalItem>(
      `/v1/approvals/${encodeURIComponent(approvalId)}/decide`,
      {
        method: "POST",
        headers: this.headers(),
        body: JSON.stringify({
          decision,
          expected_payload_digest: expectedDigest,
          note: note || undefined,
        }),
      },
    );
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

  async recallEvaluation() {
    return this.request<RecallEvaluation | null>("/v1/memory/evaluation", {
      headers: this.headers(),
    });
  }

  async searchMemory(query: string) {
    return this.request<{
      items: (MemoryItem & MemorySource)[];
      backend: RecallBackend;
      prompt_policy: string | null;
      semantic_enabled: boolean;
      can_write: boolean;
    }>("/v1/memory/search", {
      method: "POST",
      headers: this.headers(),
      body: JSON.stringify({ q: query, limit: 50 }),
    });
  }

  async addMemory(
    content: string,
    scope: MemoryItem["scope"],
  ): Promise<MemoryItem> {
    return this.request<MemoryItem>("/v1/memory", {
      method: "POST",
      headers: this.headers(),
      body: JSON.stringify({
        content,
        kind: "semantic",
        scope,
        corroborated: true,
      }),
    });
  }

  async setMemoryPreference(memoryId: string, preference: MemoryPreference) {
    return this.request<{ preference: MemoryPreference }>(
      `/v1/memory/${encodeURIComponent(memoryId)}/preference`,
      {
        method: "PUT",
        headers: this.headers(),
        body: JSON.stringify({ preference }),
      },
    );
  }

  async memorySources(threadId: string, turnId: string) {
    return this.request<{
      items: MemorySource[];
      count: number;
      backend: RecallBackend | null;
      policy: string | null;
      can_write: boolean;
    }>(
      `/v1/conversations/${encodeURIComponent(threadId)}/turns/${encodeURIComponent(turnId)}/memory`,
      {
        headers: this.headers(),
        cache: "no-store",
      },
    );
  }

  async deleteMemory(memoryId: string): Promise<void> {
    await this.request(`/v1/memory/${encodeURIComponent(memoryId)}`, {
      method: "DELETE",
      headers: this.headers(),
    });
  }

  async listSchedules(): Promise<ScheduleItem[]> {
    const res = await this.request<{ items: ScheduleItem[] }>("/v1/schedules", {
      headers: this.headers(),
    });
    return res.items;
  }

  async createSchedule(params: {
    thread_id: string;
    cron_expression: string;
    timezone: string;
    objective: string;
  }): Promise<ScheduleItem> {
    return this.request<ScheduleItem>("/v1/schedules", {
      method: "POST",
      headers: this.headers(),
      body: JSON.stringify(params),
    });
  }

  async deleteSchedule(scheduleId: string): Promise<void> {
    await this.request(`/v1/schedules/${encodeURIComponent(scheduleId)}`, {
      method: "DELETE",
      headers: this.headers(),
    });
  }

  async budgetSummary(): Promise<BudgetSummary> {
    return this.request<BudgetSummary>("/v1/budgets/summary", {
      headers: this.headers(),
    });
  }
}
