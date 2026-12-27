# Choosing the decision model for a job

The decision model reviews an experiment comparison. The chat model answers questions in a conversation. Changing one leaves the other alone.

## In the desktop

1. Open **New job**, **Review draft** or **Retry**. Pick a **Decision model**. For the lowest listed live rates, start with Mistral 5 Nano and leave **Economy** on.
2. Leave **Fallback model** at **None** to limit the job to one provider. Or choose Gemini as a fallback for Mistral, or Mistral for Gemini. The picker shows the reference input and output rates for each model.
3. Check what both providers can receive. **Use shared memory** is off by default. Confirm paid requests and start the job. The selection alone makes no request.
4. To switch later, open a job you created and choose **Change model** while it is queued, waiting for your input or sleeping. Save the new route, then answer any pending question. Saving leaves the wake condition in place. A clarification follows the job to its next decision.
5. Inspect **Evidence → Model decisions**. The attempt list shows primary and fallback outcomes and available usage. The decision list shows the result the workflow used. **Workspace → Spend & models** separates known, reserved and unknown amounts.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../../site/assets/routing-dark.png" />
  <img src="../../site/assets/routing-light.png" alt="A paused comparison switches to Gemini 3 Flash with Mistral 5 Flash as its fallback." width="100%" />
</picture>

*Local fixture with simulated providers. Changing the route requires fresh consent.*

An active call, pending approval or operation under reconciliation cannot be redirected. Prior decisions, amounts, approvals and receipts stay recorded. A retry creates a new job with its own route. Confirmed effects are eligible for reuse under the existing retry policy.

## Configuration

From the repository root, install the [desktop dependencies](../../README.md#desktop) and run `./scripts/desktop`. The launcher starts in offline mode unless you set another default in the shell. For loopback development with local authentication, it exposes configured job models to authorized users. On other deployments, enable both providers with `THREADKEEP_ENABLE_LIVE_DECISIONS=true` on the API and worker. Configure server credentials with `GEMINI_API_KEY` and `MISTRAL_API_KEY` (also accepts `MISTRAL_API`). Restart the services after changes. Keep keys in a secret manager or ignored local environment file.

| Selector | Default target | Server setting |
|---|---|---|
| `fixture` | Local rules and offline fixture | `THREADKEEP_MODEL_PROVIDER=fixture` |
| `mistral-nano` | `mistral-5-nano` | `THREADKEEP_MISTRAL_NANO_MODEL` |
| `mistral-flash` | `mistral-5-flash` | `THREADKEEP_MISTRAL_FLASH_MODEL` |
| `gemini` | `gemini-3-flash-preview`, low thinking | `THREADKEEP_GEMINI_MODEL`, `THREADKEEP_GEMINI_THINKING_LEVEL` |
| `gemini-medium` | Same Gemini model, medium thinking | Offered when the configured level is minimal or low |
| `openai-compatible` | Configured server endpoint | Requires `THREADKEEP_MODEL_PROVIDER=openai_compatible`, a base URL and a model name |

For an offline-only installation, set `THREADKEEP_MODEL_PROVIDER=fixture`, `THREADKEEP_ENABLE_LIVE_DECISIONS=false` and `THREADKEEP_ENABLE_LIVE_CHAT=false`. Setting a live default provider separately enables that provider for authorized jobs. Live chat has its own [configuration and data controls](conversations.md). No model tools execute autonomously.

The API resolves aliases to model names, providers and thinking levels. The worker checks that the same targets are still configured. A missing pin or an explicitly requested Economy policy that a server can no longer honor requires a new choice. Older jobs created before model selection have no stored route and use the deployment default.

## What crosses the provider boundary

The primary and authorized fallback may each receive the objective, comparison, destination, selected checkpoint context and a review clarification. Full review can also include artifact references. With shared memory enabled, up to three relevant workspace snippets can go to both providers. Private notes are excluded from decisions. Treat the objective and any clarification as data you will share. Remove secrets before submission. Built-in filters cover common credential patterns only.

The worker checks PostgreSQL for the decision before reserving funds. Receipts and explicit rejections settle locally. With Economy enabled, missing inputs, incompatible dataset revisions and below-threshold results are also handled locally. A flagged report gets a short review capped at 512 output tokens. The model can request human review, ask for clarification or fail the decision. The worker supplies the prepared draft reference and destination. The separate approval and delivery checks still apply.

With Economy off, the worker offers the [full typed decision set](decision-schemas.json) and validates proposed actions against the comparison and prepared report. An offline choice never contacts a provider.

## Retries and charges

- Each position in a decision route has a separate database reservation. The HTTP clients have automatic retries disabled. A repeated delivery of an already finished step returns the saved decision.
- A definite rejection, an unusable answer or a provider server error can advance once to the selected fallback if the remaining daily budget covers it. A fallback can cost extra. Both providers may charge for a request whose output failed validation.
- A timeout or interrupted request with an uncertain outcome stops automatic repurchase. Inspect the spend ledger before manually retrying. A server error without usage can leave an unknown charge even if the fallback succeeds.
- Usage-based costs use the [reference rates](../../packages/adapters/src/threadkeep_adapters/model.py) and Decimal arithmetic. They are estimates. Verify invoices with each provider. The [matched offline scenarios](benchmarks.md#decision-traffic) quantify request volume and prompt size.

## API contract

Run `uv run --locked alembic upgrade head` before upgrading the API and worker. Migrations add route pins, attempt metadata, memory controls and usage fields. Existing jobs can have a null route.

- `GET /v1/decision-models` returns authorized options, the configured default, reference rates and capability flags. It requires `jobs:read`.
- Include the following optional field on `POST /v1/jobs` or `POST /v1/jobs/{job_id}/retry`. Send an `Idempotency-Key` for these requests. Omitting the whole field selects the server default for new jobs or inherits the parent route on retry. An explicit primary with no fallback selects that model alone.

```json
{
  "decision_route": {
    "primary": "mistral-nano",
    "fallback": "gemini",
    "economy": true,
    "use_memory": false
  }
}
```

- `PUT /v1/jobs/{job_id}/decision-route` requires the route and both current revisions from `GET /v1/jobs/{job_id}`. For example, a reader of job revision 2 and route revision 0 may send the following body.

```json
{
  "expected_revision": 2,
  "expected_route_revision": 0,
  "decision_route": {
    "primary": "gemini",
    "fallback": "mistral-flash",
    "economy": true,
    "use_memory": true
  }
}
```

All mutations require `jobs:write`. Live routes additionally require `jobs:live`, including inherited live routes. Using notes requires `memory:read`. The API rejects arbitrary URLs, credentials, unknown aliases and incompatible pairs. A stale update returns HTTP 409. Refresh and review the current state before trying again. The job timeline and audit record identify a successful change. See the [OpenAPI contract](openapi.json) and [worker tests](../../tests/integration/test_decision_worker.py).
