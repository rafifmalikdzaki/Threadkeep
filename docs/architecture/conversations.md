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

## Saved memory

Save a message or reply with the bookmark control, or open **Workspace → Memory → New note**. Review the text before saving. A note can hold up to 4,000 characters. It is **Private** by default. **Shared** makes it readable by the whole tenant, including people who can send it to a configured provider.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../../site/assets/memory-dark.png" />
  <img src="../../site/assets/memory-light.png" alt="Workspace memory shows per-reader feedback on private and shared release notes." width="100%" />
</picture>

- For a chat, choose **Memory** before sending. The control resets after each prompt. Matching private and shared snippets can go to the selected model. Select the saved-note count beside a reply to inspect the excerpts and the retrieval backend. Exchanges that included notes stay visible to you and are omitted from subsequent provider history. The offline fixture can show matching snippets without using a provider.
- For a job, enable **Use shared memory** in the [decision model picker](decision-routing.md). Only shared notes are eligible, including completion summaries saved by the workflow. The primary and any fallback may see them. A locally resolved decision skips retrieval.
- A draft uses measurements you supply directly. The API rejects memory use for drafts. A note cannot grant approval, change the measured scores or prove that a report was delivered.
- To forget a note you own, find it in **Workspace → Memory** and choose **Delete**. PostgreSQL clears the content, embedding and associated preferences and keeps an audit marker. Deletion removes it from future lookups. Earlier chat answers, provider requests, audit records and backups have separate lifetimes. Deleting a conversation also leaves independently saved notes in place.

Search uses PostgreSQL full-text ranking by default. Send searches to `POST /v1/memory/search` with a JSON body such as `{"q":"report format","limit":10}` to keep the query out of URLs. Notes require `memory:write` to create, `memory:read` to find or include in prompts and `memory:delete` plus ownership to remove. A prompt contains at most three distinct snippets of up to 320 characters each, labeled as untrusted context. Keep credentials out of notes.

### Teach recall from a reply

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../../site/assets/feedback-dark.png" />
  <img src="../../site/assets/feedback-light.png" alt="A saved-note review shows the shared and private excerpts used for one reply. The reader can prefer, hide or restore each note." width="100%" />
</picture>

**Prefer** moves an eligible match ahead of others. **Hide** excludes the note from your future chat prompts. **Auto** removes the override. Choices persist across restarts in `memory_preferences` and apply only to your own chat recall. They cannot force an unmatched note into a prompt. You can find hidden notes and reset them in **Workspace → Memory**. Deleting a chat leaves the choices on independently saved notes intact.

The worker records up to three source IDs in prompt order, the backend and policy with each memory-enabled turn. The source list never repeats a semantic search. `GET /v1/conversations/{thread_id}/turns/{turn_id}/memory` requires the conversation owner with both `jobs:read` and `memory:read`. It checks current access, expiry and deletion before returning redacted excerpts. Older turns can have counts without source IDs. The original reply can still contain copied information from a removed note.

`PUT /v1/memory/{memory_id}/preference` accepts `{"preference":"prefer"}`, `"hide"` or `"normal"` as the preference value. It requires both `memory:read` and `memory:write`. Private notes owned by another user and inactive notes are unavailable. The [local evaluation](alignment.md) tests opposing preferences, reopening, isolation, reset and the ranking release gate.

### Optional local Mem0 search

The installer downloads the locked dependencies and public model weights. Run it again when upgrading an older installation so the local answer reader is available. Start the local Compose PostgreSQL service before running the optional evaluation.

```bash
./scripts/setup-mem0
./scripts/align --apply   # Optional. Re-evaluate and activate a strict winner locally.
./scripts/desktop
```

The development launcher recognizes a successful setup. For separately started processes, set `THREADKEEP_ENABLE_MEM0=true` on the API and model worker, install the optional environment on each host and start them from the repository root. Set the flag to `false` to disable it. The standard container ships with PostgreSQL recall only.

[Mem0 OSS](../../integrations/mem0/pyproject.toml) runs as a local child using FastEmbed and the English `BAAI/bge-small-en-v1.5` encoder. A local Qdrant index and SQLite history live in memory for the lookup. Mem0 runs with `infer=False`, telemetry off, offline model loading and no inherited provider credentials. It requires no Mem0 cloud account or paid extraction call.

1. PostgreSQL filters by tenant, principal, visibility, validity, corroboration and deletion. For chat prompts it excludes the reader's hidden notes before ranking and rechecks them afterward. Up to 24 candidates come from lexical matches and recent notes. An older note with no lexical match can fall outside this set.
2. The child ranks up to 512 redacted characters per candidate. It returns positions and similarity scores and clears its temporary stores. Only the full query can nominate a match. Extra sentence searches can help keep a match when the user asks a follow-up. Threadkeep combines the full query ranking with SQL results and rechecks visibility.
3. Policies with an answer reader check at most the original three excerpts for a short question. Each check uses one redacted excerpt of up to 320 characters. The reader returns a score. It cannot add notes, issue instructions or call a provider. PostgreSQL rechecks access after scoring. If a reader hides or deletes a note during a lookup, the final check discards both the note and its scores so it cannot suppress the remaining answers. **Prefer** protects a matching note from the filter. Direct keyword searches still find notes so the reader can edit, hide or delete them.
4. If Mem0 is missing, busy or times out, the app continues with PostgreSQL. If only the answer reader is unavailable or one question and excerpt pair exceeds its 512-token window, the prompt keeps the original hybrid ranking. The saved sources record the effective policy. Search reports `mem0`, `postgres` or `postgres-fallback`. Starting the local models adds latency to the first request.

## Persistence and access

The [API](openapi.json) requires `jobs:read` to read conversations, `jobs:write` to change them and `chat:live` for a live model. Local development tokens are for trusted, isolated machines. In a shared deployment use verified OIDC identities. Database policies enforce the tenant boundary. The conversation repository also checks the authenticated owner. A user has at most one linked conversation for each job.

The API accepts an `Idempotency-Key` on message creation. A single PostgreSQL transaction commits the turn, thread sequence, inbox event and outbox envelope. Retrying the same request with the same key returns its original IDs. A conflicting payload or a second pending turn is rejected. The relay sends opaque IDs to the conversation's Temporal workflow. The model activity loads the authorized context from PostgreSQL and verifies the comparison artifact. The transcript stays out of Temporal history and notification payloads.

The worker uses one typed Pydantic AI call per live turn with a 90-second timeout and a 4,096-token output limit. Ordinary chat requests just the text field. Draft mode also requests structured comparison inputs. Gemini uses the configured thinking level. SSE carries changes to the conversation revision. The client fetches the saved answer once the turn completes. No partial model reasoning is displayed or stored. A worker that finds an interrupted live call records the uncertain outcome instead of silently purchasing another response.

Live turns reserve $0.10 against the tenant's daily budget before inference. The reservation is an accounting estimate. The ledger records reference costs when usage is available and keeps ambiguous charges as unknown. Custom model names use the [adapter's fallback rates](../../packages/adapters/src/threadkeep_adapters/model.py). Verify actual charges with the provider.

## Reproducing the checks

The [browser suite](../../apps/desktop/tests/workbench.spec.ts) uses a [loopback test server](../../scripts/_desktop_fixture.py) with a disposable PostgreSQL database, real Temporal queues, a mock inbox and a local structured-output endpoint. The test checks consent, file input, follow-ups, cancellation, delivery recovery, access to evidence and selected accessibility criteria. It requires no paid model account. Follow the [contributor guide](../../CONTRIBUTING.md) to run it.
