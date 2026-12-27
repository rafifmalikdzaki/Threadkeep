# Conversations and job review

In the desktop app, **New chat** starts a private conversation. For questions about a particular run, select the job and type in its **Thread** tab. **Sources** shows the job revision, comparison and delivery state used for that answer. Opening **Evidence** shows the current records, which can be newer.

Try a comparison with the offline example.

1. Choose **New chat** and **Draft a comparison**.
2. Send `Compare baseline 0.792 and candidate 0.765 on dataset ds-rev-2026-12 with threshold 0.020.`
3. Choose **Review draft**, check the values and destination, then choose **Start job**. Closing the draft leaves the queue unchanged.
4. Open the waiting job and ask `Why did this trigger an alert?` The difference is 0.027, which exceeds the threshold by 0.007. The pending approval remains open.
5. Choose **Review request** to examine the actual payload, digest and destination. A reviewer can decline or approve that operation. If delivery becomes uncertain, inspect the inbox and record the outcome against the operation.

## General chat

The default offline fixture explains recorded evidence and prepares example jobs. To ask general questions, enable an inference provider on **both the API and worker**. Keep keys in an ignored local `.env` or a server-side secret manager. The desktop accepts a bearer session and gets model choices from the API. It never needs a provider key.

| Setting | Value |
|---|---|
| `THREADKEEP_ENABLE_LIVE_CHAT` | `true` to make configured providers available to principals with `chat:live` |
| `THREADKEEP_MODEL_PROVIDER` | Keep `fixture` for offline **job** decisions while using an independently selected chat model |
| Mistral | Set `MISTRAL_API_KEY` or `MISTRAL_API` for Nano and Flash |
| Gemini | Set `GEMINI_API_KEY` for the configured Flash model |
| OpenAI-compatible | Set `THREADKEEP_OPENAI_BASE_URL`, `THREADKEEP_MODEL_NAME` and, if needed, `THREADKEEP_OPENAI_API_KEY`. The server must support Chat Completions with structured output. |

Restart the services after changing settings. Pick a model from the composer. Confirm the provider and data before sending. A model check under **Workspace** also makes a request and can incur charges. For an isolated local exercise use `./scripts/desktop` with the [example settings](../../.env.example) and leave live chat disabled.

- Enter sends the message. Shift+Enter adds a line. The attachment button inserts plain text you can inspect and edit. Files must be at most 48,000 bytes and the entire prompt must fit within 12,000 characters.
- The model receives the prompt and up to ten recent completed exchanges within a 24,000-character history budget. Changing providers can share this history with the newly selected provider. For job questions the request also includes selected job and comparison fields, approval status and receipt identifiers. Remove secrets and private data before sending.
- Answers support Markdown, tables and code. The webview suppresses remote images, raw HTML and active external links. Treat suggestions as unverified. The model has no executable tools. It cannot approve, start or cancel a job, send an inbox message or change a schedule.
- **Stop reply** marks the turn cancelled. If a provider already received the request, a charge may still apply. A late answer cannot replace the cancellation. Sending again creates a new turn.
- **Delete chat** removes the saved conversation and its turns. Stop an active turn first. Job evidence, opaque event IDs and spend records remain. Account for separate backups and provider retention when defining a deletion policy.

## Persistence and access

The [API](openapi.json) requires `jobs:read` to read conversations, `jobs:write` to change them and `chat:live` for a live model. Local development tokens are for trusted, isolated machines. In a shared deployment use verified OIDC identities. Database policies enforce the tenant boundary. The conversation repository also checks the authenticated owner. A user has at most one linked conversation for each job.

The API accepts an `Idempotency-Key` on message creation. A single PostgreSQL transaction commits the turn, thread sequence, inbox event and outbox envelope. Retrying the same request with the same key returns its original IDs. A conflicting payload or a second pending turn is rejected. The relay sends opaque IDs to the conversation's Temporal workflow. The model activity loads the authorized context from PostgreSQL and verifies the comparison artifact. The transcript stays out of Temporal history and notification payloads.

The worker uses one typed Pydantic AI call per live turn, with a 90-second timeout and a 4,096-token output request. SSE carries changes to the conversation revision. The client fetches the saved answer once the turn completes. No partial model reasoning is displayed or stored. A worker that finds an interrupted live call records the uncertain outcome instead of silently purchasing another response.

Live turns reserve $0.10 against the tenant's daily budget before inference. The reservation is an accounting estimate. The ledger records reference costs when usage is available and keeps ambiguous charges as unknown. Custom model names use the [adapter's fallback rates](../../packages/adapters/src/threadkeep_adapters/model.py). Verify actual charges with the provider.

## Reproducing the checks

The [browser suite](../../apps/desktop/tests/workbench.spec.ts) uses a [loopback test server](../../scripts/_desktop_fixture.py) with a disposable PostgreSQL database, real Temporal queues, a mock inbox and a local structured-output endpoint. The test checks consent, file input, follow-ups, cancellation, delivery recovery, access to evidence and selected accessibility criteria. It requires no paid model account. Follow the [contributor guide](../../CONTRIBUTING.md) to run it.
