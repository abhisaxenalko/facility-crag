# 04 · Corrective RAG pipeline (`facility_api/crag`)

Plain RAG trusts whatever retrieval returns. **Corrective RAG** grades the retrieval first and *acts* on the grade: it refines good results, rewrites the query or falls back to other sources when results are weak, and refuses to answer when nothing reliable is found. For maintenance procedures this matters, because a confident wrong step can injure someone or damage equipment.

| Status | Capability |
|---|---|
| ✅ | LangGraph state machine with 10 nodes and conditional routing |
| ✅ | `perceive`: photos → structured `ImageObservation` (equipment, make, model, fault codes, nameplate) |
| ✅ | `condense`: follow-up questions rewritten into a standalone question using the last 6 turns |
| ✅ | Per-passage LLM relevance grading (parallel, small model) |
| ✅ | Query rewrite loop, per-tenant external fallback, "insufficient" refusal path |
| ✅ | Knowledge refinement (decompose → filter → recompose into tagged strips) |
| ✅ | Structured answer generation with citations and safety fields |
| ✅ | Groundedness verification that removes unsupported steps |
| ✅ | Stage streaming to the UI, confidence score, offline fake LLM for tests |
| ✅ | OpenTelemetry span per node (`crag.<node>`) with tenant ID, no prompt content |
| ✅ | Prompt Shields and moderation on the question (in the router, before the graph runs) |
| ✅ | Optional trace collector (passages, grades, strips, route) used by the evaluation harness; answers unchanged |
| ✅ | Golden-set evaluation: Foundry + RAGAS + plain-code CRAG checks, with a CI workflow ([14](14-evaluation.md)) |
| 🔜 | Answer caching; fixes for the evaluation's findings (q14 routing, refine losing facts) |

---

## 1. The graph

```mermaid
flowchart TD
    S((START)) --> HP{"photos<br/>attached?"}
    HP -->|yes| P["perceive<br/>gpt-4.1 vision → ImageObservation<br/>fills blank asset type / model"]
    HP -->|no| C
    P --> C["condense<br/>history? → standalone question (grader)<br/>+ observation terms → search query"]
    C --> R["retrieve<br/>KnowledgeStore.search<br/>(tenant filter, site and the user's own asset type)"]
    R --> G["grade<br/>LLM grader per passage<br/>→ relevant / partial / irrelevant"]
    G --> D{"verdict"}
    D -->|"correct<br/>≥ 2 relevant"| F["refine<br/>extract useful sentences<br/>as tagged strips"]
    D -->|"ambiguous<br/>some relevant or partial"| X1{"external fallback<br/>enabled for tenant?"}
    X1 -->|yes| E["external_search"]
    X1 -->|no| F
    D -->|"incorrect<br/>nothing relevant"| RW{"rewrites < max?"}
    RW -->|yes| W["rewrite<br/>LLM query rewrite"] --> R
    RW -->|no| X2{"external fallback<br/>enabled?"}
    X2 -->|yes| E
    X2 -->|no| I["insufficient<br/>safe refusal + escalate"]
    E --> F
    F --> HS{"any strips?"}
    HS -->|no| I
    HS -->|yes| GEN["generate<br/>structured ResolutionAnswer draft"]
    GEN --> V["verify<br/>groundedness check,<br/>drop unsupported steps"]
    V -->|"no steps left"| I
    V --> Z((END))
    I --> Z
```

Source: `crag/graph.py` (`CragPipeline._build`, `route_after_grade`).

`perceive` and `condense` are the conversational, multimodal front of the graph. After them the pipeline is the same text CRAG it always was, which keeps it testable. Design reasons are in [13](13-multimodal-and-conversation.md#2-graph-changes).

## 2. State

```mermaid
classDiagram
    class CragState {
        Tenant tenant
        TroubleshootRequest request
        list~tuple~ history
        list~ImageInput~ images
        ImageObservation observation
        str question
        AssetType asset_type
        str asset_model
        str query
        list~Passage~ passages
        list~Passage~ relevant
        list~Passage~ partial
        Verdict verdict
        int rewrites
        list~Passage~ external
        dict~str, Passage~ sources
        list~Strip~ strips
        GeneratedAnswer draft
        ResolutionAnswer answer
    }
```

`sources` maps **citation IDs** to passages: `c1…cn` for tenant documents and `e1…en` for external ones. Every strip and step refers to these IDs, so citations can always be traced back.

## 3. Node by node

| Node | Stage event | Model tier | Input → output | Failure behaviour |
|---|---|---|---|---|
| `perceive` | `perceiving`, then "Detected NC-SP24 · E4" | **chat** with vision | photos + question → `observation`; blank `asset_type` / `asset_model` filled | Failure → no observation, the turn continues text-only |
| `condense` | `condensing` (only with history) | grader | last 6 (question, summary) pairs + new message → standalone `question`; `query` = question + observation terms | Failure → the message is used as-is |
| `retrieve` | `retrieving` | – (embedding for the vector query) | query + scope → `passages` (top 8) | Exception → `error` event |
| `grade` | `grading`, then `grading` with "n of m relevant" | **grader** (e.g. gpt-4.1-mini), 8 in parallel | each passage → relevance → `relevant`, `partial`, `verdict` | One failed grade counts as irrelevant. The run continues |
| `rewrite` | `rewriting` | grader | original issue → expanded search query | Empty result → keep original query |
| `external_search` | `external_search` | – | query → ≤ 3 external passages | Failure → no external passages |
| `refine` | `refining` | chat | issue + passages → `strips[]` (cited sentences) | Strips citing unknown IDs are dropped |
| `generate` | `generating` | **chat** (e.g. gpt-4.1) | issue + observation + tenant safety policy + strips (+ the photos) → `GeneratedAnswer` | Exception → `error` event |
| `verify` | `verifying` | grader | strips + numbered steps → unsupported step numbers | Unsupported steps removed. None left → `insufficient` |
| `insufficient` | – | – | → fixed safe answer (`cragPath = insufficient`) | – |

### Verdict rules (`grade`)

| Condition | Verdict |
|---|---|
| relevant ≥ `MIN_RELEVANT_DOCS` (2) | `correct` |
| ≥ 1 relevant **or** ≥ 1 partial | `ambiguous` |
| otherwise | `incorrect` |

Grading always uses the **standalone question** (the technician's message, or its condensed form for a follow-up) plus the photo observation, even after a rewrite. The rewrite only widens recall; it does not change what counts as relevant.

Retrieval filters only on the asset type the **user** chose. A type inferred from a photo is used in the query text, not as a filter, because a wrong inference would silently hide the right documents.

## 4. Three paths, walked through

### 4.1 Correct: answered from the tenant's documents

```mermaid
sequenceDiagram
    participant G as Graph
    participant S as Search
    participant L as LLM
    G->>S: "AC running but not cooling, coil iced"
    S-->>G: 6 passages
    G->>L: grade x6 (parallel)
    L-->>G: 3 relevant, 2 partial, 1 irrelevant → correct
    G->>L: refine (c1..c5)
    L-->>G: 9 strips
    G->>L: generate
    L-->>G: 6 steps citing c1, c2, c3
    G->>L: verify
    L-->>G: grounded
    Note over G: cragPath internal, confidence 0.85
```

### 4.2 Incorrect, then rewrite, then external fallback

```mermaid
sequenceDiagram
    participant G as Graph
    participant S as Search
    participant X as External
    participant L as LLM
    G->>S: "Escalator handrail squeaking"
    S-->>G: 2 weak passages
    G->>L: grade → incorrect
    G->>L: rewrite
    L-->>G: "escalator handrail drive chain noise lubrication troubleshooting"
    G->>S: search again
    S-->>G: still nothing relevant → incorrect, no rewrites left
    G->>X: external search (tenant enabled)
    X-->>G: e1..e3
    G->>L: refine, generate, verify
    Note over G: cragPath internal_plus_external, confidence ≤ 0.35
```

### 4.3 Follow-up with a photo

```mermaid
sequenceDiagram
    participant G as Graph
    participant L as LLM
    participant S as Search
    Note over G: history: "Indoor unit shows E4" → "Spin the fan by hand, check CN7…"
    G->>L: perceive (photo of the nameplate)
    L-->>G: Northwind NC-SP24, E4, fan not moving
    G->>L: condense "what if that doesn't fix it?" + history
    L-->>G: "Northwind NC-SP24 E4 persists after checking the fan and CN7, next steps"
    G->>S: standalone question + NC-SP24 E4
    Note over G: grade → refine → generate → verify as in 4.1,<br/>the UI shows "Understood as …" and the observation card
```

### 4.4 Insufficient: refuse rather than guess

With the external fallback disabled (or nothing found anywhere), the graph goes to `insufficient`. It returns a safe answer with **no steps**: the tenant's safety notice, LOTO, "requires certified technician", and "escalate to supervisor or OEM". `confidence = 0.1`.

## 5. Answer shape and confidence

```mermaid
classDiagram
    class ResolutionAnswer {
        str summary
        list~str~ safetyWarnings
        bool requiresCertifiedTechnician
        list~str~ toolsAndParts
        list~ResolutionStep~ steps
        list~str~ verification
        list~str~ escalateIf
        list~Citation~ citations
        CragPath cragPath
        float confidence
        str standaloneQuestion
        ImageObservation observation
    }
    class ResolutionStep {
        int order
        str instruction
        str caution
        list~str~ citationIds
    }
    class Citation {
        str id
        str title
        str source
        int page
        str url
        str snippet
        str documentId
        str pageImageUrl
    }
    ResolutionAnswer "1" *-- "many" ResolutionStep
    ResolutionAnswer "1" *-- "many" Citation
```

`pageImageUrl` is a 10-minute read link to the rendered PDF page, added by the router after the graph finishes (the stored answer keeps only the blob path, and links are re-signed when a conversation is reloaded). `standaloneQuestion` is set only when `condense` changed the wording.

Confidence is a simple, explainable heuristic (`verify` node):

```
base       = {correct: 0.85, ambiguous: 0.65, incorrect: 0.45}[verdict]
confidence = base − 0.10 × (any external citation used) − 0.10 × (any step removed by verify)
clamped to [0.05, 1.0]; insufficient = 0.10
```

🔜 Calibrate it against technician outcomes ("fixed / not fixed") collected by the feedback endpoint.

## 6. Prompting and safety

| Concern | Handling (`crag/prompts.py`) |
|---|---|
| Prompt injection from documents or user text | Prompt Shields screen the question before the graph runs. All untrusted text is HTML-escaped inside `<question>`, `<history_question>`, `<history_answer>`, `<image_observation>`, `<passage>`, `<strip>` and `<step>` tags. System prompts say tag content is data, including text read from a photo |
| Hallucinated procedures | Generation may use **only** strips. Verification removes unsupported steps. With no strips the graph refuses |
| Hazardous work | Generator must put LOTO/PPE first and set `requiresCertifiedTechnician` for refrigerant, high-voltage, gas and lift work. Tenant safety policy is injected |
| Output format | JSON-schema structured output from Pydantic models, temperature 0 |
| Cost | Condense, grading, rewrite and verification use the small **grader** deployment. Only perceive, refine and generate use the large model; photos go to at most two calls (perceive and generate) |

## 7. Testing without Azure

`llm/fake.py` (`FakeLLM`) reads the tagged prompt sections and returns deterministic results: keyword-overlap grading, sentence-level strips and steps from strips. Tests in `tests/test_crag.py` cover:

- the correct path uses only internal citations
- an irrelevant question → rewrite → external fallback
- no fallback → `insufficient` with zero steps
- a verifier that rejects a step → that step is removed and confidence drops
- the SSE endpoint emits `session … final` with a well-formed answer
- a follow-up is condensed using the history; a photo fills in the asset model; a vision failure falls back to text (`tests/test_multimodal.py`)

These tests check *behaviour* against a fake LLM. They say nothing about how good real answers are.

## 8. Quality evaluation on real Azure

✅ `apps/api/eval/` runs this graph on live Azure against a 15-question golden set and scores it in one run: Foundry judges, RAGAS, and plain-code CRAG checks. The full flow and choices are in [14 · Evaluation](14-evaluation.md). For the pipeline, the first runs found:

| Finding | Node | Detail |
|---|---|---|
| An out-of-scope question was answered (q14) | **route after grade** | One *partial* passage and no *relevant* one gives `ambiguous`, which goes to refine and generate when external fallback is off. A "partial only" result should probably count as `incorrect` |
| Key facts dropped (q07) | **refine** | The section was retrieved and graded relevant, but the strips left out the priority and contact sentences |
| A section never retrieved (q08) | **retrieve** | The escalation-contacts section wasn't in the top 8 |
| The rewrite node never ran | **rewrite** | Hybrid search found the right sections even for badly worded questions, so no verdict was `incorrect` |
| The certified-technician flag is set for refrigerant only | **generate** | The prompt rule doesn't cover electrical isolation. A product decision, not yet a bug |

🔜 Per-asset-class golden sets, a CRAG-vs-plain-RAG ablation, and a judge from a different model family.
