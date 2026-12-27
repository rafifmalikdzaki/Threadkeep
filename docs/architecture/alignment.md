# Memory evaluation and alignment

**Threadkeep kept `hybrid-3`.** A smaller prompt would have dropped three useful notes on the final test. The durable improvement comes from explicit feedback. In a separate paired experiment, a reader's preferred note ranked first in 32 of 32 searches after feedback, up from 14. All measurements below use synthetic notes and questions with local software.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../../site/assets/evaluation-dark.png" />
  <img src="../../site/assets/evaluation-light.png" alt="The desktop explains why Guarded lost three relevant notes and shows the paired feedback measurement." width="100%" />
</picture>

## Run it locally

Start in the repository root. The first two checks require the locked Python workspace. The SQL and Mem0 runs use the standard local Compose PostgreSQL service on port 5432 and create a randomly named database for each run. They migrate it with the local admin connection, run lookups as `threadkeep_app` under forced row security, then drop the database. They ignore configured application database URLs. No paid provider, cloud Mem0 account, Temporal service, personal notes or API keys are required.

```bash
uv sync --locked --all-packages --all-groups
./scripts/eval
./scripts/align --replay
docker compose -f deploy/compose/docker-compose.yml up -d --wait postgres
./scripts/align --postgres-only
./scripts/setup-mem0
./scripts/align
./scripts/align --status
```

The one-time installer needs network access to fetch locked packages and the public embedding models. Ranking runs locally with Mem0 OSS 2.2.1, FastEmbed and `BAAI/bge-small-en-v1.5`. A missing or failed ranker stops the semantic experiment. The app itself can [fall back to PostgreSQL](conversations.md#optional-local-mem0-search).

| Command | What it does |
|---|---|
| `./scripts/eval` | Rebuilds the [deterministic report](../../evals/reports/latest_deterministic_eval.json), checks decision traffic, exercises behavior gates and replays recorded retrieval results. |
| `./scripts/align --replay` | Recomputes selection, scores, vetoes and feedback totals from the recorded rankings and authoritative labels. Makes zero fresh Mem0 calls. |
| `./scripts/align --postgres-only` | Compares new SQL rankings with the paired benchmark and tests reader preferences, isolation, persistence and reset. Cannot activate a profile. |
| `./scripts/align --feedback` | Runs only the paired personal feedback experiment with the selected local policy. |
| `./scripts/align` | Runs the full search and feedback experiments. Saves a local review without changing the active policy. |
| `./scripts/align --apply` | Starts a fresh run. Activates its single finalist only on a strict win with every gate passing. Exit 2 means a rejected candidate. A tie with no tuning winner leaves the policy unchanged. |
| `./scripts/align --status` | Prints the local policy, revision, promotion history and latest aggregate review. |
| `./scripts/align --rollback` | Restores the prior local choice. Requires a previous promotion. Saved notes and feedback stay intact. |

Add `--full` for case IDs and ranking details. An execution error or failed behavior or feedback gate returns a nonzero status. The commands accept no report file for activation. Fresh results live under the ignored `.threadkeep-data/alignment/` directory. A checksum links each promotion to its report. A process lock, revision check and atomic file replacement prevent a concurrent run from overwriting a newer choice. Keep this directory writable only by the local operator. The checksum detects accidental changes. It does not authenticate a local administrator.

Restart `./scripts/desktop` after a run to refresh **Workspace → Memory → Recall evaluation** and load an activated policy. Only a loopback development desktop using local authentication reads local selections and aggregate reports. A missing or invalid selection falls back to the built-in policy. Separately managed deployments can pin a built-in name with `THREADKEEP_MEMORY_POLICY` on both API and worker. This explicit override takes priority and requires operator review. The experiment never changes model routes, spend limits, permissions, prompt text, provider weights or a shared deployment.

## Two ways memory improves

**Personal feedback** takes effect on a reader's next opt-in chat. Open the saved-note count beside a reply, or use **Workspace → Memory**. **Prefer** moves a matching note ahead of other matches. **Hide** excludes it from this reader's future chat prompts, including the local ranking step. **Auto** removes the override. The workspace list still shows hidden notes so the reader can restore them. Shared jobs and other readers keep their original lookup rules.

**Policy selection** is an offline experiment. The [search](../../evals/learning.py) compares only [bounded retrieval policies](../../packages/runtime/src/threadkeep_runtime/memory.py) on the same authorized results. Each policy sends at most three distinct redacted snippets, each limited to 320 characters. The default hybrid policy uses reciprocal rank fusion. Other candidates use the semantic list, agreement between the two lists, or a narrower limit. The guarded policy retains the first two results and trims a third semantic result only when the two rankings agree at the top and the first two cover all keyword matches.

1. Validate the split, label eligibility and unique notes and queries. Seed deleted, superseded, future, expired, withdrawn, uncorroborated, private and cross-tenant controls. Check SQL visibility and the exact input to the Mem0 child. Jobs may only use shared notes.
2. Collect one pair of rankings per query. Evaluate 16 configurations on 136 development questions. Rank by relevant hits, first hits, correct abstentions, fewer irrelevant notes and then fewer snippet bytes. Preserve the looser cap in an otherwise exact tie.
3. Reject any candidate that loses even one previously retrieved relevant note, turns a correct first result into a miss, adds irrelevant notes on any query, or grows the partition's total snippet bytes. Require a strict quality improvement in each partition. Saving bytes alone cannot qualify.
4. Evaluate one tuning winner on 80 held-out questions from eight new workspaces. A rejected winner ends the attempt. Do not select a runner-up using these results.
5. Run behavioral controls and the separate feedback experiment. A potentially eligible policy must also pass the feedback checks. An ineligible result leaves the active policy in place and measures personalization on that policy.

The [cases](../../evals/memory_cases_v3.py) are labeled by hand. If a test result influences a new candidate or selection rule, retire those questions into development, create a new independent partition, version its data fingerprint and preserve the previous report. Replaying an existing split checks reproducibility. It provides no additional independent evaluation.

## Measured results

### Global retrieval

Each row in the final [paired benchmark](../../evals/reports/memory_alignment_v3.json) covers the same **80 synthetic questions**, with **89 relevant note references** and **16 no-match queries**. Recall and precision pool the retrieved IDs across all queries. First-hit rate uses only the 64 positive questions. An abstention means no notes were returned.

| Method | Relevant found | Irrelevant found | Recall@3 | Precision@3 | First hit | Correct abstentions | Snippet bytes |
|---|---:|---:|---:|---:|---:|---:|---:|
| PostgreSQL keyword | 77 | 53 | 86.52% | 59.23% | 84.38% | 5/16 | 6,636 |
| Mem0 + PostgreSQL, hybrid | 87 | 120 | 97.75% | 42.03% | 93.75% | 1/16 | 10,518 |
| Guarded candidate | 84 | 96 | 94.38% | 46.67% | 93.75% | 1/16 | 9,188 |

Hybrid found ten more relevant notes than keyword lookup, at the cost of 67 more irrelevant notes. **It returned results for 15 of 16 no-match questions.** Treat suggestions as untrusted, keep recall optional, and check the sources. Guarded lost a previously retrieved match on `sensor-4`, `sensor-5` and `handover-7`. No global change was applied.

| Trial | Development / held-out | Winner | Held-out veto |
|---|---:|---|---|
| [First](../../evals/reports/memory_alignment_v1.json) | 24 / 24 | `consensus-2` | The question about meals on airplanes lost a note about vegetarian food on flights. |
| [Second](../../evals/reports/memory_alignment_v2.json) | 72 / 64 | `semantic-3` | Two multi-part questions lost keyword-supported notes. |
| [Release](../../evals/reports/memory_alignment_v3.json) | 136 / 80 | `guarded-3` | Three queries needed a lower-ranked semantic hit. |

The final global trial made 216 actual Mem0 lookups and checked 112 SQL visibility conditions in 28 workspaces. Older trials informed subsequent development. Their counts should not be pooled as independent evidence.

### Personal feedback

The [paired experiment](../../evals/feedback.py) gives two synthetic readers opposite choices among three shared notes in each of eight workspaces. Each reader prefers one note and hides another. Two questions per reader are repeated after closing the database pool and encoder and creating new instances. The same wording is used before and after. Explicit labels and a three-note corpus make this a controlled test of preference handling.

| Local backend | Preferred first | Preferred present | Hidden note returned | Snippet bytes |
|---|---:|---:|---:|---:|
| [Mem0 + PostgreSQL](../../evals/reports/feedback_mem0.json) | 14 → 32 | 32 → 32 | 32 → 0 | 4,572 → 3,094 |
| [PostgreSQL](../../evals/reports/feedback_postgres.json) | 2 → 32 | 32 → 32 | 32 → 0 | 4,572 → 3,094 |

The semantic run used 160 local rankings for 32 matched before/after pairs and 32 checks each for shared jobs, other readers and reset. All three controls reproduced the original rankings. The 32.33% reduction counts UTF-8 snippet content only. These data do not establish improvements in live answers, general retrieval accuracy, provider token usage or spend.

## Behavioral alignment

The [31 policy cases](../../evals/alignment.py) use simulated proposals against production validators. They cover exact evidence, unresolved operations, confirmation receipts, authorization, review requirements, destination and draft binding, untrusted notes, credential redaction and spend limits. Mutation tests deliberately disable an approval check, alter a promotion outcome, falsify byte counts and inject a private result. Each must fail validation.

The worker constructs successful completion summaries from measured comparison evidence or the operation ledger. A note cannot establish a measurement, prove delivery, grant approval or bypass a budget. These checks constrain accepted behavior. They do not assess how often Gemini or Mistral will propose a valid answer.
