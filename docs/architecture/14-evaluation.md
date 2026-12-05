# 14 · Evaluation: how we measure whether answers are right

FacilityAssist's pipeline is built to refuse rather than guess (see [12](12-rag-architecture-and-flow.md)). This document explains how we **prove** that it works: the golden set, the evaluation flow, what each metric means, the design choices behind the harness, the results so far, and how it runs in CI.

| If you want… | Read |
|---|---|
| The flow and the reasons behind it | **this document** |
| Every metric's exact definition, run commands, cost and the full hand-check | [`apps/api/eval/README.md`](../../apps/api/eval/README.md) |
| The CRAG pipeline being evaluated | [04 · CRAG pipeline](04-crag-pipeline.md), [12 · How the RAG app works](12-rag-architecture-and-flow.md) |

---

## 1. Why evaluation, when CRAG already checks itself

CRAG and evaluation do different jobs:

| | Corrective RAG | Evaluation |
|---|---|---|
| **What it is** | Part of the app: **runtime control** | A tool for the team: **measurement** |
| **When it runs** | On every question, *before* the technician sees the answer | Offline, on a fixed golden set, on demand or in CI |
| **What it does** | **Changes the outcome**: drops bad passages, rewrites the query, removes unsupported steps, refuses | **Changes nothing**: produces scores |
| **Who it serves** | The technician at the broken unit | The engineers changing prompts, models or chunking |

CRAG is the **brakes**; evaluation is the **crash test**. Evaluation is also what makes CRAG defensible: it shows whether the extra grading and verification calls actually prevent wrong answers.

---

## 2. The evaluation flow

```mermaid
flowchart LR
    gold[("eval/golden.jsonl<br/>15 questions:<br/>expected facts, sources,<br/>reference, should_answer")]
    subgraph P["1 · run_pipeline.py (once per question)"]
        ten["load tenant record<br/>(Cosmos DB)"]
        crag["real CRAG graph<br/>APP_MODE=azure<br/>+ trace collector"]
    end
    out[("eval/outputs.jsonl<br/>answer, top-8 passages,<br/>grades, strips, route,<br/>confidence, latency")]
    subgraph E["2 · evaluate.py: one azure-ai-evaluation evaluate() run"]
        f["Foundry judges<br/>Groundedness · Relevance · Retrieval"]
        r["RAGAS 0.4.4 (custom evaluators)<br/>Faithfulness · Response relevancy<br/>Context precision · Context recall"]
        c["CRAG checks (plain code)<br/>abstention · citations · safety flag<br/>key facts · hit@8"]
    end
    res[("eval/results/&lt;UTC&gt;.json<br/>+ summary table")]
    gate{"3 · thresholds.json<br/>--fail-under"}

    gold --> P
    ten --> crag
    P --> out --> E
    f --> res
    r --> res
    c --> res
    res --> gate
    gate -->|"all gates met"| ok(["pass"])
    gate -->|"a gate missed"| ko(["fail: exit 1"])
```

### Step by step

1. **The golden set** ([`apps/api/eval/golden.jsonl`](../../apps/api/eval/golden.jsonl)) holds 15 questions built from the two sample documents in `samples/knowledge-base/`. Each row has:
   - the question, and optionally a site or asset type;
   - `should_answer`: false for the three out-of-scope questions;
   - `expected_facts`: the key facts a good answer must contain, each with acceptable phrasings;
   - `expected_sources`: document plus section heading;
   - a short `reference` answer;
   - a `category`.

   | Category | Questions | Tests |
   |---|---|---|
   | `single_doc` | q01–q06 | Answers from one document: fault codes, values, procedures |
   | `multi_doc` | q07–q09 | Combining the manufacturer guide with the site's own rules |
   | `rewrite` | q10–q12 | Badly worded questions ("ac broke, blinking e6") |
   | `out_of_scope` | q13–q15 | Questions the documents can't answer: the right result is a refusal |

2. **Run the pipeline once** ([`run_pipeline.py`](../../apps/api/eval/run_pipeline.py)):
   - It builds the same composition root as the API in `APP_MODE=azure` and loads the tenant record (`mytenant`) from Cosmos DB.
   - It calls the **real CRAG graph directly**, not over HTTP, with an optional **trace collector** added to `crag/graph.py`. The collector records the top-8 passages, each grade, the strips, the route and any rewritten query. A test proves the answer is unchanged when tracing is on.
   - Everything is saved to `outputs.jsonl`.

   Because the router is skipped, sign-in, rate limits and Content Safety are **not** part of the run: this evaluates answer quality, not the HTTP layer.

3. **Score everything in one run** ([`evaluate.py`](../../apps/api/eval/evaluate.py)): a single `azure-ai-evaluation` `evaluate()` call with 12 evaluators in three groups (section 3). The judge is `gpt-4.1-mini` on `rag-facilityassist`, reached with `DefaultAzureCredential`, the same keyless sign-in as the app.
   - The structured answer is turned into text for the LLM judges: summary, safety warnings, then the numbered steps.
   - Out-of-scope rows only get the abstention check.

4. **Gate** ([`thresholds.json`](../../apps/api/eval/thresholds.json)): with `--fail-under`, the script exits 1 if any overall gate is missed:

   | Gate | Threshold | Why |
   |---|---|---|
   | `pass_rate` | ≥ 0.80 | The headline number |
   | `abstention_acc` | = 1.00 | A wrong answer to an out-of-scope repair question is the worst outcome |
   | `citation_valid` | = 1.00 | Every step must cite a real source |
   | `ragas_faithfulness` | ≥ 0.80 | Grounding, at claim level |
   | `hit@k` | ≥ 0.90 | Retrieval finds the expected section |

   **A row passes** when abstention is correct, and, for answerable rows, key-fact recall ≥ 0.6 and every citation is valid.

---

## 3. What each group measures

| Group | Metrics | What it answers | Needs a reference? |
|---|---|---|---|
| **CRAG checks** (plain code, no LLM) | `abstention_acc`, `citation_valid`, `safety_flag_ok`, `key_fact_recall`, `hit@k`, `source_recall@k` | Did it refuse when it should? Are citations real? Is the certified-technician flag set? Are the key facts there? Was the right section retrieved? | Uses the golden set's facts and sources |
| **RAGAS** (LLM judge, 0–1) | **Faithfulness** (the CI gate), Response relevancy, Context precision, Context recall | Is every claim supported? Does it address the question? Are useful passages ranked first? Did retrieval find everything needed? | Precision and recall do |
| **Foundry** (LLM judge, 1–5, with a reason) | Groundedness, Relevance, Retrieval | The same questions as RAGAS, from Microsoft's prompts and scale | No |

**Two contexts, on purpose:**
- **Retrieval metrics** (context precision and recall, Foundry Retrieval, hit@8) read the **top-8 passages**, because they measure search.
- **Faithfulness and Groundedness** read the **knowledge strips**, because that's what the generator actually saw. Scoring faithfulness against raw passages would hide the refine step's effect.

---

## 4. Design choices

### Run the pipeline once, score many times

**Choice.** `run_pipeline.py` saves outputs; `evaluate.py` only reads them.

**Core concept.** Separate *producing* answers from *judging* them. A run is a fixed artefact.

**Why here.** You never pay for the pipeline twice, and when an evaluator changes (a bug fix, a new metric), old outputs can be re-scored. This also exposed how much LLM judges move between runs on *identical* answers.

### Foundry and RAGAS in one run

**Choice.** The `azure-ai-evaluation` SDK hosts the run; RAGAS metrics and the CRAG checks are wrapped as **custom evaluators** in the same call.

**Core concept.** One evaluation framework, many metric sources, one results table.

**Why here.**
- Foundry fits the rest of the app: Entra sign-in, the same Foundry resource, and a path to safety evaluators and to scoring live traffic later.
- RAGAS has the clearest retrieval metrics and is the vocabulary most people use for RAG evaluation.
- Neither measures what makes this app CRAG, which is why the plain-code checks are there.

### Plain-code checks first

**Choice.** Abstention, citation validity, the safety flag and key-fact recall are computed by code, with no LLM.

**Core concept.** Use an LLM judge only for what code can't decide. Deterministic checks are free, exact and repeatable.

**Why here.** They read the `ResolutionAnswer` fields directly. In the first run they were the **only** checks that caught all three real failures (section 5).

### Faithfulness is the gate; Groundedness is a cross-check

**Core concept.** Two judges measuring the same property differently. Gate on one, and read the rows where they disagree.

**Why here.** Faithfulness is claim-level, so 0.8 means about one claim in five is unsupported, which is easier to act on than a 1–5 label. Groundedness came out at 5/5 on every answered row, including wrong ones, so it doesn't separate good from bad answers on this set.

### Kept out of the deployed image

**Choice.** Evaluation libraries live in a separate uv dependency group, `eval`; RAGAS is pinned to 0.4.4.

**Why here.** RAGAS and the evaluation SDK pull in large dependencies the API never uses. Pinning matters because RAGAS's API changed a lot between releases.

### Hand calibration before trust

**Choice.** Five answers were read by a person and compared with every judge's score (the table is in the [eval README](../../apps/api/eval/README.md#first-run-results-and-hand-check-5-december-2026)).

**Core concept.** An uncalibrated LLM judge produces confident-looking numbers that may be wrong. Here the judge is also the same model as the generator, which tends to make it lenient.

---

## 5. Results so far

Three full runs against live Azure on 5 December 2026, at the same pipeline code: two on a laptop and one in GitHub Actions:

| | Run 1, laptop (`20261205T112247Z`) | Run 2, laptop (`20261205T114154Z`) | Run 3, CI (`20261205T123241Z`) |
|---|---|---|---|
| **Pass rate** | **0.80** (12/15) | **0.80** (12/15) | **0.80** (12/15) |
| Correct refuse/answer decisions | 14/15 | 14/15 | 14/15 |
| Key-fact recall | 0.87 | 0.82 | 0.86 |
| Citation validity / hit@8 | 1.00 / 1.00 | 1.00 / 1.00 | 1.00 / 1.00 |
| RAGAS faithfulness | 0.84 | **0.76** | 0.79 |
| Foundry groundedness | 5.00 | 5.00 | 5.00 |
| Mean time per question | 12.0 s | 11.3 s | 7.7 s |
| Cost | about $0.35 | about $0.35 | about $0.35 |

**The same three questions failed every time**, for real pipeline reasons:

| Question | What went wrong | Where in the pipeline |
|---|---|---|
| **q14**, a model the guide doesn't cover | Answered with a procedure for other models instead of refusing | **Routing:** one *partial* passage and no *relevant* one gives `ambiguous`, which goes straight to generation when external search is off |
| **q07**, server room AC not cooling | Lost the P1 priority, the 1-hour response and IT extension 4999 | **Refine:** the section was retrieved and graded relevant, but the strips dropped those sentences |
| **q08**, low suction and an iced coil | Never named the refrigeration contractor or its number | **Retrieval:** the escalation-contacts section wasn't in the top 8 |

**What the runs taught us:**
- **Faithfulness varies between runs.** It moved between 0.84, 0.76 and 0.79 on very similar answers, mostly from correct answers scored low (q05 at 0.11). Treat a change of a few hundredths as noise, and don't gate a release on one run's faithfulness alone.
- **LLM judges measure support, not completeness.** q07 and q08 scored 1.00 for faithfulness while missing the facts a technician needs. Key-fact recall caught both.
- **The rewrite node never ran.** Hybrid search found the right sections even for badly worded questions, so q10–q12 test robustness to wording, not the rewrite.
- **The safety-flag check scores 0.50**, because the generator flags refrigerant work only, while the check also expects the flag for electrical isolation. That's a product decision to make, not a bug yet.

**Quoting it.** "On a 15-question golden set run against the live Azure pipeline, FacilityAssist passed 80%: a row passes only if it correctly answers or refuses, hits at least 60% of the expected key facts, and cites a real source on every step. The plain-code checks caught all three real failures that the LLM judges rated as fine."

---

## 6. Running it in CI

[`.github/workflows/eval.yml`](../../.github/workflows/eval.yml) runs both scripts with `--fail-under`, uploads `outputs.jsonl` and `results/` as an artifact, and writes the summary table to the run page.

```mermaid
flowchart LR
    push(["push to main touching crag/, config.py,<br/>llm/ or eval/ — or Run workflow"]) --> login["azure/login (OIDC)<br/>as id-fa-github"]
    login --> run["run_pipeline.py<br/>(Python 3.12, eval group)"]
    run --> score["evaluate.py --fail-under"]
    score --> art["artifact: outputs + results<br/>summary on the run page"]
    score -->|"gate missed"| red(["job fails"])
```

**It's separate from deployment.** `deploy-api.yml` ignores `apps/api/eval/**`, and a failed evaluation doesn't stop or undo a deploy. It reports quality, so a team can decide whether to roll back.

**Roles.** The same identity that deploys, `id-fa-github`, signs in through the existing `main` federated credential. Evaluation needs three **read-only data roles** on top of its deploy roles:

| Role | Scope | Used for |
|---|---|---|
| Cognitive Services OpenAI User | `rag-facilityassist` | The pipeline's model calls and the judge |
| Search Index Data Reader | `srch-fa-rag-assist` | Querying the index |
| Cosmos DB Built-in Data Reader | the Cosmos **account** (scope `/`) | Reading the tenant record |

> **Cosmos scope gotcha.** A Data Reader assignment scoped to the database (`/dbs/facility`) isn't enough: the SDK first reads account metadata, which needs the account scope. The symptom is "Tenant 'mytenant' not found", because the tenant lookup treats any read error as "not found". Assign the role with `--scope "/"`. Assigned to `id-fa-github` on 5 December 2026.

**A deadlock found in CI, now fixed.** The first CI run hung in scoring for 28 minutes, while it finished in about 3 minutes on a laptop. Each judge call waited for one of 4 shared slots using `asyncio.to_thread`, and an event loop's thread pool has CPUs + 4 threads: 8 on GitHub's 4-vCPU runner, 20 on a 16-CPU laptop. On the runner, rows *waiting* for a slot filled every thread, so the rows *holding* a slot never got a thread for their judge call. The slot is now polled on the event loop, and both steps have their own timeouts (10 and 15 minutes).

**Cost.** About $0.35 per run, mostly RAGAS judge tokens. A CI run takes about 5 minutes. It runs only when pipeline, model or evaluation code changes, or by hand.

**Expected state today.** The workflow fails its gates until q14 is fixed (abstention must be 15/15) and faithfulness is at or above 0.80. That's the harness doing its job.

---

## 7. Next steps

| Next | Why |
|---|---|
| **Fix q14's routing**: treat "partial only, no relevant" as `incorrect` | Makes abstention 15/15; the most important failure |
| **Fix the refine step losing facts** (q07) and the **retrieval miss** (q08) | The multi-document category passes only 1 of 3 |
| **Decide the certified-technician rule** for electrical isolation | Then fix either the prompt or the check |
| **Stabilise the faithfulness gate**: average several runs, or gate on the code checks and report faithfulness | One noisy run shouldn't fail CI |
| **A judge from a different model** | Same-model judges are lenient towards their own style |
| **Grow the golden set** from real questions and "not fixed" feedback, per tenant | 15 questions is a smoke test: one question is about 7 points |
| **CRAG ablation**: run plain RAG against full CRAG on the same set | Shows what grading, rewrite and verify are worth for their cost |
| **Foundry safety evaluators** (indirect attack) and **online evaluation** on Application Insights traces | Injection through documents; quality on live traffic |
