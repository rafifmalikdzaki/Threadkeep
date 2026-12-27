# Threadkeep Incident Runbooks

Every actionable Prometheus alert in [alerts.yml](file:///home/dzakirm/Research/Threadkeep/deploy/observability/alerts.yml) maps to a procedure below.

## 1. Outbox Lag (`ThreadkeepOutboxLagHigh`) {#outbox-lag}
- **Trigger:** `threadkeep_outbox_lag_seconds > 30` for 2m.
- **Triage:**
  1. Check `threadkeep-relay` pod health and Temporal frontend connectivity.
  2. Query `SELECT status, COUNT(*), MIN(created_at) FROM outbox_events WHERE status != 'delivered' GROUP BY status;`.
  3. Inspect `last_error` on `quarantined` rows.
- **Mitigation:** Scale `threadkeep-relay` replicas (safe due to `FOR UPDATE SKIP LOCKED`), resolve Temporal connectivity, then replay quarantined rows via audited `POST /v1/outbox/{outbox_id}/redeliver`.

## 2. Unknown External Effect (`ThreadkeepUnknownExternalEffect`) {#unknown-external-effect}
- **Trigger:** Any external write transitions to `operations.status = 'unknown'` and job enters `reconciling`.
- **Rule:** **Never blind-resend** a non-idempotent operation.
- **Triage & Resolution:**
  1. Inspect operation details (`threadkeep inspect <job_id>`).
  2. Check provider audit logs / inbox for the exact destination and timestamp window.
  3. If committed remotely, capture the remote receipt ID and run `threadkeep reconcile <operation_id> --status confirmed --receipt-id <rcpt>`.
  4. If confirmed not committed remotely, run `threadkeep reconcile <operation_id> --status failed --note "..."`.

## 3. Approval Backlog (`ThreadkeepApprovalBacklogHigh`) {#approval-backlog}
- **Trigger:** `threadkeep_approvals_pending > 50` for 10m.
- **Triage:** List oldest pending approvals per tenant; verify reviewer notifications and expiry windows. Note that approval waits do **not** consume active execution time budget or worker slots.

## 4. Budget Exhausted (`ThreadkeepBudgetExhausted`) {#budget-exhausted}
- **Trigger:** Daily tenant spend cap, per-wake step cap, or active execution wall-time cap reached.
- **Triage:** Inspect `budget_reservations` for `status = 'unknown'` conservative holds from ambiguous model failures. Verify no runaway loop before raising tenant daily limits.

## 5. Provider Errors (`ThreadkeepProviderErrors`) {#provider-errors}
- **Trigger:** Elevated external tool failures or HTTP 429 rate limits.
- **Mitigation:** If external provider is degraded or misbehaving, activate the emergency write-disable switch (`THREADKEEP_WRITES_DISABLED=true`) immediately to halt all outbound writes while preserving read/inspection paths.
