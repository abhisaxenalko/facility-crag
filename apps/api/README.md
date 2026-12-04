# FacilityAssist API (Python)

FastAPI + LangGraph Corrective RAG API, plus the document ingestion worker. Same package, two entry points. Takes text, voice and photos; returns text, page images and speech, over a multi-turn conversation (see [docs/architecture/13](../../docs/architecture/13-multimodal-and-conversation.md)).

```
src/facility_api/
  main.py            FastAPI app (CORS, correlation IDs, routers)
  security.py        bearer auth → Principal → Tenant (from token `tid`) → RBAC + rate-limit dependencies
  assistant.py       per-turn helpers: conversation ownership, photo loading and sanitising, page-image URLs, illustrations
  ratelimit.py       per-user token bucket
  deps.py            composition root: local (offline) vs azure implementations
  auth/              Entra ID multi-tenant token validation
  tenancy/           tenant repository + request context
  crag/              LangGraph CRAG graph (perceive, condense, retrieve … verify), prompts, structured-output models
  routers/           me, troubleshoot (SSE), chat (photo uploads, conversations), speech, feedback, knowledge
  retrieval/         KnowledgeStore: Azure AI Search (hybrid + semantic) | in-memory
  llm/               Azure OpenAI chat + vision, gpt-image-1 (Entra auth, no keys) | deterministic fakes
  speech/            Azure AI Speech REST (fast transcription, neural TTS), spoken-script builder | fake
  safety/            Azure AI Content Safety REST (Prompt Shields, text and image moderation) | fake
  imaging/           photo sanitising (EXIF strip, re-encode), PDF page rendering (pypdfium2)
  storage/           Cosmos repositories (incl. conversations), Blob user-delegation SAS
  ingestion/         parsers (Document Intelligence), page rendering, chunker, pipeline, Service Bus queue, worker
```

## Run locally (no Azure needed)

```powershell
uv sync
uv run facility-api            # http://localhost:8000/api/docs
uv run pytest
```

`APP_MODE=local` (the default) uses in-memory stores seeded from `seed/knowledge.json`, a deterministic fake LLM (it "reads" a Northwind NC-SP24 nameplate showing E4 from any photo), fake speech (a canned transcript and a chime), a regex jailbreak check, local disk for uploads, and accepts the web app's `mock-token`. Point the web app at it by setting `VITE_API_MODE=http` in `apps/web/.env.local`.

## Run against Azure

Copy `.env.example` to `.env`, set `APP_MODE=azure` and fill in the endpoints, then `az login`. `DefaultAzureCredential` uses your login locally and Managed Identity in Azure. Required RBAC for the identity:

| Resource | Role |
|---|---|
| Azure OpenAI | Cognitive Services OpenAI User |
| AI Speech + Content Safety (`SPEECH_ENDPOINT`, `CONTENT_SAFETY_ENDPOINT`; custom-subdomain URL) | Cognitive Services User |
| AI Search | Search Index Data Contributor |
| Storage | Storage Blob Data Contributor (+ Storage Blob Delegator for SAS). The worker needs Contributor too, to write page images |
| Cosmos DB | Cosmos DB Built-in Data Contributor (data-plane RBAC); containers `tenants`, `documents`, `feedback`, `conversations` (TTL on) |
| Document Intelligence | Cognitive Services User |
| Service Bus | Azure Service Bus Data Sender (API) / Data Receiver (worker) |

Content Safety fails closed: without a reachable `CONTENT_SAFETY_ENDPOINT`, every question is refused.

To build a sample PDF for page images: `uv run python scripts/make_sample_pdf.py ../../samples/knowledge-base/northwind-nc-sp-split-ac-service-guide.md`.

## Quality gates

```powershell
uv run ruff check src tests
uv run ruff format --check src tests
uv run mypy src
uv run pytest
```
