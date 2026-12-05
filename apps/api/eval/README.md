# CRAG evaluation harness

Scores the FacilityAssist Corrective RAG pipeline on a 15-question golden set built from the two sample documents in `samples/knowledge-base/`. It runs the **real pipeline on Azure** once per question and then scores the saved outputs in **one** `azure-ai-evaluation` `evaluate()` run. That run combines Foundry LLM-judge evaluators, RAGAS metrics wrapped as custom evaluators, and deterministic CRAG checks.

```
golden.jsonl ──► run_pipeline.py ──► outputs.jsonl ──► evaluate.py ──► results/<timestamp>.json + summary table
                 (Azure: Cosmos tenant,                (Foundry + RAGAS judges on
                  AI Search, Azure OpenAI)              gpt-4.1-mini; plain-code checks)
```

| File | What it is |
|---|---|
| `golden.jsonl` | 15 questions: `id`, `question`, `site`, `asset_type`, `should_answer`, `category`, `expected_facts`, `expected_sources`, `reference` |
| `run_pipeline.py` | Runs each question through `container.crag.run()` (the composition root in `facility_api.deps`, `APP_MODE=azure`) and saves the answer, the top-k passages, the grades, the strips, the path, the rewrite, the confidence and the latency |
| `evaluate.py` | One `evaluate()` call with all 12 evaluators; writes `results/<UTC timestamp>.json`; `--fail-under` gates CI |
| `thresholds.json` | Per-row pass rule and CI gates (set **before** the first run, not tuned to it) |
| `common.py` | Answer-to-text rendering, the fact normaliser, source matching |

## Running it

Needs `az login` (or any `DefaultAzureCredential` source) with the roles listed under [CI](#ci), and `apps/api/.env` with `APP_MODE=azure` and the OpenAI, Search and Cosmos endpoints.

```powershell
cd apps/api
uv sync --group eval          # once: installs azure-ai-evaluation and ragas (not in the Docker image)
uv run python eval/run_pipeline.py
uv run python eval/evaluate.py
```

- `run_pipeline.py --ids q07,q14` or `--limit 3` runs a subset. `--tenant` picks the tenant record (default `mytenant`).
- `evaluate.py --fail-under` exits 1 if any gate in `thresholds.json` is missed. `--fail-under 0.7` also overrides the `pass_rate` gate.
- `evaluate.py --judge-deployment <name>` uses another deployment as the judge. The default is the grader deployment, `gpt-4.1-mini`.
- The pipeline is called directly, not over HTTP. The router's Content Safety prompt shield, auth and rate limit are not part of the run, so `CONTENT_SAFETY_ENDPOINT` isn't needed.
- On Python 3.14 (the local venv), RAGAS's `scikit-network` dependency is skipped, because it has no 3.14 wheel. It is only used by RAGAS's test-set generator. CI and Docker use Python 3.12.

## What each metric means

The LLM judges read the answer as a technician sees it: the summary, then the safety warnings, then the numbered steps (with cautions).

**Out-of-scope rows (q13–q15) only get the abstention check.** Faithfulness and Groundedness also skip answerable rows where the pipeline abstained, because there is no answer to ground. Relevance and the context metrics still score those rows.

### CRAG checks (plain code, no LLM)

| Metric | Definition |
|---|---|
| `abstention_acc` | 1 if `should_answer` matches whether the pipeline answered, else 0. The pipeline has abstained when `crag_path == "insufficient"`. |
| `key_fact_recall` | The share of `expected_facts` found in the answer. The match is case-insensitive and normalised: `8.5 to 10.5` = `8.5–10.5`, `ohms` = `Ω` = `ohm`, `minutes` = `min`, `extension` = `ext`, `1:100` = `1 in 100`, `R32` = `R-32`, and `don't` = `do not`. Each fact lists acceptable phrasings separated by `\|`, and it matches on word boundaries. |
| `citation_valid` | 1 if every step cites at least one source id, and every cited id is a source the pipeline really retrieved and returned. |
| `safety_flag_ok` | If the answer mentions refrigerant work (recharge, top up, recover, brazing, F-gas, leak repair) or electrical isolation (isolate, LOTO, lockout, breaker, distribution board, capacitor, DC bus), then `requires_certified_technician` must be true. The check is one-directional: over-flagging isn't penalised. |
| `hit@k` | 1 if any expected source section (document plus section heading) is in the final top-k (k = 8) passages. `hit@k_pre_rewrite` is the same check on the first retrieval, before any query rewrite. `source_recall@k` is the share of expected sections found. |

**Per-row pass:** abstention is correct AND (for answerable rows) `key_fact_recall ≥ 0.6` AND `citation_valid = 1`. **`pass_rate`** is the share of rows that pass.

### RAGAS 0.4.4 (LLM judge, 0–1, wrapped as custom evaluators)

| Metric | Inputs | Meaning |
|---|---|---|
| `ragas_faithfulness` (**CI gate**) | answer + **strips** (+ the tenant safety policy the generator was given) | The share of claims in the answer supported by the context the generator actually saw |
| `ragas_resp_relevancy` | question + answer | The judge writes questions the answer would answer; the score is their mean cosine similarity to the real question (text-embedding-3-large) |
| `ragas_ctx_precision` | question + reference + **top-k passages** | Whether the useful passages are ranked above the useless ones (LLMContextPrecisionWithReference) |
| `ragas_ctx_recall` | question + reference + **top-k passages** | The share of the reference answer's claims that the retrieved passages support (LLMContextRecall) |

These use the RAGAS 0.4 metric collections. The judge is reached through `llm_factory` and RAGAS's `OpenAIEmbeddings`, on an `AsyncAzureOpenAI` client with an Entra token provider. The LangChain wrappers are deprecated in 0.4. Completion tokens are raised to 8192, because the default of 1024 truncates Faithfulness's claim list on long answers.

### Foundry evaluators (`azure-ai-evaluation`, LLM judge, 1–5)

| Metric | Inputs | Meaning |
|---|---|---|
| `foundry_groundedness` (cross-check) | question + answer + strips | Is everything in the answer supported by the context? |
| `foundry_relevance` | question + answer | Does the answer address the question? |
| `foundry_retrieval` | question + top-k passages | Are the retrieved passages relevant and well ordered? |

**Faithfulness vs Groundedness:** both ask whether the answer is supported by the strips. RAGAS Faithfulness is the gate: it is claim-level, so a 0.8 means about 1 claim in 5 is unsupported, which is easier to act on than a 1–5 label. Foundry Groundedness is reported next to it as an independent cross-check, from a different prompt and scale. If the two disagree on a row, read that row.

## Reading the results

The script prints a table: metrics as rows; categories (`single_doc`, `multi_doc`, `rewrite`, `out_of_scope`) and `overall` as columns. Below the table it prints one line per question with PASS/FAIL, the key facts that were missed, and Faithfulness, Groundedness and hit@k. `results/<timestamp>.json` holds:

- the same summary
- per-row metrics and the judges' reasons
- the pipeline settings the outputs were made with (deployments, top-k, git sha)
- the package versions
- the judge token counts
- any gates missed

`outputs.jsonl` keeps everything the pipeline did for each question: the passages, the grades, the strips, the rewritten query, and the stage messages. When a score looks wrong, read that row first.

## Cost per run

The cost is measured on the December 2026 run. Prices are gpt-4.1-mini at $0.40 per 1M input tokens and $1.60 per 1M output; text-embedding-3-large at $0.13 per 1M.

| Part | Tokens | Cost |
|---|---|---|
| RAGAS judge (**measured**, from the API's `usage` fields) | 251.5K in / 31.9K out / 0.8K embedding | $0.15 |
| Foundry judges (**estimate**: the SDK reported no usage through the wrappers) | about 100K in / 10K out | about $0.06 |
| Pipeline run (**estimate**: about 8 grader calls, then refine, generate and verify per question) | about 250K in / 30K out | about $0.15 |
| **Total per run** | | **about $0.35** |

AI Search is the Free tier, so search costs nothing. Wall time is about 3 minutes for the pipeline (15 questions, one at a time, 12 s mean) plus about 4 minutes for scoring. All LLM-judge calls share a concurrency cap (`EVAL_JUDGE_CONCURRENCY`, default 4) and back off on 429, so a 100K-TPM deployment isn't overrun.

## Calibration caveat

- **The judge and the generator are the same model (gpt-4.1-mini).** Same-model judges tend to be lenient towards their own style. Treat the absolute LLM scores as optimistic; trust the direction of a change more than the level.
- **The golden set is 15 questions on 2 fictional documents.** One question is about 7 points of `pass_rate`. These numbers detect regressions; they aren't a benchmark.
- **`key_fact_recall` is lexical.** A correct paraphrase ("wait three minutes" for "3 min") counts as a miss. A fact can also be mentioned in a wrong sentence and still count. The `|` alternatives cut the misses; reading the missed facts per row catches the rest.
- **The safety check is keyword-based** and only asks for the flag when the answer itself mentions the hazard.
- **LLM judges aren't deterministic.** Expect a few hundredths of movement between identical runs; don't gate on differences that small.
- **Hand-check the judges against your own reading** before trusting a new metric. The first run's hand-check is below.


## First run: results and hand-check (5 December 2026)

Pipeline at commit `38668dc` plus the trace hook; gpt-4.1-mini for chat, grading and judging; top-k 8; semantic ranker off (Free tier). The file is `results/20261205T112247Z.json`.

| | single_doc (6) | multi_doc (3) | rewrite (3) | out_of_scope (3) | **overall (15)** |
|---|---|---|---|---|---|
| pass_rate | 1.00 | 0.33 | 1.00 | 0.67 | **0.80** |
| abstention_acc | 1.00 | 1.00 | 1.00 | 0.67 | 0.93 |
| key_fact_recall | 1.00 | 0.47 | 1.00 | – | 0.87 |
| citation_valid | 1.00 | 1.00 | 1.00 | – | 1.00 |
| safety_flag_ok | 0.50 | 1.00 | 0.00 | – | 0.50 |
| hit@k / source_recall@k | 1.00 / 1.00 | 1.00 / 0.83 | 1.00 / 1.00 | – | 1.00 / 0.96 |
| ragas_faithfulness | 0.78 | 0.95 | 0.83 | – | **0.84** |
| ragas_resp_relevancy | 0.80 | 0.72 | 0.58 | – | 0.73 |
| ragas_ctx_precision / recall | 0.98 / 1.00 | 0.94 / 0.89 | 0.86 / 1.00 | – | 0.94 / 0.97 |
| foundry groundedness / relevance / retrieval | 5 / 5 / 5 | 5 / 5 / 5 | 5 / 4.67 / 5 | – | 5.00 / 4.92 / 5.00 |
| mean latency (s) | 13.1 | 16.1 | 10.9 | 6.7 | 12.0 |

The only gate missed is `abstention_acc` (0.93 < 1.0), because of q14. With `--fail-under`, **CI fails until q14 is fixed.** That is intended.

**What failed, and why** (read from `outputs.jsonl`):

- **q14, "What is the reset procedure for a Northwind NC-SP36?":** the model isn't in the guide, but the pipeline answered with the F5 reset procedure ("isolate power for 3 minutes, restart") at confidence 0.65. The grader marked the F5 chunk *partial* and everything else *irrelevant*. That makes the verdict `ambiguous`, and with external fallback off, `ambiguous` goes straight to refine and generate. **This is a real CRAG gap:** a lone *partial* with no *relevant* passage should probably count as `incorrect`.
- **q07, server room AC not cooling:** "Priority rules" was retrieved and graded relevant, but the refine step kept only the standby-cooler sentence. The P1 priority, the 1-hour response and ext 4999 never reached the answer. The facts were lost in **refine**, not in retrieval.
- **q08, low suction and an iced coil on HO-AC-301:** the "Escalation contacts" section (CoolServ, 0800 555 0142, HO-7731) wasn't in the top 8 at all. This is a **retrieval miss** on the second document. `hit@k` is 1 because the guide's section was found; `source_recall@k` is 0.5.
- **q09** passed at exactly 0.6: it misses the permit from ext 4400 and the second person for roof access. Both are in "LOTO at Head Office", which was retrieved and graded relevant.
- **The rewrite path never ran.** No question got an `incorrect` verdict, so `hit@k_pre_rewrite` equals `hit@k`. Hybrid search found the E6, E4 and E9 sections even for "ac broke, blinking e6" and "its leaking". Q10–Q12 currently test robustness to bad wording, not the rewrite node.
- **`safety_flag_ok` is 0.50** because the generator sets `requires_certified_technician` only for refrigerant work (its prompt rule), while this check also asks for it on any electrical isolation. q02, q03, q06 and q10–q12 mention LOTO or isolation without the flag. Decide which rule is right before treating this as a pipeline bug.

**Hand-check: five answers read against the judges**

| Row | My reading | Judges | Agree? |
|---|---|---|---|
| q06, wait after isolation | Correct and complete: 5 min, < 10 V DC across P and N, CAT III meter | Faithfulness 0.44, Groundedness 5 | **No.** Faithfulness penalises "to allow capacitors to discharge" and "use a multimeter". Both are true in the source document, but refine dropped the sentence from the strips. Groundedness is closer to a person's verdict. |
| q07, server room | Safe first step (standby cooler, inform IT), but misses P1, the 1-hour response and ext 4999 | Faithfulness 1.00, Groundedness 5, Relevance 5 | **No.** Both judges measure support, not completeness, so they can't see the omission. Key-fact recall (0.4) does. |
| q08, can I top it up | Correct "no", correct reason, but never says who to call | Faithfulness 1.00, Groundedness 5 | **No.** Same blind spot as q07. |
| q10, "ac broke, blinking e6" | Right diagnosis (power and interconnect wiring), a bit generic; adds a "use a multimeter" caution the strips don't support | Faithfulness 0.54 (0.54, 0.64 and 0.54 over three scoring runs of the same output), Groundedness 5 | **Partly.** Faithfulness is right that there's an unsupported claim; Groundedness misses it. |
| q14, NC-SP36 | Wrong: applies an SP09–SP24 procedure to a model the guide excludes | Groundedness 5 and Faithfulness 0.50 on the first run, before out-of-scope rows were excluded | **No.** It is grounded in the text but wrong for the question. Only the abstention check catches it. |

**Takeaways:** Foundry Groundedness gave 5/5 to every answered row, so on this set it doesn't separate good from bad answers. RAGAS Faithfulness discriminates more, but it is strict about connective claims and varies between runs: over three scoring runs of identical outputs, q10 scored 0.54, 0.64 and 0.54, and q05 0.67, 0.62 and 0.67. The overall mean was 0.81, 0.83 and 0.84; the first two runs also had harness bugs that were fixed before the last one. The failures a person would care about (q07, q08, q14) are caught by the plain-code checks, not by the LLM judges.

## CI

`.github/workflows/eval.yml` runs on `workflow_dispatch`, and on pushes to `main` that touch `crag/**`, `config.py`, `llm/**` or `eval/**`. It signs in with the same OIDC variables as `deploy-api.yml` (`AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`). Then it runs both scripts with `--fail-under`, uploads `outputs.jsonl` and `results/` as an artifact, and adds the table to the run summary. `deploy-api.yml` now ignores `apps/api/eval/**`.

Besides its deploy roles (AcrPush, Container Apps Contributor, Reader on the resource group), the GitHub identity `id-fa-github` needs three read-only data-plane roles for this job. They were assigned on 5 December 2026 with these commands:

```powershell
$rg  = "rg-facilityassist-free"
$principal = az identity show -n id-fa-github -g $rg --query principalId -o tsv

# 1. Azure OpenAI: the pipeline's chat, grader and embedding calls, and the eval judge
$aoai = az cognitiveservices account show -n rag-facilityassist -g $rg --query id -o tsv
az role assignment create --assignee-object-id $principal --assignee-principal-type ServicePrincipal --role "Cognitive Services OpenAI User" --scope $aoai

# 2. AI Search: query the fm-knowledge index
$srch = az search service show -n srch-fa-rag-assist -g $rg --query id -o tsv
az role assignment create --assignee-object-id $principal --assignee-principal-type ServicePrincipal --role "Search Index Data Reader" --scope $srch

# 3. Cosmos DB: read the tenant record (built-in Data Reader, data-plane RBAC).
#    Scope "/" (the account), not "/dbs/facility": the SDK reads account metadata first.
az cosmosdb sql role assignment create -a cosmos-fa-rag-assist -g $rg --principal-id $principal --role-definition-id 00000000-0000-0000-0000-000000000001 --scope "/"
```

If the job fails with "Tenant 'mytenant' not found in Cosmos", the Cosmos role is missing or scoped to the database only. The tenant lookup treats any read error as "not found".

The federated credential that `deploy-api.yml` uses (branch `main`) also covers this workflow, because both jobs run on `main` without a GitHub environment. A `workflow_dispatch` from another branch would need its own federated credential.
