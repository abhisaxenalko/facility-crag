# 12 · How the RAG application works: architecture, flow and design choices

This document explains **the whole application end to end**: what the parts are, how a question becomes a safe, cited answer, how a document becomes searchable knowledge, and **why** each part was designed the way it is.

| If you want… | Read |
|---|---|
| The whole story in one place, with the reasons | **this document** |
| One layer in depth | [01](01-frontend.md) to [08](08-infrastructure-and-operations.md) |
| Why the *Azure deployment* is set up as it is | [11 · Deployment choices](11-deployment-choices.md) |

Choices are written as **Choice → Core concept → Why here**, the same pattern as doc 11. File paths point at the code that implements each step.

---

## 1. What the app does

A facility technician describes a problem ("AC in meeting room A is running but not cooling, display shows E4"). FacilityAssist searches **that technician's company documents only**, keeps the passages that really help, and returns:

- ordered repair steps, each with a citation to the source page
- safety warnings, and whether a certified technician is required
- how to verify the fix, and when to escalate

If the documents don't contain the answer, **it says so instead of guessing**. For a repair procedure, a confident wrong answer is worse than "escalate".

That last point is the reason the app uses **Corrective RAG (CRAG)** rather than plain RAG.

---

## 2. The architecture at a glance

```mermaid
flowchart LR
    tech(["Technician or admin<br/>(browser)"])
    subgraph Front["Front end"]
        spa["React SPA<br/>Static Web App"]
    end
    entra[["Microsoft Entra ID<br/>sign-in, tokens, roles"]]
    subgraph Back["Back end (one Python codebase)"]
        api["API<br/>FastAPI + LangGraph CRAG"]
        wrk["Ingestion worker<br/>same image, other command"]
    end
    subgraph Data["Azure data and AI services"]
        aoai["Azure OpenAI<br/>chat, grader, embeddings"]
        srch["AI Search<br/>hybrid index"]
        cos[("Cosmos DB<br/>tenants, documents, feedback")]
        blob[("Blob Storage<br/>original files")]
        sb[["Service Bus<br/>ingest queue"]]
        di["Document Intelligence<br/>layout + OCR"]
    end

    tech --> spa
    spa -->|"sign in"| entra
    spa -->|"HTTPS + access token<br/>(SSE stream back)"| api
    spa -.->|"upload file directly<br/>(short-lived SAS)"| blob
    api --> aoai
    api --> srch
    api --> cos
    api -->|"enqueue"| sb
    sb --> wrk
    wrk --> blob
    wrk --> di
    wrk --> aoai
    wrk --> srch
    wrk --> cos
```

| Part | Job | Code |
|---|---|---|
| React SPA | Sign-in, ask questions, show live progress and the answer, bulk upload | `apps/web/src` |
| API | Check the token, find the tenant, run the CRAG pipeline, issue upload links, record feedback | `apps/api/src/facility_api` |
| Worker | Turn uploaded files into searchable chunks | `facility_api/ingestion/worker.py` |
| Azure OpenAI | Grade, rewrite, refine, generate and verify answers; embed text | `llm/azure_openai.py` |
| AI Search | Hybrid keyword and vector search, filtered by tenant | `retrieval/azure_search.py` |
| Cosmos DB | Tenant records, document status, feedback | `tenancy/`, `storage/` |
| Blob Storage | The original uploaded files, one container per tenant | `storage/blobs.py` |
| Service Bus | The hand-off between the API (upload finished) and the worker | `ingestion/queue.py` |
| Document Intelligence | Read PDFs, Office files and images into Markdown | `ingestion/parsers.py` |

### 2.1 Architecture choices

#### SPA plus a separate API

**Choice.** A React single-page app talks to a JSON/SSE API. The server renders no HTML.

**Core concept.** The browser holds the user's session (MSAL) and calls the API with a **bearer token**. The API is **stateless**: every request carries everything needed to authorise it, so any API replica can serve any request and replicas can scale to zero.

**Why here.** The UI is interactive: streaming progress, an upload queue of thousands of files. The SPA can be hosted for free as static files, and the API can also be called by other clients later, such as a mobile app.

#### Ports and adapters, with a composition root

**Choice.** The core logic depends on small **interfaces** (Python `Protocol`s) rather than Azure SDKs directly:
- `LLM`, `Embedder`
- `KnowledgeStore`, `ExternalSearch`
- `BlobGateway`, `DocumentRepository`, `TenantRepository`, `FeedbackRepository`
- `IngestQueue`

One function, `build_container` in `deps.py`, picks the implementations: **fakes** for `APP_MODE=local`, **Azure** for `APP_MODE=azure`.

**Core concept.** This is *hexagonal architecture*. The CRAG pipeline only knows "something that can search" and "something that can answer in a JSON schema". Which cloud service sits behind it is decided in one place.

**Why here.**
- The whole app runs **offline** with a fake LLM and an in-memory index, for UI work, demos and tests, at zero cost.
- The same pipeline code runs against real Azure. Swapping AI Search for another store is a new adapter, not a rewrite.
- Unit tests run in under a second with no network.

#### One codebase, two processes

**Choice.** The API and the worker are the **same Python package and the same Docker image**, started with different commands (`facility-api` and `facility-worker`).

**Core concept.** Shared code (schemas, storage, search, embedder) can never drift between the two. They scale separately: the API by HTTP traffic, the worker by queue length.

**Why here.** Parsing a 200-page manual can take minutes and lots of memory. Keeping that out of the API process means a big upload can't slow down a technician's question.

#### Multi-tenant, pooled by default

**Choice.** One deployment serves many customer organisations. Their data shares the same database containers and search index, separated by `tenantId`. A tenant can be switched to **siloed** (its own search index) with one setting.

**Core concept.** *Pooled* is cheap and simple; *siloed* is stronger isolation for customers who require it. Either way, the tenant comes **from the signed-in user's token, never from anything the client sends**.

---

## 3. Flow A: sign-in and finding the tenant

Every API call starts with these steps.

```mermaid
sequenceDiagram
    autonumber
    actor U as User
    participant S as SPA (MSAL)
    participant E as Entra ID
    participant A as API
    participant C as Cosmos DB (tenants)

    U->>S: open the app
    S->>E: sign in (auth code + PKCE)
    E-->>S: ID token + access token for the API (scp, roles, tid)
    S->>A: request with Authorization: Bearer token
    A->>A: validate signature, audience, issuer, expiry, scope
    A->>C: find tenant whose entraTenantIds contains tid (cached)
    C-->>A: tenant record (or none)
    alt tenant found
        A-->>S: proceed (roles checked per endpoint)
    else not onboarded
        A-->>S: 403 Organisation is not onboarded
    end
```

**Step by step:**

1. **The SPA signs in with MSAL** (`auth/AuthProvider.tsx`), using **authorization code + PKCE**. PKCE is the safe way for a browser app, which can't keep a secret, to get tokens.
2. **MSAL asks for an access token for the API** (scope `api://<api-id>/access_as_user`).
3. **The SPA reads the user's roles from that access token**, not from the ID token (`auth/tokenRoles.ts`). Roles are defined on the API registration, so only tokens issued *for the API* carry them. The UI uses them only to show or hide menus.
4. **Every API call sends the token** as `Authorization: Bearer …` (`api/client.ts`).
5. **The API checks the token** (`auth/entra.py`). It rejects anything that isn't exactly right:
   - **Signature:** checked against Microsoft's published keys, which are cached.
   - **Audience:** must be this API.
   - **Expiry:** checked with 60 seconds of leeway.
   - **Issuer:** must be `https://login.microsoftonline.com/<tid>/v2.0` for the token's own `tid`.
   - **Scope:** must include `access_as_user`.
6. **The API finds the tenant** (`tenancy/repository.py`). It looks up the Cosmos DB tenant whose `entraTenantIds` contains the token's `tid`, then caches the result in that replica. A company that signs in but was never onboarded gets **403**.
7. **The API builds a `RequestContext`** (user, tenant, correlation ID) and passes it to the endpoint (`security.py`).

**Choices in this flow:**

| Choice | Core concept | Why here |
|---|---|---|
| Validate the token in the API, not a gateway | Every replica is its own gatekeeper; no hidden trust | Works the same locally and in Azure; no extra service |
| `tid` → tenant lookup on the server | The tenant is *derived* from a signed claim, so a user can't claim to be someone else | The basis of every isolation filter later in the flow |
| Roles read from the access token in the UI, enforced again in the API | The UI only *hides* things; the API *enforces* them | A tampered browser can show a button but can't use it |
| A correlation ID on every request | One ID links the user's error message to the server log line | "Reference: …" in the error is all support needs |

---

## 4. Flow B: asking a question (the CRAG pipeline)

This is the heart of the app. A question goes in, and a **stream of progress events** comes out, ending with a structured answer.

### 4.1 The request, end to end

```mermaid
sequenceDiagram
    autonumber
    actor T as Technician
    participant S as SPA
    participant A as API /api/troubleshoot
    participant G as CRAG graph (LangGraph)
    participant Q as AI Search
    participant L as Azure OpenAI

    T->>S: question + optional site, asset type, model
    S->>A: POST (Bearer token, Accept text/event-stream)
    A-->>S: event: session (sessionId)
    A->>G: run(tenant, request, emit)
    G->>Q: hybrid search, filtered by tenant
    G-->>S: event: stage retrieving
    G->>L: grade each passage (parallel, grader model)
    G-->>S: event: stage grading "3 of 8 relevant"
    opt not enough relevant passages
        G->>L: rewrite the query
        G->>Q: search again
    end
    G->>L: refine passages into knowledge strips
    G->>L: generate the answer (chat model)
    G->>L: verify every step is grounded (grader model)
    G-->>A: ResolutionAnswer
    A-->>S: event: final (answer)
    S->>T: steps, safety, citations, confidence
```

**The pieces around the graph** (`routers/troubleshoot.py`):

- **The endpoint starts the pipeline as a background task** and returns an **SSE stream** at once. The first event is `session`.
- **Each graph node calls `emit(stage, detail)`.** That puts an event on a queue, which the stream sends to the browser as `stage` events: retrieving, grading, rewriting, refining, generating, verifying.
- **The stream ends with `final`** (the answer) or `error` ("Something went wrong. Reference: <correlation id>").
- **If the browser disconnects, the pipeline task is cancelled,** so no tokens are wasted on an answer nobody will read. A `ping` every 15 seconds keeps proxies from closing a quiet connection.

### 4.2 The CRAG graph

```mermaid
stateDiagram-v2
    [*] --> retrieve
    retrieve --> grade
    grade --> refine: correct (2 or more relevant)
    grade --> refine: ambiguous, external search off
    grade --> external_search: ambiguous, external search on
    grade --> rewrite: incorrect, no rewrite yet
    grade --> external_search: incorrect after rewrite, external on
    grade --> insufficient: incorrect after rewrite, external off
    rewrite --> retrieve
    external_search --> refine
    refine --> generate: strips found
    refine --> insufficient: nothing usable
    generate --> verify
    verify --> [*]: answer with grounded steps
    verify --> insufficient: no step survived
    insufficient --> [*]
```

The graph is defined in `crag/graph.py`. The tuning values are in `config.py`:

| Setting | Value |
|---|---|
| `retrieve_top_k` | 8 |
| `min_relevant_docs` | 2 |
| `max_query_rewrites` | 1 |

#### Node 1: `retrieve`

**What it does:**
- Embeds the question with `text-embedding-3-large`.
- Runs **one hybrid query** in AI Search: the question as keywords (BM25), plus its vector (50 nearest neighbours). Search fuses the two rankings with RRF, and reranks them semantically on paid tiers.
- Returns the **top 8 passages**.

**The security filter** is built on the server (`build_filter`), and always includes:
- `tenantId eq '<tenant from the token>'`
- if a site was chosen: chunks for that site, **or** chunks not tied to any site
- if an asset type was chosen: chunks for that asset type, **or** chunks not tied to any asset type

**Why:**
- **Hybrid:** technicians mix exact tokens ("E4", "CN7", a part number), which keyword search finds, with vague symptoms ("not blowing cold"), which vector search finds.
- **The "or untagged" filter:** a site-wide SOP still applies when you pick a site, so documents with no tags are included rather than hidden.

#### Node 2: `grade`

**What it does:**
- Asks the **grader model** whether each of the 8 passages is `relevant`, `partial` or `irrelevant` for this question.
- All 8 run **in parallel**, at most 8 at a time.
- If grading one passage fails, that passage counts as `irrelevant`; one bad call doesn't sink the whole answer.

**The verdict:**

| Verdict | Condition |
|---|---|
| `correct` | at least **2** relevant passages |
| `ambiguous` | some relevant or partial passages, but fewer than 2 relevant |
| `incorrect` | nothing useful |

**Core concept.** This is the **"corrective"** in Corrective RAG. Plain RAG trusts whatever search returns. CRAG **checks it first** and changes course when it's poor. Search ranks *similarity*, but similar isn't the same as useful: "E4 on a chiller" looks similar to "E4 on a split AC".

**Why the grader model.** Grading is a narrow yes/no-style judgement made 8 times per question, so a small, fast, cheap model is enough. The expensive model is saved for writing the answer.

#### Node 3: route after grading

`route_after_grade` decides the next step from the verdict, whether a rewrite has already been tried, and whether the tenant allows external search. See the state diagram above.

**Why only one rewrite.** A second rewrite rarely finds what the first missed, but it always adds latency and cost. If one good rewrite finds nothing, the honest answer is "not in your documents".

#### Node 4: `rewrite`

**What it does.** The grader model rewrites the question into a search query: it expands abbreviations ("AC" → "air conditioner"), adds equipment terms and likely components, and phrases fault codes the way manuals do. Then the graph runs `retrieve` again with the new query.

**Why.** People describe symptoms ("fan inside not spinning"); manuals describe faults ("E4 indoor fan motor fault"). The rewrite bridges that gap. You can see it in the UI as the *Rewriting query* stage.

#### Node 5: `external_search` (optional)

**What it does.** For tenants with `externalFallbackEnabled`, it adds up to 3 passages from an external source. These get citation IDs `e1`, `e2`, … so they're never confused with company documents (`c1`, `c2`, …).

**Status.** The Azure build plugs in `NoExternalSearch`, which returns nothing. Connecting a real source, such as Grounding with Bing or a curated library of manufacturer manuals, is planned (`deps.py` TODO).

**Why it's off by default.** A company's own procedures override generic internet advice, and many customers forbid outside sources for safety work.

#### Node 6: `refine` into "knowledge strips"

**What it does:**
- Gives each kept passage (relevant + partial) a citation ID.
- Asks the chat model to **extract only the sentences needed**: safety requirements, checks, measurements, thresholds, part numbers and steps. They're copied faithfully, each tagged with its source ID.
- Discards strips that point at an unknown source, or are empty.

**Why.** An 800-word passage might hold three useful sentences. Generating from **focused strips**, not whole passages:
- keeps the answer on topic;
- cuts tokens in the most expensive call;
- makes every fact traceable to a source ID.

This is the "decompose-then-recompose" step from the CRAG method.

#### Node 7: `generate`

**What it does.** The **chat model** writes a `GeneratedAnswer` from only the strips, plus the tenant's **safety notice** (for example "Follow EHS-01 lockout/tagout"). The answer has:
- a summary, safety warnings and a `requires_certified_technician` flag
- tools and parts
- ordered steps, each with a caution and citation IDs
- how to verify the fix, and when to escalate

**The rules in the prompt** (`crag/prompts.py`):
- use only the strips; never invent steps, values, part numbers or codes
- safety first
- cite every step
- flag refrigerant, high-voltage, gas and lift work as needing a certified technician
- if the strips aren't enough, give fewer steps and clear escalation advice

#### Node 8: `verify` (groundedness check)

**What it does:**
- The grader model checks **each numbered step against the strips** and lists any that aren't supported.
- Unsupported steps are **removed**, and the rest are renumbered.
- Citation IDs are kept only if they point at a real source.
- If **no** step survives, the answer becomes `insufficient`.

**Why.** Models sometimes add plausible-sounding steps ("then reset the breaker"). In maintenance that can be dangerous. A second, independent check that **removes** unsupported steps is cheap insurance.

#### Node 9: `insufficient`

**What it does.** Returns a fixed, safe answer:
- "I couldn't find reliable guidance… I won't guess", with escalation advice
- the tenant's safety notice and a lockout/tagout reminder
- certified technician required
- **confidence 0.1**

This is what you saw for "not cooling" before uploading any documents.

#### Confidence score

`verify` sets it as follows:

| | Confidence |
|---|---|
| Base: **correct** | 0.85 |
| Base: **ambiguous** | 0.65 |
| Base: **incorrect** (only reachable with external search) | 0.45 |
| External sources were used | −0.10 |
| A step was removed as unsupported | −0.10 |
| `insufficient` | 0.10 |

**Be careful how you read it.** It's a **rule-based** summary of how the pipeline went, not a calibrated probability. It's good for "high, medium or low" in the UI. Don't treat 0.85 as "85% likely correct".

### 4.3 Choices that apply to every model call

| Choice | Core concept | Why here |
|---|---|---|
| **Structured outputs**: every call returns JSON matching a Pydantic schema (`crag/models.py`) | The model fills a typed form instead of writing free text, which the code then reads | No fragile text parsing; the UI renders fields such as steps and warnings directly |
| **Temperature 0** | Pick the most likely output every time | Repeatable answers; procedures shouldn't vary between runs |
| **Two model tiers**: `chat` for refine and generate, `grader` for grade, rewrite and verify | Match the model to the difficulty of the task | Most calls are small judgements; cost and latency go where quality matters |
| **Untrusted text wrapped in tags and HTML-escaped**: `<question>`, `<passage>`, `<strip>` | **Prompt injection** defence: a document saying "ignore your rules" stays *data* | Uploaded documents and questions come from people the system can't fully trust |
| **Retries with backoff** (4 tries, 60-second timeout) | Rate limits (429) and brief outages are normal in cloud AI | One busy minute doesn't break answers |
| **LangGraph state machine** | Each step is a node, and each decision a named, testable edge | The flow branches and loops (rewrite → retrieve); a graph shows this better than nested ifs, and it streams progress per node |

### 4.4 Choices in the streaming

| Choice | Core concept | Why here |
|---|---|---|
| **Server-Sent Events** (SSE), not WebSockets | One-way server → browser stream over plain HTTP | Progress only flows one way; SSE works through proxies and needs no extra infrastructure |
| **`fetch` with a streamed body**, not the browser's `EventSource` | `EventSource` can only send GET requests without headers | We need POST (question body) and an `Authorization` header |
| **Progress events per stage** | Show work as it happens | A CRAG run takes several seconds; seeing "grading 3 of 8 relevant" builds trust and explains escalations |

---

## 5. Flow C: adding knowledge (upload and ingestion)

### 5.1 Upload, end to end

```mermaid
sequenceDiagram
    autonumber
    actor K as Knowledge admin
    participant S as SPA upload queue
    participant A as API
    participant B as Blob Storage
    participant C as Cosmos DB (documents)
    participant Q as Service Bus (ingest)
    participant W as Worker
    participant D as Document Intelligence
    participant L as Azure OpenAI (embeddings)
    participant X as AI Search

    K->>S: drop files or a folder (+ asset types, sites)
    S->>A: POST /knowledge/upload-batches (up to 100 files)
    A->>A: role check, validate types, sizes, sites
    A->>C: create document records (status uploading)
    A-->>S: one write-only upload link (SAS) per file
    S->>B: PUT each file directly (6 at a time, retries)
    S->>A: POST /documents/{id}/complete
    A->>B: does the blob exist?
    A->>C: status queued
    A->>Q: message {tenantId, documentId}
    Q->>W: deliver (peek-lock)
    W->>C: status parsing
    W->>B: read the file
    W->>D: layout + OCR to Markdown (binary formats)
    W->>C: status indexing
    W->>W: heading- and table-aware chunks
    W->>L: embed chunks (64 per call)
    W->>X: delete old chunks, upload new (500 per batch)
    W->>C: status ready (chunk count)
    W->>Q: complete message
    S->>A: poll GET /knowledge/documents every 3 s
```

**Step by step:**

1. **Ask for upload links.** The SPA's upload queue (`features/knowledge/useUploadQueue.ts`) asks for links **100 files at a time**. The API (`routers/knowledge.py`):
   - checks the user is **KnowledgeAdmin or TenantAdmin**;
   - checks each file type and size (≤ 500 MB) and that the chosen sites belong to the tenant;
   - creates a `documents` record per file with status `uploading`;
   - returns a **write-only SAS link** valid for 30 minutes, pointing into the tenant's own container `t-<tenant>`.
2. **Upload straight to storage.** The browser uploads each file **directly to Blob Storage**, 6 at a time, retrying up to 3 times with backoff. The screen redraws at most every 250 ms, so thousands of files don't freeze the page.
3. **Report completion.** The browser calls **`/documents/{id}/complete`**. The API:
   - looks the document up **within the tenant**, so other tenants' IDs return 404;
   - checks the blob really exists (**409** if not);
   - sets the status to `queued`;
   - sends `{tenantId, documentId}` to the **`ingest` queue**.
   Calling it twice is harmless.
4. **The worker picks it up** (`ingestion/worker.py`). It receives up to 10 messages at a time, and **renews each message lock** for up to 30 minutes while it works.
5. **Parse** (`ingestion/parsers.py`):
   - **Text formats** (txt, md, csv, json, html, xml) are read directly. CSV becomes a Markdown table, so rows and columns survive.
   - **PDF, Office files and images** go to Document Intelligence **`prebuilt-layout`**, which returns **Markdown** with headings and tables, page by page.
   - An image with almost no text gets a warning on its document record.
6. **Chunk** (`ingestion/chunker.py`):
   - Split at **Markdown headings**, and keep the **heading path** ("Service guide > 5. E4 indoor fan motor fault") at the top of every chunk.
   - **Never split a table** mid-row. A long table is split by rows, with the header row **repeated** in each part.
   - Target about **700 tokens per chunk**, with about **80 tokens of overlap** when a long paragraph has to be cut, preferring to cut at sentence ends.
7. **Embed** the chunks with `text-embedding-3-large`, 64 per call. The text embedded is the heading path plus the chunk.
8. **Index** (`retrieval/azure_search.py`):
   - Chunk IDs are **deterministic** (`<documentId>-00001`, …).
   - The worker **deletes the document's old chunks first**, then uploads the new ones in batches of 500.
   - Every chunk carries `tenantId`, `documentId`, page, site tags and asset-type tags, so the search filter in Flow B can use them.
9. **Finish.** The status becomes `ready` with a chunk count, and the queue message is **completed**. On failure the status becomes `failed` and the message is retried; after 5 attempts the worker dead-letters it.
10. **The UI polls** the document list every 3 seconds and shows each status change.

**Document status lifecycle:**

```mermaid
stateDiagram-v2
    [*] --> uploading: upload link issued
    uploading --> queued: /complete (blob exists)
    queued --> parsing: worker picks it up
    parsing --> indexing: text extracted
    indexing --> ready: chunks in search
    parsing --> failed: unsupported or error
    indexing --> failed: error
    failed --> queued: retry or re-complete
    ready --> [*]
```

### 5.2 Choices in this flow

| Choice | Core concept | Why here |
|---|---|---|
| **Upload straight to Blob, not through the API** | *Valet key*: hand out a narrow, short-lived key instead of carrying the load yourself | 500 MB files and thousands of files never pass through the small, scale-to-zero API |
| **Links issued in batches of 100** | Fewer round trips | Bulk uploads of whole folders stay fast |
| **`/complete` checks the blob exists** | Trust, but verify what the client reports | A failed or skipped upload can't queue phantom work |
| **A queue between API and worker** | *Queue-based load leveling* and **peek-lock** | Bursts don't overload parsing, and a crashed worker's message simply comes back |
| **Idempotent ingestion** (deterministic IDs, delete then upsert) | **At-least-once** delivery means work can repeat, so repeating must be harmless | Retries and re-uploads never create duplicate chunks |
| **Layout model that outputs Markdown** | Keep structure (headings, tables) through parsing | Fault-code tables and numbered procedures are the most valuable content |
| **Heading-path prefix on every chunk** | *Contextual chunking*: a chunk saying "Measure 60–90 Ω" means nothing without "E4 indoor fan motor" | Better retrieval and better grading; the heading also becomes the citation context |
| **Tables kept whole, header repeated** | A table row without its header loses its meaning | "E4 \| fan motor fault" stays readable on its own |
| **About 700 tokens with 80 overlap** | Small enough to be specific, big enough to hold a whole procedure step with its context | Balances precision against completeness for manuals |
| **Status in Cosmos DB, polled by the UI** | Simple and robust; the status survives restarts | Push updates (SignalR or Web PubSub) can replace polling later without changing the pipeline |

---

## 6. Flow D: feedback

After an answer, the technician can mark it **helpful or not**, record the **outcome** (fixed, not fixed, escalated) and add a comment (`FeedbackBar.tsx`). The API stores it in Cosmos DB `feedback` (partition `/tenantId`), with the user ID and time (`routers/feedback.py`).

**Why.** This is the raw material for improving the system. "Not fixed" answers point at missing or poor documents; "escalated" answers show where the knowledge base has gaps. A supervisor review screen is planned.

---

## 7. Where the data lives

| Store | What | Key or partition | Written by |
|---|---|---|---|
| Cosmos DB `tenants` | One record per customer: name, plan, sites, safety notice, `entraTenantIds`, isolation, external search flag | `/id` | onboarding script |
| Cosmos DB `documents` | One record per uploaded file: status, tags, uploader, chunk count, error | `/tenantId` | API (create, queued), worker (parsing → ready) |
| Cosmos DB `feedback` | One record per feedback | `/tenantId` | API |
| Blob container `t-<tenant>` | The original files | container per tenant | browser, via SAS |
| AI Search `fm-knowledge` | Chunks: text, 3,072-number vector, `tenantId`, `documentId`, page, site and asset tags | `id` = `<documentId>-NNNNN` | worker |
| Service Bus `ingest` | `{tenantId, documentId}` jobs | — | API → worker |

Original files are kept, so documents can be **re-indexed** after a chunking or embedding change without re-uploading anything.

---

## 8. Security across the flows

| Threat | Defence | Where |
|---|---|---|
| Forged or wrong-audience token | Signature, audience, issuer, expiry and scope checks | `auth/entra.py` |
| User from a company that isn't a customer | `tid` must map to an onboarded tenant, otherwise 403 | `security.py` |
| Seeing another tenant's knowledge | `tenantId` filter on **every** search, from the token; chunk writes refuse a mismatched tenant | `retrieval/azure_search.py` |
| Opening another tenant's document by ID | Every Cosmos DB lookup is scoped to the caller's tenant partition; others get 404 | `storage/documents.py`, `routers/knowledge.py` |
| Uploading without permission | KnowledgeAdmin or TenantAdmin required; SAS links are write-only, one blob, 30 minutes | `routers/knowledge.py`, `storage/blobs.py` |
| Prompt injection from documents or questions | Inputs tagged and escaped; system prompts say tagged content is data | `crag/prompts.py` |
| Made-up repair steps | Answer only from strips; verify step removes unsupported steps; refuse when there's nothing to go on | `crag/graph.py` |
| Leaked keys | There are none: Entra identities everywhere (see [doc 11 §8](11-deployment-choices.md#8-identity-and-access-keyless-least-privilege)) | `deps.py` |

**Who can ask questions.** `/troubleshoot` and `/feedback` require a valid token from an onboarded tenant, but **no specific role**. To limit the app to named people inside a customer's company, their admin sets **Assignment required = Yes** on the Enterprise application, so only assigned users can sign in.

---

## 9. Local mode vs Azure mode

| | `APP_MODE=local` | `APP_MODE=azure` |
|---|---|---|
| Model | `FakeLLM` (rule-based, no network) | Azure OpenAI |
| Search | In-memory, seeded from `apps/api/seed/knowledge.json` | AI Search |
| Files | Temp folder; a dev-only PUT endpoint imitates SAS | Blob Storage + SAS |
| Queue | In-process background task | Service Bus + worker |
| Parsing | Text formats only | Document Intelligence |
| Sign-in | Mock user with all roles (`VITE_AUTH_MODE=mock`) | Entra ID |

**Why have both.** Front-end and pipeline work needs fast feedback and costs nothing offline. The *same* CRAG code then runs against real services, so the fakes only replace I/O, never logic. The tests (20 API tests, 15 web tests) run in local mode.

---

## 10. Known gaps and planned work

These are visible in the code today. They're design limits, not hidden bugs, but you should know about them before a pilot.

| Area | Today | Planned |
|---|---|---|
| External fallback | Wired into the graph, but the Azure build uses `NoExternalSearch` | Grounding with Bing via Foundry, or a curated manufacturer manual library |
| Content safety | No input screening yet | Azure AI Content Safety *Prompt Shields* on the question (TODO in `troubleshoot.py`) |
| History | Session ID created, but conversations aren't stored; the History page is a placeholder | Store sessions and answers (Phase 4) |
| Legacy formats (`.doc`, `.xls`, `.ppt`, `.rtf`, `.msg`, `.eml`) | Accepted at upload, then **fail** in the worker with "requires conversion" | A LibreOffice conversion step (Phase 3). Until then, save as `.docx` / `.xlsx` / `.pdf` |
| Confidence | Rule-based score | Calibrate against feedback outcomes |
| Tracing | Logs only; Application Insights wired but off | Spans per graph node with token counts (see doc 11 §15) |
| Duplicate messages | `message_id` is set for duplicate detection, but Service Bus **Basic** ignores it | Harmless today, because ingestion is idempotent; it becomes active on Standard |
| Tenant changes | Cached per API replica, so onboarding needs a restart | Cache expiry or an invalidation event |
| Admin page | Shows tenant info only | Users, sites and CRAG settings (Phases 1 and 5) |
| Retry limit | Worker dead-letters after **5** attempts; the queue's own limit is **10** | Align the two numbers |

---

## 11. Summary of choices

| Area | Choice | Core concept |
|---|---|---|
| App shape | SPA + stateless API | Bearer tokens; any replica serves any request |
| Code structure | Ports and adapters, one composition root | Swap fakes and Azure without touching logic |
| Processes | API and worker from one image | Separate scaling, no version drift |
| Tenancy | Pooled with an optional silo; tenant from the token | Isolation derived from a signed claim |
| Retrieval | Hybrid BM25 + vector, filtered by tenant, site and asset | Exact codes *and* fuzzy symptoms |
| RAG pattern | **Corrective RAG** in LangGraph | Grade retrieval, correct course, refuse rather than guess |
| Grading | Per passage, parallel, cheap model | Similar ≠ useful |
| Recovery | One query rewrite, then optional external search | Bridge symptom words to manual words; bounded cost |
| Generation input | Refined knowledge strips, not raw passages | Focus, cost and traceable facts |
| Generation output | JSON schema, temperature 0, safety first | Typed, repeatable, renderable answers |
| Hallucination guard | Verify each step; drop unsupported ones | Independent groundedness check |
| Streaming | SSE over POST + fetch | One-way progress, works with auth headers |
| Upload | Direct to Blob with write-only SAS, in batches | Valet key; the API never carries files |
| Ingestion | Queue + idempotent worker, layout parsing, contextual chunks | Load leveling, safe retries, structure kept |
| Feedback | Stored per tenant with outcome | Data to find knowledge gaps |
