# FacilityAssist architecture

FacilityAssist is a multi-tenant Corrective RAG (CRAG) application. It gives facility technicians grounded, step-by-step procedures for equipment faults such as an AC that is not cooling, a chiller alarm or an AHU fan failure. Answers come from each organisation's own manuals, SOPs, spreadsheets, decks and photos.

This folder documents the system **one layer per file**. Each file explains how its steps are handled, with diagrams, and marks what is **✅ implemented** and what is **🔜 planned**.

| # | Layer | What it covers |
|---|---|---|
| 01 | [Front end](01-frontend.md) | React SPA, provider stack, troubleshoot streaming, bulk upload queue, screen sketches |
| 02 | [Identity and tenancy](02-identity-and-tenancy.md) | Entra ID multi-tenant sign-in, token validation, tenant resolution, RBAC, isolation |
| 03 | [API layer](03-api-layer.md) | FastAPI request pipeline, endpoints, SSE protocol, errors, ports and adapters |
| 04 | [CRAG pipeline](04-crag-pipeline.md) | LangGraph state machine, grading, rewrite and fallback, generation, verification |
| 05 | [Retrieval and knowledge store](05-retrieval.md) | Hybrid and semantic search, security filters, pooled vs siloed indexes |
| 06 | [Ingestion pipeline](06-ingestion.md) | Direct-to-Blob uploads, queueing, parsing all file types, chunking, indexing |
| 07 | [Data and storage](07-data-and-storage.md) | Cosmos DB containers, Blob layout, search index schema, retention |
| 08 | [Azure infrastructure and operations](08-infrastructure-and-operations.md) | Deployment topology, networking, Managed Identity RBAC, CI/CD, observability |
| 09 | [**Deploying to Azure (step-by-step guide)**](09-deploy-to-azure.md) | For a lead new to Azure: every resource, role assignment, app registration and setting, with commands, checks and troubleshooting |
| 10 | [Free-tier Azure setup](10-free-tier-azure.md) | Near-zero-cost variant: Azure AI and data services on free tiers, with the app either on your laptop (`az login`) or hosted on scale-to-zero Container Apps and a Free Static Web App |
| 11 | [Deployment choices explained](11-deployment-choices.md) | The *why* behind each deployment step: the choice, the core concept, why it fits, and when to choose differently |
| 12 | [**How the RAG app works: architecture, flow and choices**](12-rag-architecture-and-flow.md) | The whole application end to end: sign-in, the CRAG question flow node by node, upload and ingestion, feedback, data, security, and the reason behind each design choice |
| 13 | [**Multimodal and conversational turns**](13-multimodal-and-conversation.md) | Voice in/out (Azure AI Speech), photo input (vision → structured observation), page images and AI illustrations, conversation memory, Content Safety, and why each is built that way |

The product plan, phases and risks are in [../PLAN.md](../PLAN.md).

---

## System context

```mermaid
flowchart LR
    tech(["Technician<br/>(mobile / desktop)"])
    kadmin(["Knowledge admin"])
    tadmin(["Tenant admin"])

    subgraph FA["FacilityAssist"]
        spa["React SPA"]
        api["CRAG API<br/>(FastAPI + LangGraph)"]
        worker["Ingestion worker"]
    end

    entra[["Microsoft Entra ID<br/>(customer tenants)"]]
    aoai[["Azure OpenAI"]]
    search[["Azure AI Search"]]
    docint[["Document Intelligence"]]
    data[["Cosmos DB + Blob Storage"]]
    ext[["External sources<br/>(optional, per tenant)"]]
    cmms[["CMMS<br/>(ServiceNow / Maximo, planned)"]]

    tech -->|"describe fault, follow steps"| spa
    kadmin -->|"upload manuals, SOPs, photos"| spa
    tadmin -->|"sites, roles, settings"| spa
    spa -->|"sign in"| entra
    spa -->|"HTTPS + bearer token, SSE"| api
    spa -->|"direct upload with SAS"| data
    api --> aoai
    api --> search
    api --> data
    api -.->|"fallback"| ext
    worker --> docint
    worker --> aoai
    worker --> search
    worker --> data
    api -.-> cmms
```

## Layered view

```mermaid
flowchart TB
    subgraph L1["01 Presentation (apps/web)"]
        ui["Pages: Troubleshoot, Knowledge, History, Admin"]
        hooks["Hooks: useTroubleshoot, useUploadQueue"]
        client["Typed API client + SSE reader"]
    end
    subgraph L2["02 Identity and tenancy"]
        msal["MSAL (SPA)"]
        validator["TokenValidator (API)"]
        tenants["TenantRepository → RequestContext"]
    end
    subgraph L3["03 API (apps/api)"]
        routers["Routers: me, troubleshoot, feedback, knowledge"]
        security["security.py: auth + RBAC dependencies"]
        deps["deps.py: composition root"]
    end
    subgraph L4["04 CRAG pipeline"]
        cragGraph["LangGraph: retrieve → grade → refine/rewrite/external → generate → verify"]
    end
    subgraph L5["05 Retrieval"]
        store["KnowledgeStore port"]
    end
    subgraph L6["06 Ingestion"]
        pipeline["parse → chunk → embed → index"]
    end
    subgraph L7["07 Data"]
        cosmos[("Cosmos DB")]
        blob[("Blob Storage")]
        idx[("AI Search index")]
    end

    ui --> hooks --> client
    client --> msal
    client --> routers
    routers --> security --> validator --> tenants
    routers --> cragGraph
    cragGraph --> store --> idx
    routers --> pipeline
    pipeline --> store
    pipeline --> blob
    routers --> cosmos
    tenants --> cosmos
```

## One request end to end (troubleshoot)

```mermaid
sequenceDiagram
    autonumber
    actor T as Technician
    participant SPA as React SPA
    participant E as Entra ID
    participant API as CRAG API
    participant G as CRAG graph
    participant S as AI Search
    participant L as Azure OpenAI

    T->>SPA: Describe issue (site, asset, symptom)
    SPA->>E: acquireTokenSilent(api scope)
    E-->>SPA: access token (tid, oid, roles)
    SPA->>API: POST /api/troubleshoot (Bearer)
    API->>API: validate token, resolve tenant from tid
    API-->>SPA: SSE session
    API->>G: run(tenant, request)
    G->>S: hybrid search with tenantId filter
    G-->>SPA: SSE stage retrieving
    G->>L: grade each passage (grader model)
    G-->>SPA: SSE stage grading (n of m relevant)
    G->>L: refine, generate, verify
    G-->>SPA: SSE stages refining, generating, verifying
    API-->>SPA: SSE final (structured ResolutionAnswer)
    SPA-->>T: Safety block, step checklist, citations, confidence
```

## Repository map

```
facility-crag/
├── apps/
│   ├── web/                     React + TypeScript SPA          → 01, 02
│   │   └── src/{app,auth,tenancy,api,features/*}
│   └── api/                     Python FastAPI + LangGraph      → 02–07
│       └── src/facility_api/{auth,tenancy,routers,crag,retrieval,llm,storage,ingestion}
├── infra/                       search index definition, tenant onboarding script
└── docs/
    ├── PLAN.md                  product plan, phases, risks
    └── architecture/            this folder
```

## Design principles

1. **The tenant comes from the token, never from the request.** Every data access is keyed by `RequestContext.tenant.id`.
2. **No answer is better than a wrong answer.** Weak retrieval leads to a rewrite, then a fallback, then "insufficient, escalate". The model never improvises a procedure.
3. **Safety first in every answer.** Safety warnings and the certified-technician flag are required fields.
4. **Ports and adapters.** Every Azure dependency sits behind a protocol with a local implementation, so the whole system runs and tests offline (`APP_MODE=local`).
5. **No secrets.** All Azure access uses Entra ID tokens (Managed Identity in Azure, `az login` locally).
6. **File bytes bypass the API.** Uploads go straight to Blob Storage with short-lived, single-blob SAS URLs.
