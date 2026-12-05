# FacilityAssist: Corrective RAG for Enterprise Facility Management

A multi-tenant enterprise app that helps facility technicians resolve issues such as AC failures, chiller alarms, AHU faults, leaks and electrical trips. It returns **grounded, step-by-step resolution procedures** built from each organisation's own manuals, SOPs and work-order history. It uses **Corrective RAG (CRAG)** so that weak retrievals are caught and fixed before an answer reaches a technician.

---

## 1. Goals and non-goals

**Goals**
- A technician describes a symptom (plus asset and site) and gets ordered, safety-first steps with citations to source documents.
- Strict tenant isolation: one organisation can never see another's data.
- Corrective retrieval: the system grades its own retrieval, rewrites the query or falls back to other sources, and says how confident it is.
- Enterprise-ready: Entra ID SSO, RBAC, audit, observability, IaC and CI/CD.
- Mobile-friendly for field use, with a PWA and offline-tolerant UI later.

**Non-goals (v1)**
- Full CMMS / work-order management. We integrate with existing CMMS systems rather than replace them.
- Autonomous control of building systems (BMS writes).

---

## 2. High-level architecture

```
 ┌──────────────────────┐     MSAL (OIDC, multi-tenant)     ┌──────────────────────┐
 │  React SPA (Vite/TS) │ ────────────────────────────────▶ │  Microsoft Entra ID  │
 │  Fluent UI v9, PWA   │ ◀──────── access token ────────── └──────────────────────┘
 └─────────┬────────────┘
           │ HTTPS + Bearer (SSE for streaming)
 ┌─────────▼────────────┐   rate limit / quotas per tenant
 │ Azure API Management │
 └─────────┬────────────┘
 ┌─────────▼──────────────────────────────────────────────────────────────┐
 │  CRAG API (Python FastAPI + LangGraph) on Azure Container Apps          │
 │  - validates JWT, resolves tenant from `tid` → internal tenant record   │
 │  - CRAG graph: retrieve → grade → (refine | rewrite+re-search) → answer │
 └──┬─────────────┬──────────────┬──────────────┬──────────────┬──────────┘
    │             │              │              │              │
 Azure OpenAI  Azure AI       Cosmos DB      Blob Storage   AI Content Safety
 (gen, grader, Search         (tenants,      (raw manuals,  (prompt shields,
  embeddings)  (hybrid +      chats,         per-tenant     output filtering)
               semantic,      feedback,      containers)
               tenant filter) audit)
                    ▲
                    │ indexer / ingestion worker (Container Apps Job / Functions)
              AI Document Intelligence (PDF/scan layout → chunks → embeddings)

 Cross-cutting: Key Vault, Managed Identity, App Insights / Azure Monitor,
 Front Door + WAF, Bicep IaC, GitHub Actions
```

**Why a backend at all?** The front end must never hold Azure OpenAI or Search keys, and it must never be trusted to enforce tenant filters. All LLM and retrieval calls go through the API, which uses Managed Identity to reach Azure resources.

---

## 3. Corrective RAG flow

```
question + context (asset type, model, site, symptom)
        │
        ▼
 [1] Query understanding ── extracts asset/fault entities, safety-critical flags
        │
        ▼
 [2] Retrieve (AI Search hybrid: BM25 + vector + semantic ranker,
     filter: tenantId eq <tid> AND (siteId in user sites OR global))
        │
        ▼
 [3] Grade each chunk with an LLM relevance grader → CORRECT / AMBIGUOUS / INCORRECT
        │
   ┌────┼──────────────────────────────┐
   │    │                              │
 CORRECT  AMBIGUOUS                 INCORRECT
   │    │                              │
   │    ├─▶ refine + supplement ◀──────┤
   │    │                              │
   ▼    ▼                              ▼
 [4a] Knowledge refinement      [4b] Query rewrite → re-retrieve (tenant KB)
      (decompose → filter strips      → still weak? → external fallback:
       → recompose)                     OEM manual library / Grounding with Bing
                                        (tenant-configurable, off by default)
        │                              │
        └──────────────┬───────────────┘
                       ▼
 [5] Generate structured answer (JSON schema): safety warnings, prerequisites/tools,
     ordered steps, verification, escalation criteria, citations
                       ▼
 [6] Groundedness / hallucination check → if it fails, regenerate or answer
     "insufficient information, escalate"
                       ▼
 Stream to UI with a CRAG trace (which path was taken + confidence)
```

The UI shows **which path was taken**: "Answered from your organisation's documents", "Supplemented with external sources", or "Low confidence, escalate". This is a key trust feature for technicians.

---

## 4. Multi-tenancy model

| Concern | Approach |
|---|---|
| Identity | One multi-tenant Entra app registration (`signInAudience: AzureADMultipleOrgs`). Each customer org grants admin consent during onboarding. |
| Tenant resolution | The API reads `tid` from the validated token and maps it to an internal `Tenant` record in Cosmos DB. Tenants that are not onboarded are rejected. The client never sends a trusted tenant ID. |
| Authorisation | App roles: `Technician`, `Supervisor`, `KnowledgeAdmin`, `TenantAdmin`. Optional site scoping per user. |
| Search isolation | **Default (pooled):** a shared index with a filterable `tenantId` field, filter injected server-side. **Premium (siloed):** index per tenant for large or regulated customers. Abstracted behind a `KnowledgeStore` interface. |
| Data at rest | Cosmos DB with partition key `/tenantId`. Blob container per tenant. CMK optional for premium. |
| Config | Per-tenant settings: external fallback on/off, model deployment tier, branding, safety policy text, CMMS connector. |
| Noisy neighbours | APIM products/subscriptions with per-tenant rate limits and token quotas. Usage metering for billing. |
| Observability | `tenantId` on every log, trace and metric dimension (never PII in prompts logs by default). |

---

## 5. Front end (this repo, `apps/web`)

**Stack:** React 18, TypeScript (strict), Vite, Fluent UI v9 (matches Microsoft enterprise look and accessibility), MSAL React, TanStack Query, React Router, Vitest + Testing Library, Playwright (E2E, later), ESLint + Prettier.

**Feature areas**
1. **Troubleshoot** (core): an asset/site/symptom form plus a chat. Streams CRAG stages ("Searching manuals → Checking relevance → Refining → Writing steps"). Renders a structured resolution: safety banner (LOTO, PPE), tools, a step checklist, verification, escalation, and citation cards that open the source doc page.
2. **History**: past sessions, resume, and "did this fix it?" outcomes.
3. **Feedback loop**: thumbs up/down per answer and per step, plus "fixed / not fixed / escalated". This feeds evaluation and re-ranking.
4. **Knowledge base admin** (`KnowledgeAdmin`): upload manuals and SOPs, track ingestion status, tag by asset type, site and OEM, retire documents.
5. **Tenant admin** (`TenantAdmin`): users and roles, sites, settings (external fallback, safety text).
6. **Platform cross-cutting**: auth guard, role guard, tenant context, error boundary, telemetry (App Insights JS SDK), i18n-ready, dark mode, PWA.

**Folder structure**
```
apps/web/src
  app/            providers, router, layout shell
  auth/           MSAL config, guards, token acquisition, mock auth for local dev
  tenancy/        TenantContext (tenant profile from /api/me)
  api/            typed client, SSE stream reader, DTO types, mock server
  features/
    troubleshoot/ chat, resolution view, citation cards, CRAG trace
    history/
    knowledge/    (admin)
    admin/        (tenant admin)
  components/     shared UI
  config/         env parsing
```

---

## 5a. Bulk document ingestion (thousands of files, all formats)

Admins (`KnowledgeAdmin` / `TenantAdmin`) upload manuals, SOPs, spreadsheets, decks, photos and scans: thousands of files per tenant, in folders.

**Upload path (front end, built in `features/knowledge`)**
1. Admin drops files or whole folders. The browser validates type and size (500 MB per file, no limit on count).
2. The SPA calls `POST /api/knowledge/upload-batches` with metadata for up to 100 files at a time. The API creates `Document` records in Cosmos DB (`status=uploading`) and returns a **short-lived, write-only user-delegation SAS** per file, scoped to the tenant's container (`tenants/{tenantId}/raw/{documentId}/{fileName}`).
3. The browser uploads **directly to Blob Storage**, so file bytes never pass through the API. Up to 6 uploads run at once, with retries and exponential backoff. The UI re-renders at most every 250 ms and shows only active and failed rows, so thousands of files stay smooth.
4. `POST /api/knowledge/documents/{id}/complete` marks the upload complete. A Blob `BlobCreated` Event Grid event is the backup trigger.

**Processing pipeline (server, Phase 3)**
```
Blob (raw) → Event Grid → Service Bus queue → Container Apps Job workers (KEDA autoscale on queue depth)
   → malware scan (Defender for Storage) → type router:
       PDF / DOCX / PPTX / XLSX / HTML / images → Azure AI Document Intelligence (Layout model:
           text, tables, figures, reading order, OCR for scans and photos)
       XLSX / CSV  → table-aware chunking (each row/section kept with its header)
       PPTX        → per-slide chunks (slide text + notes)
       Images      → OCR + GPT-4o vision caption (nameplates, wiring diagrams, fault-code labels)
       MSG / EML   → body + attachments, recursively re-queued
   → semantic chunking (heading-aware, ~500–800 tokens, overlap) + metadata
     (tenantId, siteIds, assetTypes, OEM/model, docType, page, sourceUri)
   → embeddings (text-embedding-3-large, batched) → Azure AI Search push API
   → Document status: queued → parsing → indexing → ready | failed(reason)
```
- **Scale:** queue-based with idempotent workers keyed by `documentId` and a content hash for dedupe. A poison queue catches failures. Per-tenant concurrency caps protect Document Intelligence and Azure OpenAI quotas.
- **Re-indexing:** a document version replaces old chunks atomically (delete by `documentId` filter, then push).
- **Deletion and retention:** soft delete, then purge of chunks and blobs. Audited.
- **Status to UI:** polling now, **Azure Web PubSub / SignalR** push later.
- **Alternative considered:** AI Search *indexers + skillsets* (integrated vectorisation). That means less code, but less control over per-tenant routing, Excel/vision handling and retries. Worth revisiting for a simple pooled tier.

---

**API contract (FE ↔ API), first draft**
- `GET  /api/me` returns user, roles, tenant profile and sites
- `POST /api/troubleshoot` with `{question, sessionId?, siteId?, assetType?, assetModel?}` returns an SSE stream of events (`session` first, carrying the session id):
  - `stage` with a `{stage, detail}` payload. `stage` is one of `retrieving | grading | refining | rewriting | external_search | generating | verifying`.
  - `token` with `{text}`
  - `final` with a `ResolutionAnswer` (structured steps, citations, `cragPath`, confidence)
  - `error`
- `POST /api/feedback`
- `POST /api/knowledge/upload-batches` returns per-file SAS upload targets (admin)
- `POST /api/knowledge/documents/{id}/complete` (admin)
- `GET  /api/knowledge/documents?search=&continuationToken=` returns a paged list with ingestion status (admin)

---

## 6. Delivery phases

| Phase | Scope | Exit criteria |
|---|---|---|
| **0. Initiation** | Plan, repo, FE scaffold, mock auth and mock streaming API, core Troubleshoot UI shell | `npm run dev` shows a working troubleshoot flow against mocks; build and tests pass |
| **1. Identity and tenancy** | Entra multi-tenant app registration, MSAL login, app roles, `/api/me`, tenant onboarding flow | Two test tenants log in and see only their own profile |
| **2. CRAG API MVP** | FastAPI and LangGraph CRAG graph, Azure OpenAI and AI Search, SSE, structured output, groundedness check | Answers with citations on a seed corpus; trace shows the correct path |
| **3. Ingestion** | SAS upload API, Event Grid → Service Bus → Container Apps Job workers, Document Intelligence + vision for PDF/Office/images, table-aware Excel chunking, embeddings, push to AI Search, status tracking | 5,000 mixed files (PDF, XLSX, PPTX, JPG) ingest without manual retries; each is searchable within minutes, tenant-scoped |
| **4. Feedback and history** | Cosmos persistence, history UI, feedback capture, analytics | Outcomes visible per tenant |
| **5. Evaluation and safety** | Golden Q&A sets per asset class, Azure AI Foundry evaluations (groundedness, relevance), Content Safety, red-teaming | Quality gates run in CI |
| **6. Platform hardening** | Bicep IaC, APIM, Front Door/WAF, private endpoints, Key Vault, App Insights dashboards, load tests, a11y audit | Production readiness review passed |
| **7. Field features** | PWA/offline cache of procedures, photo of nameplate → model detection (vision), CMMS integration (ServiceNow / Maximo / SAP PM) | Pilot with a real tenant |

**Status (December 2026).**

| Phase | Where it stands |
|---|---|
| 0–2 | ✅ Done and deployed (free-tier Azure, deploy on push to `main`) |
| 3 | ✅ Mostly done: direct SAS upload, Service Bus worker, Document Intelligence, table-aware chunking, **PDF page images**. 🔜 Event Grid trigger, vision captions at ingestion, legacy format conversion |
| 4 | ✅ Conversations stored in Cosmos (30-day TTL) with multi-turn memory and session reload; feedback captured. 🔜 History list page, analytics |
| 5 | ✅ Content Safety (Prompt Shields, text and image moderation, fail closed). ✅ Golden-set evaluation (15 questions) with Foundry judges, RAGAS and plain-code CRAG checks, plus a CI workflow ([architecture/14](architecture/14-evaluation.md)); first runs: 0.80 pass rate. 🔜 Fix its findings, per-asset-class golden sets, safety evaluators and red-teaming |
| 6 | 🟡 Bicep for the multimodal resources, OpenTelemetry spans per graph node, per-user rate limits. 🔜 APIM, Front Door/WAF, private endpoints |
| 7 | 🟡 Pulled forward: **photo → nameplate/fault-code reading**, **voice in and out**, page images beside citations, opt-in AI illustrations. 🔜 PWA/offline, CMMS |

Details: [architecture/13](architecture/13-multimodal-and-conversation.md).

---

## 7. Azure resources (per environment: dev / test / prod)

Entra ID app registrations (SPA + API), Static Web Apps *or* Storage + Front Door (SPA hosting), API Management, Container Apps (API + ingestion jobs), Azure OpenAI (e.g. `gpt-4.1` for generation and vision, `gpt-4.1-mini` for grading/rewriting/condensing, `text-embedding-3-large`, optional `gpt-image-1`), Azure AI Speech, Azure AI Search (Standard tier, semantic ranker), AI Document Intelligence, Cosmos DB (NoSQL), Blob Storage, Key Vault, AI Content Safety, Application Insights + Log Analytics, Container Registry.

Model and deployment names stay configurable per environment and per tenant tier. Confirm regional model availability before provisioning.

---

## 8. Key risks

- **Unsafe procedures.** Electrical and refrigerant work is hazardous. Mitigations: mandatory safety block, a "requires certified technician" flag, refusing to invent steps when grounding is weak, and a human escalation path. Spoken answers are read from the verified answer only, and generated images are opt-in, labelled and never produced for certified-only work.
- **Misheard or misread inputs.** A wrong model number or fault code from speech or a photo leads to the wrong procedure. Mitigations: a phrase list for speech, the transcript shown for checking before sending, the photo observation and "Understood as …" shown with every answer, and photo-inferred asset types never used as search filters.
- **Personal data in photos and audio.** Mitigations: EXIF/GPS stripped on upload, audio never stored, chat data deleted after 30 days.
- **Cross-tenant leakage.** Mitigations: server-side filters only, automated isolation tests in CI, and the siloed option.
- **Poor source quality** (scanned manuals). Mitigations: Document Intelligence layout model, OCR quality scoring and admin warnings.
- **Cost.** Mitigations: a small model for grading and rewriting, caching, per-tenant quotas.

## 9. Open decisions

1. ~~Backend language~~ **Decided: Python.** FastAPI (async, SSE via `sse-starlette`), LangGraph for the CRAG graph, `openai` SDK against Azure OpenAI with `azure-identity` (Managed Identity, no keys), `azure-search-documents`, `azure-cosmos`, `azure-storage-blob` (user-delegation SAS), `azure-ai-documentintelligence`, `azure-servicebus`, Pydantic v2 schemas (the source of truth for the DTOs in `apps/web/src/api/types.ts`), `uv` for packaging, `pytest` for tests, OpenTelemetry → Azure Monitor. API and ingestion workers share one `apps/api` package with two entry points (`api` and `worker`).
2. External fallback source: Grounding with Bing (via AI Foundry Agent Service) vs a curated OEM manual library vs none.
3. SPA hosting: Azure Static Web Apps vs Storage + Front Door.
4. CMMS to integrate first.
