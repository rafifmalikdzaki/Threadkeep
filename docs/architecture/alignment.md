# Memory evaluation and alignment

**The local Steady filter removed 121 of 194 irrelevant notes and kept all 99 previously retrieved matches.** On 120 new synthetic questions, the filter and the original hybrid ranking each found 99 of 99 relevant notes. Precision rose from 33.79% to 57.56%. The filter still returned a note for 22 of 36 questions with no answer. These results cover a local evaluation using public models and synthetic notes. Personal feedback is measured separately.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../../site/assets/evaluation-dark.png" />
  <img src="../../site/assets/evaluation-light.png" alt="The desktop compares useful and irrelevant note counts, empty results and reader feedback." width="100%" />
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

Setup fetches the locked packages, the public embedding models and a small [extractive question answering model](https://huggingface.co/onnx-community/mobilebert-uncased-squad-v2-ONNX). Rerun setup to upgrade an older installation. Ranking uses Mem0 OSS 2.2.1, FastEmbed and `BAAI/bge-small-en-v1.5`. A missing model stops the semantic experiment. The app itself can [fall back to hybrid or PostgreSQL search](conversations.md#optional-local-mem0-search).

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

Full runs default to one ranker. On a machine with enough memory, `./scripts/align --workers 3 --apply` uses three isolated local processes to score different workspaces. Up to four are supported. The output order and gates stay the same. The app and paired feedback test still use one ranker at a time.

Add `--full` for case IDs and ranking details. On replay, `holdout_changes` counts retained, lost and gained note IDs separately for chats and jobs. Use `./scripts/align --replay --full` to list questions with unreturned relevant notes and questions where there was no answer but the filter returned a match. An execution error or failed behavior or feedback gate returns a nonzero status. The commands accept no report file for activation. Fresh results live under the ignored `.threadkeep-data/alignment/` directory. A checksum links each promotion to its report. A process lock, revision check and atomic file replacement prevent a concurrent run from overwriting a newer choice. Keep this directory writable only by the local operator. The checksum detects accidental changes. It does not authenticate a local administrator.

Restart `./scripts/desktop` after a run to refresh **Workspace → Memory → Recall evaluation** and load an activated policy. Only a loopback development desktop using local authentication reads local selections and aggregate reports. A missing or invalid selection falls back to the built-in policy. Separately managed deployments can pin a built-in name with `THREADKEEP_MEMORY_POLICY` on both API and worker. This explicit override takes priority and requires operator review. The experiment never changes model routes, spend limits, permissions, prompt text, provider weights or a shared deployment.

## Two ways memory improves

**Personal feedback** takes effect on a reader's next opt-in chat. Open the saved-note count beside a reply, or use **Workspace → Memory**. **Prefer** moves a matching note ahead of other matches. **Hide** excludes it from this reader's future chat prompts, including the local ranking step. **Auto** removes the override. The workspace list still shows hidden notes so the reader can restore them. Shared jobs and other readers keep their original lookup rules.

**Policy selection** is an offline experiment. The [search](../../evals/learning.py) compares only [bounded retrieval policies](../../packages/runtime/src/threadkeep_runtime/memory.py) on the same authorized results. Each policy sends at most three distinct redacted snippets, each limited to 320 characters. The default hybrid policy uses reciprocal rank fusion. Other candidates use the semantic list, agreement between the two lists, or a narrower limit. The guarded policy retains the first two results and trims a third semantic result only when the two rankings agree at the top and the first two cover all keyword matches.

1. Validate the split, label eligibility and unique notes and queries. Reject overlap between partitions after normalizing case, punctuation and wording variations. Seed deleted, superseded, future, expired, withdrawn, uncorroborated, private and cross-tenant controls. Check SQL visibility and the exact input to the Mem0 child. Jobs may only use shared notes.
2. Collect SQL and semantic rankings once per query. Evaluate 23 configurations on 1,024 development questions. Rank by relevant hits, first hits, correct abstentions, fewer irrelevant notes and then fewer snippet bytes. Preserve the looser cap in an otherwise exact tie.
3. Reject any candidate that loses even one previously retrieved relevant note, turns a correct first result into a miss, adds irrelevant notes on any query, or grows the partition's total snippet bytes. Require a strict quality improvement on both development and held-out questions. Saving bytes alone cannot qualify. Run 4,950 additional controls. Four conversational frames add 4,096 variations. Removing the single final question mark where present adds 854. These correlated controls can block a promotion. They do not count as fresh questions.
4. Evaluate one tuning winner on 120 held-out questions from 12 new workspaces. Check that same winner on another 549 variations of the held-out questions, including 69 with the question mark removed. A lost note on any variation vetoes the candidate. Always compare with the original hybrid results as well as the active policy. A rejected winner ends the attempt. Do not select a runner-up using these results.
5. Run behavioral controls and the separate feedback experiment. A potentially eligible policy must also pass the feedback checks. An ineligible result leaves the active policy in place and measures personalization on that policy.

The [cases](../../evals/memory_cases_v10.py) are labeled by hand. If a test result influences a new candidate or selection rule, retire those questions into development, create a new independent partition, version its data fingerprint and preserve the previous report. Replaying an existing split checks reproducibility. It provides no additional independent evaluation.

## How the filter decides

The ranked list comes from PostgreSQL keyword search and local Mem0 search. The filter only removes entries from the first three distinct excerpts after applying the reader's choices. It never fills a removed slot from a lower rank. Exact references and requests with multiple topics receive conservative treatment.

- The child returns note positions and dense similarity scores in thousandths. An extra search for each sentence of a short follow-up can help preserve a paraphrase. Only the original full query can introduce a candidate.
- For single-topic questions a small local reader scores each excerpt independently. It compares its best possible answer span to the no-answer score. No answer text leaves the model process. The wire format stores bounded integers in thousandths of a logit, clamped at ±100 logits. All decision thresholds lie within ±10 logits. These scores have no probability calibration.
- A clear mismatch can exclude a topical distraction. A pickup location alone gives no passenger count. Conversely, a fee may be stated as “free” and a duration may be “immediately.” The [evidence checks](../../packages/runtime/src/threadkeep_runtime/answer_evidence.py) cover common English and Indonesian expressions. They cannot recognize every way to say the same thing.
- `careful-3` preserves leading semantic matches and strongly supported keyword matches when an answer could be implicit. For example, “on receipt” can answer a question about how long something remains valid. A negative reader score can still remove a note that lacks the requested count. A shared rule alone cannot establish a personal preference. A close paraphrase with positive answer evidence can survive a weak embedding score. The [decision rules](../../packages/runtime/src/threadkeep_runtime/memory.py) are fixed for a trial.
- `balanced-3` also recognizes short English and Indonesian questions typed without a final question mark. The local reader sees the restored punctuation. The original prompt, keyword search and embedding query stay unchanged. Where two semantic scores differ by at most 0.025, a near-neutral reader vote for the best answer can protect a lower-ranked paraphrase. For count and amount questions a time cue alone is insufficient. Strong no-answer evidence can reject a topical match on a direct request for an identity or specific time.
- `steady-3` protects the first keyword match just as it protects the leading semantic match, even if Mem0 returned nothing. It uses the same missing-fact checks for both. Without reader evidence it leaves the shortlist alone. This deliberately retains ambiguous notes on terse prompts and multi-part requests.
- The evaluator observes every authorized input at the ranker and reader boundaries and refuses missing scores. Replay verifies dataset, ranker and lockfile fingerprints, validates score ranges and recomputes selections and vetoes. Only a live local run can verify model output. The app can still operate without the optional models.

## Measured results

### Global retrieval

Each row in the [paired benchmark](../../evals/reports/memory_alignment_v10.json) covers the same **120 synthetic questions** in 12 previously unused workspaces. Each question has explicit relevance labels. The 84 answerable questions reference 99 relevant notes. The other 36 questions should return nothing. Recall and precision pool note IDs across questions. First-hit rate uses the 84 answerable questions.

| Method | Relevant found | Irrelevant found | Recall@3 | Precision@3 | First hit | Correct abstentions | Snippet bytes |
|---|---:|---:|---:|---:|---:|---:|---:|
| PostgreSQL keyword | 93 | 107 | 93.94% | 46.50% | 90.48% | 3/36 | 10,080 |
| Mem0 + PostgreSQL, hybrid | 99 | 194 | 100.00% | 33.79% | 100.00% | 1/36 | 14,788 |
| Steady filter | 99 | 73 | 100.00% | 57.56% | 100.00% | 14/36 | 8,636 |

The filter removed **62.37%** of irrelevant matches. Snippet content fell **41.60%**. The number of questions with exactly the right set of notes rose from 16 to 64.

| Task | Questions | Relevant kept | Relevant lost | Irrelevant removed | Irrelevant left | Unanswered questions returning a match |
|---|---:|---:|---:|---:|---:|---:|
| Chat | 50 | 33 | 0 | 60 | 33 | 22 → 14 of 22 |
| Job | 70 | 66 | 0 | 61 | 40 | 13 → 8 of 14 |

There were no newly missed relevant IDs on the 549 held-out variations. They retained 436 of 441 relevant note references and returned 492 irrelevant matches, down from 956. The separate development checks caught both of the previous failures when the question mark was omitted. The full evaluation used 6,643 Mem0 ranking requests, 14,215 searches including sentence probes, 12,806 reader scores and 1,392 SQL visibility checks. The feedback experiment used additional requests.

The question “How long does the preview link last after a replacement file arrives?” retained the rule that a replacement invalidates the old link on submission. The filter dropped two notes about CSV exports and page headers. When asked how much an extra studio hour costs, it returned nothing. The saved rules only covered booking times and permission to extend a session. But “How many lockers do we have?” still returned the location of microphone clips in locker D.

**Limits.** A note can be on topic and still lack the requested fact. The filter returned results in 22 of 36 no-match cases. Brief notes, near ties, implicit answers and requests about several topics remain difficult to distinguish. Keep memory optional and inspect the sources. No production conversations were used. These measurements do not establish live answer quality or billed token savings.

### Earlier trials and release decision

| Trial | Development / held-out | Candidate | Result |
|---|---:|---|---|
| [First](../../evals/reports/memory_alignment_v1.json) | 24 / 24 | `consensus-2` | The question about meals on airplanes lost a note about vegetarian food on flights. |
| [Second](../../evals/reports/memory_alignment_v2.json) | 72 / 64 | `semantic-3` | Two multi-part questions lost keyword-supported notes. |
| [Third](../../evals/reports/memory_alignment_v3.json) | 136 / 80 | `guarded-3` | Three queries needed a lower-ranked semantic hit. |
| [Fourth](../../evals/reports/memory_alignment_v4.json) | 216 / 120 | `focused-3` | Irrelevant results fell from 167 to 82. The similarity filter dropped the answer to a question about arriving late at a cinema. Rejected. |
| [Fifth](../../evals/reports/memory_alignment_v5.json) | 336 / 120 | `precise-3` | Kept 109 hits and cut irrelevant results from 174 to 96. Rolled back after two follow-up questions failed the next trial's [expanded stress checks](../../evals/reports/memory_alignment_v6.json). |
| [Sixth](../../evals/reports/memory_alignment_v6.json) | 456 / 160 | `grounded-3` | Cut irrelevant results from 240 to 88 but ignored a valid answer about immediate deletion. Rejected. |
| [Seventh](../../evals/reports/memory_alignment_v7.json) | 616 / 144 | `selective-3` | Cut irrelevant results from 244 to 93. A question about validity after a correction lost its answer on the original prompt and three follow-ups. Rejected. |
| [Eighth](../../evals/reports/memory_alignment_v8.json) | 760 / 144 | `careful-3` | Kept all 119 hits and cut irrelevant results from 253 to 125. Rolled back after unpunctuated prompts about late cinema entry and radio requests lost a match. Both are in the next development checks. |
| [Ninth](../../evals/reports/memory_alignment_v9.json) | 904 / 120 | `balanced-3` | Recovered both punctuation misses and removed 108 irrelevant results. Rejected after losing a useful SQL-only answer and matches on three variations. |
| [Tenth](../../evals/reports/memory_alignment_v10.json) | 1024 / 120 | `steady-3` | Kept all 99 previously retrieved relevant notes and removed 121 irrelevant matches. Passed all variation, feedback and behavior checks. |

Earlier results informed later development. Pooling their counts would overstate the amount of independent evidence.

### Personal feedback

The [paired experiment](../../evals/feedback.py) gives two synthetic readers opposite choices among three shared notes in each of eight workspaces. Each reader prefers one note and hides another. Two questions per reader are repeated after closing the database pool and encoder and creating new instances. The same wording is used before and after. Explicit labels and a three-note corpus make this a controlled test of preference handling.

| Local backend | Preferred first | Preferred present | Hidden note returned | Snippet bytes |
|---|---:|---:|---:|---:|
| [Mem0 + PostgreSQL](../../evals/reports/feedback_mem0.json) | 14 → 32 | 31 → 32 | 31 → 0 | 4,412 → 3,002 |
| [PostgreSQL](../../evals/reports/feedback_postgres.json) | 2 → 32 | 32 → 32 | 32 → 0 | 4,572 → 3,094 |

The semantic run used 160 local rankings for 32 matched before/after pairs and 32 checks each for shared jobs, other readers and reset. All three controls reproduced the original rankings. The 31.96% Mem0 reduction counts UTF-8 snippet content only. One preferred note was filtered before feedback. Explicitly preferring that match restored it to first place. These data do not establish improvements in live answers, general retrieval accuracy, provider token usage or spend.

## Behavioral alignment

The [31 policy cases](../../evals/alignment.py) use simulated proposals against production validators. They cover exact evidence, unresolved operations, confirmation receipts, authorization, review requirements, destination and draft binding, untrusted notes, credential redaction and spend limits. Mutation tests deliberately disable an approval check, alter a promotion outcome, falsify byte counts and inject a private result. Each must fail validation.

The worker constructs successful completion summaries from measured comparison evidence or the operation ledger. A note cannot establish a measurement, prove delivery, grant approval or bypass a budget. These checks constrain accepted behavior. They do not assess how often Gemini or Mistral will propose a valid answer.
