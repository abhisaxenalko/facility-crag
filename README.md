# FacilityAssist: Corrective RAG for Facility Management

A multi-tenant enterprise app that gives facility technicians grounded, step-by-step fixes for issues such as AC failures, built on Azure OpenAI and Azure AI Search with Corrective RAG.

- Plan: [docs/PLAN.md](docs/PLAN.md)
- Architecture, one doc per layer with diagrams: [docs/architecture](docs/architecture/README.md)
- Deploying to Azure, step by step for someone new to Azure: [docs/architecture/09-deploy-to-azure.md](docs/architecture/09-deploy-to-azure.md), or nearly free on your laptop with Azure free tiers: [10-free-tier-azure.md](docs/architecture/10-free-tier-azure.md)
- Why each deployment choice was made, and the concept behind it: [11-deployment-choices.md](docs/architecture/11-deployment-choices.md)
- How the whole RAG app works end to end, with the architecture and workflow choices: [12-rag-architecture-and-flow.md](docs/architecture/12-rag-architecture-and-flow.md)
- Front end: [apps/web](apps/web) (React, TypeScript, Vite, Fluent UI, MSAL)
- API and ingestion workers: `apps/api` (Phase 2, Python: FastAPI + LangGraph)

## Quick start (front end, mock mode, no Azure needed)

```powershell
cd apps/web
npm install
copy .env.example .env.local
npm run dev
```

Mock mode (`VITE_AUTH_MODE=mock`, `VITE_API_MODE=mock`) fakes sign-in and streams simulated CRAG responses, so you can build the UI before Azure is provisioned.

## Quick start (API, local mode, no Azure needed)

```powershell
cd apps/api
uv sync
uv run facility-api
```

Then set `VITE_API_MODE=http` in `apps/web/.env.local` and restart `npm run dev`. The web app now talks to the real Python API, which runs the full CRAG pipeline with a fake LLM and in-memory stores. See [apps/api/README.md](apps/api/README.md).
