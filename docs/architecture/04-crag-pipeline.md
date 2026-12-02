# 04 · Corrective RAG pipeline (`facility_api/crag`)

Plain RAG trusts whatever retrieval returns. **Corrective RAG** grades the retrieval first and *acts* on the grade: it refines good results, rewrites the query or falls back to other sources when results are weak, and refuses to answer when nothing reliable is found. For maintenance procedures this matters, because a confident wrong step can injure someone or damage equipment.

| Status | Capability |
|---|---|
| ✅ | LangGraph state machine with 8 nodes and conditional routing |
| ✅ | Per-passage LLM relevance grading (parallel, small model) |
| ✅ | Query rewrite loop, per-tenant external fallback, "insufficient" refusal path |
| ✅ | Knowledge refinement (decompose → filter → recompose into tagged strips) |
| ✅ | Structured answer generation with citations and safety fields |
| ✅ | Groundedness verification that removes unsupported steps |
| ✅ | Stage streaming to the UI, confidence score, offline fake LLM for tests |
| 🔜 | Prompt Shields on input, conversation memory for follow-ups, answer caching, Foundry evaluations in CI |

---

## 1. The graph

```mermaid
flowchart TD
    S((START)) --> R["retrieve<br/>KnowledgeStore.search<br/>(tenant filter, site and asset scope)"]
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

## 2. State

```mermaid
classDiagram
    class CragState {
        Tenant tenant
        TroubleshootRequest request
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
| `retrieve` | `retrieving` | – (embedding for the vector query) | query + scope → `passages` (top 8) | Exception → `error` event |
| `grade` | `grading`, then `grading` with "n of m relevant" | **grader** (e.g. gpt-4.1-mini), 8 in parallel | each passage → relevance → `relevant`, `partial`, `verdict` | One failed grade counts as irrelevant. The run continues |
| `rewrite` | `rewriting` | grader | original issue → expanded search query | Empty result → keep original query |
| `external_search` | `external_search` | – | query → ≤ 3 external passages | Failure → no external passages |
| `refine` | `refining` | chat | issue + passages → `strips[]` (cited sentences) | Strips citing unknown IDs are dropped |
| `generate` | `generating` | **chat** (e.g. gpt-4.1) | issue + tenant safety policy + strips → `GeneratedAnswer` | Exception → `error` event |
| `verify` | `verifying` | grader | strips + numbered steps → unsupported step numbers | Unsupported steps removed. None left → `insufficient` |
| `insufficient` | – | – | → fixed safe answer (`cragPath = insufficient`) | – |

### Verdict rules (`grade`)

| Condition | Verdict |
|---|---|
| relevant ≥ `MIN_RELEVANT_DOCS` (2) | `correct` |
| ≥ 1 relevant **or** ≥ 1 partial | `ambiguous` |
| otherwise | `incorrect` |

Grading always uses the technician's **original** question, even after a rewrite. The rewrite only widens recall; it does not change what counts as relevant.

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

### 4.3 Insufficient: refuse rather than guess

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
    }
    ResolutionAnswer "1" *-- "many" ResolutionStep
    ResolutionAnswer "1" *-- "many" Citation
```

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
| Prompt injection from documents or user text | All untrusted text is HTML-escaped inside `<question>`, `<passage>`, `<strip>` and `<step>` tags. System prompts say tag content is data |
| Hallucinated procedures | Generation may use **only** strips. Verification removes unsupported steps. With no strips the graph refuses |
| Hazardous work | Generator must put LOTO/PPE first and set `requiresCertifiedTechnician` for refrigerant, high-voltage, gas and lift work. Tenant safety policy is injected |
| Output format | JSON-schema structured output from Pydantic models, temperature 0 |
| Cost | Grading, rewrite and verification use the small **grader** deployment. Only refine and generate use the large model |

## 7. Testing without Azure

`llm/fake.py` (`FakeLLM`) reads the tagged prompt sections and returns deterministic results: keyword-overlap grading, sentence-level strips and steps from strips. Tests in `tests/test_crag.py` cover:

- the correct path uses only internal citations
- an irrelevant question → rewrite → external fallback
- no fallback → `insufficient` with zero steps
- a verifier that rejects a step → that step is removed and confidence drops
- the SSE endpoint emits `session … final` with a well-formed answer

🔜 **Quality evaluation:** golden Q&A sets per asset class, run through Azure AI Foundry evaluators (groundedness, relevance, retrieval) as a CI quality gate.
