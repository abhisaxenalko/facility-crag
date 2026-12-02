# FacilityAssist API (Python)

FastAPI + LangGraph Corrective RAG API, plus the document ingestion worker. Same package, two entry points.

```
src/facility_api/
  main.py            FastAPI app (CORS, correlation IDs, routers)
  security.py        bearer auth → Principal → Tenant (from token `tid`) → RBAC dependencies
  deps.py            composition root: local (offline) vs azure implementations
  auth/              Entra ID multi-tenant token validation
  tenancy/           tenant repository + request context
  crag/              LangGraph CRAG graph, prompts, structured-output models
  retrieval/         KnowledgeStore: Azure AI Search (hybrid + semantic) | in-memory
  llm/               Azure OpenAI (Entra auth, no keys) | deterministic fake
  storage/           Cosmos repositories, Blob user-delegation SAS
  ingestion/         parsers (Document Intelligence), chunker, pipeline, Service Bus queue, worker
```

## Run locally (no Azure needed)

```powershell
uv sync
uv run facility-api            # http://localhost:8000/api/docs
uv run pytest
```

`APP_MODE=local` (the default) uses in-memory stores seeded from `seed/knowledge.json`, a deterministic fake LLM, local disk for uploads, and accepts the web app's `mock-token`. Point the web app at it by setting `VITE_API_MODE=http` in `apps/web/.env.local`.

## Run against Azure

Copy `.env.example` to `.env`, set `APP_MODE=azure` and fill in the endpoints, then `az login`. `DefaultAzureCredential` uses your login locally and Managed Identity in Azure. Required RBAC for the identity:

| Resource | Role |
|---|---|
| Azure OpenAI | Cognitive Services OpenAI User |
| AI Search | Search Index Data Contributor |
| Storage | Storage Blob Data Contributor (+ Storage Blob Delegator for SAS) |
| Cosmos DB | Cosmos DB Built-in Data Contributor (data-plane RBAC) |
| Document Intelligence | Cognitive Services User |
| Service Bus | Azure Service Bus Data Sender (API) / Data Receiver (worker) |

## Quality gates

```powershell
uv run ruff check src tests
uv run ruff format --check src tests
uv run mypy src
uv run pytest
```
