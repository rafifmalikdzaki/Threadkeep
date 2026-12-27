# Future Design: Multi-Agent Child Workflows

Multi-agent delegation is intentionally deferred until single-agent replay, approval fencing, and tenant isolation pass all deterministic and fault-injection gates.

## Proposed Child-Workflow Architecture
- **Orchestration:** A parent `ThreadWorkflow` spawns bounded Temporal child workflows (`DelegateWorkflow`) with deterministic IDs `child:{tenant_id}:{parent_job_id}:{step_id}`.
- **Bounded Depth:** Hard maximum recursion depth `max_depth = 2` enforced in both `core` policy and workflow start payload; child workflows at `depth == max_depth` cannot spawn further children.
- **Scoped Capabilities:** A child receives a strict subset of the parent's `Principal.scopes` and `PolicyConfig.allowed_tools` (monotonic attenuation — never privilege escalation). External write tools (`inbox.post`) remain owned by the parent approval boundary unless explicitly delegated with a narrower destination allowlist.
- **Shared Budget Reservations:** Child model calls reserve spend against the parent's `tenant_id` and `root_job_id` atomic PostgreSQL `budget_reservations` ledger so total steps, active seconds, and daily USD spend are globally bounded across the delegation tree.
- **Cancellation & Replay:** Parent cancellation propagates via Temporal `ParentClosePolicy.REQUEST_CANCEL`; child outcomes return immutable artifact digests rather than raw payloads to keep parent history compact.
