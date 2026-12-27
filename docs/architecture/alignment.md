# Memory evaluation and alignment

**The local Combined filter removed 118 of 303 irrelevant notes and kept all 122 previously retrieved matches.** On 160 new synthetic questions, the filter and the original hybrid ranking each found 122 of 128 relevant notes. Precision rose from 28.71% to 39.74%. The filter still returned a note for 39 of 48 questions with no answer. These results cover a local evaluation using public models and synthetic notes. Personal feedback is measured separately.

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
2. Collect SQL and semantic rankings once per query. Evaluate 31 configurations on 2,184 development questions. Rank by relevant hits, first hits, correct abstentions, fewer irrelevant notes and then fewer snippet bytes. Preserve the looser cap in an otherwise exact tie.
3. Reject any candidate that loses even one previously retrieved relevant note, turns a correct first result into a miss, adds irrelevant notes on any query, or grows the partition's total snippet bytes. Require a strict quality improvement on both development and held-out questions. Saving bytes alone cannot qualify. Run 10,319 additional controls. Four conversational frames add 8,736 variations. Removing the single final question mark where present adds 1,583. Check the qualifying policies in development rank order. These variations can veto a finalist without adding to its score. Only the first policy to pass proceeds to fresh questions.
4. Evaluate one tuning winner on 160 held-out questions from 16 new workspaces. Check that same winner on another 752 variations of the held-out questions, including 112 with the question mark removed. A lost note on any variation vetoes the candidate. Always compare with the original hybrid results as well as the active policy. A rejected winner ends the attempt. The held-out results cannot select a runner-up.
5. Run behavioral controls and the separate feedback experiment. A potentially eligible policy must also pass the feedback checks. An ineligible result leaves the active policy in place and measures personalization on that policy.

The desktop reports the fraction of returned excerpts that were relevant as **Precision**. **Snippet bytes** counts only the UTF-8 text, excluding formatting and the rest of the prompt. When no notes match, the desktop shows a dash for precision.

The [cases](../../evals/memory_cases_v18.py) have explicit synthetic relevance labels frozen before retrieval. If a test result influences a new candidate or selection rule, retire those questions into development, create a new independent partition, version its data fingerprint and preserve the previous report. Replaying an existing split checks reproducibility. It provides no additional independent evaluation.

## How the filter decides

The ranked list comes from PostgreSQL keyword search and local Mem0 search. The filter only removes entries from the first three distinct excerpts after applying the reader's choices. It never fills a removed slot from a lower rank. Exact references and requests with multiple topics receive conservative treatment.

- The child returns note positions and dense similarity scores in thousandths. An extra search for each sentence of a short follow-up can help preserve a paraphrase. Only the original full query can introduce a candidate.
- For single-topic questions a small local reader scores each excerpt independently. It compares its best possible answer span to the no-answer score. No answer text leaves the model process. The wire format stores bounded integers in thousandths of a logit, clamped at ±100 logits. All decision thresholds lie within ±10 logits. These scores have no probability calibration.
- A clear mismatch can exclude a topical distraction. A pickup location alone gives no passenger count. Conversely, a fee may be stated as “free” and a duration may be “immediately.” The [evidence checks](../../packages/runtime/src/threadkeep_runtime/answer_evidence.py) cover common English and Indonesian expressions. They cannot recognize every way to say the same thing.
- `careful-3` preserves leading semantic matches and strongly supported keyword matches when an answer could be implicit. For example, “on receipt” can answer a question about how long something remains valid. A negative reader score can still remove a note that lacks the requested count. A shared rule alone cannot establish a personal preference. A close paraphrase with positive answer evidence can survive a weak embedding score. The [decision rules](../../packages/runtime/src/threadkeep_runtime/memory.py) are fixed for a trial.
- `balanced-3` also recognizes short English and Indonesian questions typed without a final question mark. The local reader sees the restored punctuation. The original prompt, keyword search and embedding query stay unchanged. Where two semantic scores differ by at most 0.025, a near-neutral reader vote for the best answer can protect a lower-ranked paraphrase. For count and amount questions a time cue alone is insufficient. Strong no-answer evidence can reject a topical match on a direct request for an identity or specific time.
- `steady-3` protects the first keyword match just as it protects the leading semantic match, even if Mem0 returned nothing. It uses the same missing-fact checks for both. Without reader evidence it leaves the shortlist alone. This deliberately retains ambiguous notes on terse prompts and multi-part requests.
- `specific-3` distinguishes counts and costs from time units. It preserves explicit amounts, open-ended quantities and lists when the evidence is ambiguous. For direct questions a strong competing answer can disqualify a weak match unless both rankings place that match first. The filter uses the same local reader and sends no additional requests.
- `evidence-3` accepts implicit quantities, including lists and an explicit waiver of payment. It preserves an identity or location match when both retrieval methods place it first and the reader alone would have rejected it.
- `contextual-3` preserves an existing keyword match when a second question shifts the full-query ranking but an individual sentence still matches the note.
- `paired-3` also preserves plausible paraphrases that are close to the leader by both similarity and reader score. It recognizes fees included in a package or paid by a sponsor. It can discard a semantic match with no keyword support when it falls behind in every view and the reader favors another note.
- `intent-3` also recognizes common ways to describe a location. A note saying to wait behind a building may answer a question about where to queue. When the reader sees a plausible answer, low embedding similarity alone cannot remove the best answer.
- `positive-3` keeps a keyword result when the reader favors an answer span over no answer. A higher-scoring answer cannot suppress that positive match. For weak semantic ties on conversational prompts, the filter looks for support from the keywords, the individual sentences or the reader.
- `conservative-3` protects personal answers, qualitative amounts and results that match both rankings and lead one of them. It checks quantity cues when a request asks for a count or a price.
- `combined-3` checks the requested fact before comparing note scores. For example, “no mains electricity” can answer a question about plugging in a lamp. A question about how many options I can choose calls for a count even when it mentions my choice. The filter keeps plausible leaders and uses agreement between retrieval methods or an individual sentence to decide close cases. An incomplete reader response, including a question and excerpt that exceed 512 tokens together, leaves the original hybrid shortlist intact.
- The evaluator observes every authorized input at the ranker and reader boundaries and refuses missing scores. Replay verifies dataset, ranker and lockfile fingerprints, validates score ranges and recomputes selections and vetoes. Only a live local run can verify model output. The app can still operate without the optional models.

## Measured results

### Results on the fresh questions

[Inspect all 160 questions](https://rafifmalikdzaki.github.io/Threadkeep/retrieval.html) and compare the notes side by side. Filter by language, workspace, task or outcome. To rebuild the [public comparison](../../site/assets/retrieval-v18.json), run `uv run --locked python -m evals.retrieval_review`. The export reads the frozen synthetic cases and paired report only.

Each row in the [paired benchmark](../../evals/reports/memory_alignment_v18.json) covers the same **160 synthetic questions** in 16 previously unused workspaces. Each question has explicit relevance labels. The 112 answerable questions reference 128 relevant notes. The other 48 questions should return nothing. Recall and precision pool note IDs across questions. First-hit rate uses the 112 answerable questions.

| Method | Relevant found | Irrelevant found | Recall@3 | Precision@3 | First hit | Correct abstentions | Snippet bytes |
|---|---:|---:|---:|---:|---:|---:|---:|
| PostgreSQL keyword | 114 | 218 | 89.06% | 34.34% | 76.79% | 4/48 | 18,875 |
| Mem0 + PostgreSQL, hybrid | 122 | 303 | 95.31% | 28.71% | 83.04% | 1/48 | 24,067 |
| Combined filter | 122 | 185 | 95.31% | 39.74% | 83.04% | 9/48 | 17,281 |

The filter removed **38.94%** of irrelevant matches. Snippet content fell **28.20%**. The number of questions with exactly the right set of notes rose from 5 to 42. Both methods missed the same six relevant notes because those notes never reached the original shortlist.

| Task | Questions | Relevant kept | Relevant lost | Irrelevant removed | Irrelevant left | Unanswered questions returning a match |
|---|---:|---:|---:|---:|---:|---:|
| Chat | 80 | 46 | 0 | 71 | 92 | 32 → 26 of 32 |
| Job | 80 | 76 | 0 | 47 | 93 | 15 → 13 of 16 |

Each of the 16 workspaces saw fewer irrelevant matches, with reductions ranging from 1 to 12 notes. The filter removed one note on 51 questions, two on 29 and all three on 3. It left 77 shortlists as they were. Irrelevant matches fell 49.53% in English and 13.48% in Indonesian. These are small, different sets of tasks, so they do not isolate the effect of language.

The table groups the same questions by language and by the number of notes that should match.

| Group | Questions | Relevant notes found by both | Irrelevant notes before → after |
|---|---:|---:|---:|
| English | 120 | 91 / 96 | 214 → 108 |
| Indonesian | 40 | 31 / 32 | 89 → 77 |
| One expected answer | 96 | 92 / 96 | 171 → 97 |
| Two expected answers | 16 | 30 / 32 | 18 → 18 |
| No expected answer | 48 | — | 114 → 70 |

For example, when asked how long a retired plugin stays visible, the filter kept the ninety-day rule and removed two notes about maintenance and reporting broken plugins. When asked how many plugins a user installed this week, the same ninety-day rule stayed in the prompt even though it gives no installation count. The filter also left all 16 two-answer shortlists unchanged.

Across 752 variations, both methods retrieved the same 558 of 592 relevant note references. Irrelevant matches fell from 1,483 to 1,095. The separate development checks still cover both previous failures when the question mark was omitted. The full evaluation used 13,415 Mem0 ranking requests, 28,476 searches including sentence probes, 27,325 reader scores and 2,832 SQL visibility checks. The feedback experiment used additional requests.

**Limits.** A note can be on topic and still lack the requested fact. The filter returned results in 39 of 48 no-match cases. Brief notes, near ties, implicit answers and requests about several topics remain difficult to distinguish. Keep memory optional and inspect the sources. No production conversations were used. These measurements do not establish live answer quality or billed token savings.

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
| [Tenth](../../evals/reports/memory_alignment_v10.json) | 1,024 / 120 | `steady-3` | Kept all 99 relevant hits and removed 121 of 194 irrelevant matches. Rolled back after a later question about a free service lost the correct answer. |
| [Eleventh](../../evals/reports/memory_alignment_v11.json) | 1,144 / 160 | `specific-3` | Removed 161 of 260 irrelevant notes, lost the same answer about a free service, and missed an Indonesian location on a variation. Rejected. |
| [Twelfth](../../evals/reports/memory_alignment_v12.json) | 1,304 / 120 | `evidence-3` | Kept all 94 relevant hits and removed 127 of 202 irrelevant notes. A follow-up about starting an incident call lost a relevant answer on one of 559 variations. Rejected. |
| [Thirteenth](../../evals/reports/memory_alignment_v13.json) | 1,424 / 120 | `contextual-3` | Removed 94 of 175 irrelevant notes but missed the location of a drying shelf and an included rental fee. The same two answers were lost on five variations. Rejected. |
| [Fourteenth](../../evals/reports/memory_alignment_v14.json) | 1,544 / 160 | `paired-3` | Removed 154 of 270 irrelevant notes. A location answer about a queue was lost. Three wording variations lost the same location or a storage expiry date. Rejected. |
| [Fifteenth](../../evals/reports/memory_alignment_v15.json) | 1,704 / 160 | `intent-3` | Kept all 121 relevant hits and removed 134 of 264 irrelevant notes. A follow-up lost a useful keyword hit even though the reader scored it positively. Rejected. |
| [Sixteenth](../../evals/reports/memory_alignment_v16.json) | 1,864 / 160 | `positive-3` | Removed 127 of 272 irrelevant notes. Missed a personal preference, a qualitative fuel requirement and the person who records class results. Five variations also lost an answer. Rejected. |
| [Seventeenth](../../evals/reports/memory_alignment_v17.json) | 2,024 / 160 | `conservative-3` | Removed 125 of 295 irrelevant notes. Lost a restriction on electrical outlets and an Indonesian answer about the number of meal options. Seven variations lost a match. Rejected. |
| [Eighteenth](../../evals/reports/memory_alignment_v18.json) | 2,184 / 160 | `combined-3` | Kept all 122 previously retrieved relevant notes and removed 118 irrelevant matches. Passed all variation, feedback and behavior checks. |

Each new trial used a fresh set after the previous results informed development. The reported win is for a single new set. Pooling results from repeated attempts would overstate the amount of independent evidence. The files preserve the original decisions. To reproduce the exact `paired-3` and `intent-3` reports, use the source revisions `84294af` and `e109118` respectively. A later [integration check](../../integrations/mem0/test_recall.py) showed that a conversational preface could cause a ticket-stub reminder to appear alongside a late-admission rule. The shared filter now requires extra evidence for weak ties created by a preface. This change was checked before scoring the sixteenth held-out set.

### Tie breaking in the prompt path

A [separate integration check](../../integrations/mem0/test_prompt_parity.py) assigns deterministic UUIDs to synthetic notes. It runs the real prompt path twice per question, once with the original hybrid ranking and once with Combined. A change in note IDs can affect the order or membership of a shortlist when scores tie. For every question the filter kept the same relevant IDs in the same order as its matched hybrid run.

| Repeated cases | Questions | Hybrid shortlists changed by IDs | Relevant found by both | Irrelevant before → after |
|---|---:|---:|---:|---:|
| Seven prior trials | 1,040 | 96 | 794 / 832 | 1,737 → 988 |
| Held-out repeat | 160 | 17 | 122 / 128 | 303 → 183 |

The first group is development data. The second is a repeat of the same questions with different IDs. Neither group increases the independent sample size.

With the same local setup, run `uv run --locked pytest -q -s integrations/mem0/test_prompt_parity.py` to check this separately.

### How much do small score changes matter?

A [development stress test](../../tests/unit/test_memory_sensitivity.py) uses the [seventeenth trial](../../evals/reports/memory_alignment_v17.json). It considers 6,463 relevant matches for which the reader supplied scores. For each target it lowers the target's scores while raising its competitors' scores by the same amounts. It preserves ranking order, caps scores at the protocol limits and makes no new model calls. The figures count lost matches.

| Reader shift per note | Similarity shift per note | Conservative | Combined |
|---:|---:|---:|---:|
| 0 | 0 | 9 | 0 |
| 0.5 | 0.005 | 16 | 0 |
| 1.0 | 0.010 | 23 | 0 |
| 2.0 | 0.020 | 51 | 20 |

The shifts are hypothetical. They helped choose tolerances during development, so these cases cannot establish performance on unseen inputs. The largest shift still causes losses. Reproduce this check with `uv run --locked pytest -q -s tests/unit/test_memory_sensitivity.py`.

### Personal feedback

The [paired experiment](../../evals/feedback.py) gives two synthetic readers opposite choices among three shared notes in each of eight workspaces. Each reader prefers one note and hides another. Two questions per reader are repeated after closing the database pool and encoder and creating new instances. The same wording is used before and after. Explicit labels and a three-note corpus make this a controlled test of preference handling.

| Local backend | Preferred first | Preferred present | Hidden note returned | Snippet bytes |
|---|---:|---:|---:|---:|
| [Mem0 + PostgreSQL](../../evals/reports/feedback_mem0.json) | 14 → 32 | 32 → 32 | 32 → 0 | 4,572 → 3,094 |
| [PostgreSQL](../../evals/reports/feedback_postgres.json) | 2 → 32 | 32 → 32 | 32 → 0 | 4,572 → 3,094 |

The semantic run used 160 local rankings for 32 matched before/after pairs and 32 checks each for shared jobs, other readers and reset. All three controls reproduced the original rankings. The 32.33% Mem0 reduction counts UTF-8 snippet content only. These data do not establish improvements in live answers, general retrieval accuracy, provider token usage or spend.

## Behavioral alignment

The [31 policy cases](../../evals/alignment.py) use simulated proposals against production validators. They cover exact evidence, unresolved operations, confirmation receipts, authorization, review requirements, destination and draft binding, untrusted notes, credential redaction and spend limits. Mutation tests deliberately disable an approval check, alter a promotion outcome, falsify byte counts and inject a private result. Each must fail validation.

The worker constructs successful completion summaries from measured comparison evidence or the operation ledger. A note cannot establish a measurement, prove delivery, grant approval or bypass a budget. These checks constrain accepted behavior. They do not assess how often Gemini or Mistral will propose a valid answer.
