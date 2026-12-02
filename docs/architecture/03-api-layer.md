# 03 · API layer (`apps/api`)

Python 3.12 · FastAPI · sse-starlette · Pydantic v2 · uv. One package, two entry points: `facility-api` (HTTP) and `facility-worker` (ingestion).

| Status | Capability |
|---|---|
| ✅ | App factory, CORS, correlation-ID middleware, health check |
| ✅ | Auth, tenant and RBAC dependencies |
| ✅ | `me`, `troubleshoot` (SSE), `feedback` and `knowledge` routers, plus a dev blob endpoint in local mode |
| ✅ | Composition root that swaps local and Azure adapters by `APP_MODE` |
| ✅ | OpenTelemetry to Azure Monitor when a connection string is set |
| 🔜 | Content Safety Prompt Shields, session/history persistence, rate-limit headers (APIM), platform-admin routes |

---

## 1. Request pipeline

```mermaid
flowchart TD
    in["HTTPS request<br/>(via APIM in Azure)"] --> cors["CORSMiddleware<br/>allowed origins from settings"]
    cors --> corr["correlation middleware<br/>x-correlation-id: take or create,<br/>echo on response"]
    corr --> route["Router match /api/..."]
    route --> body["Pydantic validation<br/>camelCase JSON → snake_case models<br/>(422 on error)"]
    body --> auth["get_context<br/>token → Principal → Tenant"]
    auth --> rbac["require_roles (where declared)"]
    rbac --> h["Handler"]
    h --> svc["Container services<br/>(crag, store, documents, blobs, queue, feedback)"]
    h --> out["Response model<br/>serialised by alias (camelCase),<br/>internal fields excluded"]
```

## 2. Endpoints

| Method and path | Roles | Request | Response | Notes |
|---|---|---|---|---|
| `GET /api/me` | any | – | `MeResponse` | Tenant profile (public fields only) and sites |
| `POST /api/troubleshoot` | any | `TroubleshootRequest` | `text/event-stream` | See §3 |
| `POST /api/feedback` | any | `FeedbackRequest` | 204 | Stored with tenantId and userId |
| `POST /api/knowledge/upload-batches` | KnowledgeAdmin, TenantAdmin | `CreateUploadBatchRequest` (≤100 files) | `UploadTarget[]` | Creates document records and SAS URLs |
| `POST /api/knowledge/documents/{id}/complete` | KnowledgeAdmin, TenantAdmin | – | 202 | Verifies the blob exists, then enqueues ingestion. Idempotent |
| `GET /api/knowledge/documents` | KnowledgeAdmin, TenantAdmin | `search`, `continuationToken` | `Paged<KnowledgeDocument>` | Single-partition query |
| `PUT /api/_dev/blobs/{container}/{path}` | – | raw bytes | 201 | **Local mode only.** Stands in for the Blob SAS PUT |
| `GET /healthz` | – | – | `{status: ok}` | Liveness |
| `GET /api/docs` | – | – | Swagger UI | Local mode only |

## 3. Troubleshoot streaming (SSE)

```mermaid
sequenceDiagram
    autonumber
    participant C as Client (fetch stream)
    participant R as troubleshoot router
    participant Q as asyncio.Queue
    participant T as Background task
    participant G as CragPipeline.run

    C->>R: POST /api/troubleshoot
    R->>R: auth + tenant (before the stream opens, so 401/403 are plain HTTP errors)
    R-->>C: 200 text/event-stream
    R-->>C: data: {type: session, sessionId}
    R->>T: create_task(run)
    T->>G: run(tenant, request, emit)
    loop each pipeline stage
        G->>Q: emit → {type: stage, stage, detail}
        Q-->>R: dequeue
        R-->>C: data: {type: stage ...}
    end
    alt success
        G-->>T: ResolutionAnswer
        T->>Q: {type: final, answer}
    else exception
        T->>Q: {type: error, message with correlation ID}
    end
    T->>Q: None (sentinel)
    R-->>C: last event, close stream
    Note over R,T: If the client disconnects, the generator's finally block cancels the task
    Note over R,C: ping comment every 15 s keeps proxies from timing out
```

Design choices:

- **Queue + background task.** The graph emits stages from inside nodes. The router turns them into SSE frames. This keeps the CRAG code free of HTTP concerns.
- **Errors inside the stream** become an `error` event with a correlation reference. Internal details go to the logs only.
- **Cancellation.** Closing the tab cancels the LLM calls in flight, so no tokens are wasted.

## 4. Ports and adapters (composition root)

`deps.build_container(settings)` builds every dependency once at startup. Handlers depend on **protocols**, never on Azure SDKs directly.

```mermaid
flowchart LR
    subgraph Ports["Ports (Protocols)"]
        P1["TokenValidator"]
        P2["TenantRepository"]
        P3["LLM / Embedder"]
        P4["KnowledgeStore"]
        P5["ExternalSearch"]
        P6["DocumentRepository"]
        P7["FeedbackRepository"]
        P8["BlobGateway"]
        P9["IngestQueue"]
        P10["Parser"]
    end
    subgraph Local["APP_MODE=local"]
        L2["InMemoryTenantRepository<br/>(Contoso, Fabrikam)"]
        L3["FakeLLM / FakeEmbedder"]
        L4["InMemoryKnowledgeStore<br/>(seed/knowledge.json)"]
        L5["FakeExternalSearch"]
        L6["InMemoryDocumentRepository"]
        L7["InMemoryFeedbackRepository"]
        L8["LocalBlobGateway (temp dir)"]
        L9["InProcessIngestQueue"]
        L10["LocalParser (text formats)"]
    end
    subgraph Azure["APP_MODE=azure (DefaultAzureCredential)"]
        A2["CosmosTenantRepository"]
        A3["AzureOpenAILLM / Embedder"]
        A4["AzureSearchKnowledgeStore"]
        A5["NoExternalSearch (🔜 Bing grounding)"]
        A6["CosmosDocumentRepository"]
        A7["CosmosFeedbackRepository"]
        A8["AzureBlobGateway (user-delegation SAS)"]
        A9["ServiceBusIngestQueue"]
        A10["DocumentIntelligenceParser"]
    end
    P2 --- L2 & A2
    P3 --- L3 & A3
    P4 --- L4 & A4
    P5 --- L5 & A5
    P6 --- L6 & A6
    P7 --- L7 & A7
    P8 --- L8 & A8
    P9 --- L9 & A9
    P10 --- L10 & A10
```

## 5. Contract between the API and the SPA

- `schemas.py` is the **source of truth**. `ApiModel` uses a camelCase alias generator and `serialize_by_alias`.
- Internal fields (`Tenant.entraTenantIds`, `KnowledgeDocument.tenantId`, `blobPath`, `uploadedBy`) are excluded from responses, and tests assert this.
- `apps/web/src/api/types.ts` mirrors these models by hand today. 🔜 Generate it from `/api/openapi.json` in CI (for example with `openapi-typescript`) to stop drift.

## 6. Error model

| Situation | Status | Body |
|---|---|---|
| Missing or invalid token | 401 + `WWW-Authenticate: Bearer` | `{detail}` |
| Tenant not onboarded, or missing role | 403 | `{detail}` |
| Validation (Pydantic) | 422 | FastAPI validation errors |
| Bad upload batch (type, size, unknown site, >100 files) | 400 | `{detail}` |
| Document not in caller's tenant | 404 | `{detail}` |
| Complete called before the blob exists | 409 | `{detail}` |
| Failure inside the CRAG stream | 200 stream → `error` event | `{type: error, message: "... Reference: <correlationId>"}` |

Every response carries `x-correlation-id`, which links SPA errors, API logs and traces.

## 7. Configuration

All settings are `pydantic-settings` fields in `config.py`, read from environment variables or `.env` (see `.env.example`). CRAG tuning knobs:

| Setting | Default | Effect |
|---|---|---|
| `RETRIEVE_TOP_K` | 8 | Passages retrieved per search |
| `MIN_RELEVANT_DOCS` | 2 | Relevant passages needed for the `correct` verdict |
| `MAX_QUERY_REWRITES` | 1 | Rewrite loops before fallback |
| `UPLOAD_SAS_MINUTES` | 30 | Upload URL lifetime |
| `MAX_UPLOAD_BYTES` / `MAX_UPLOAD_BATCH` | 500 MB / 100 | Upload limits |
