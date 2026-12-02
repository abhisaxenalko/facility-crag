# 08 · Azure infrastructure and operations

> Status: the application code is cloud-ready (Managed Identity, OTel export, a container image that runs either the API or the worker). **Infrastructure as code, CI/CD and network hardening are 🔜 (Phase 6).** This document is the target design.

---

## 1. Deployment topology (production)

```mermaid
flowchart TB
    users(["Technicians / admins"]) --> fd["Azure Front Door Premium<br/>+ WAF (OWASP, bot, geo rules)"]

    fd -->|"/*"| swa["Static Web Apps<br/>(SPA, CDN cached)"]
    fd -->|"/api/*"| apim["API Management<br/>JWT pre-check, per-tenant quotas,<br/>rate limits, request size caps"]
    users -.->|"SAS PUT (direct)"| st

    subgraph VNET["Virtual network"]
        subgraph CAE["Container Apps environment (internal)"]
            api["facility-api<br/>min 2, max 20 replicas<br/>HTTP scaler"]
            job["facility-worker<br/>Container App, no ingress<br/>KEDA Service Bus scaler"]
        end
        subgraph PE["Private endpoints"]
            aoai["Azure OpenAI"]
            srch["AI Search (Standard S1+, semantic)"]
            cos["Cosmos DB"]
            st["Storage (Blob)"]
            di["Document Intelligence"]
            sb["Service Bus (Standard / Premium)"]
            kv["Key Vault"]
        end
    end

    apim --> api
    api --> aoai & srch & cos & st & sb
    job --> di & aoai & srch & cos & st
    sb --> job
    api & job -.-> ai["Application Insights<br/>+ Log Analytics"]
    acr["Container Registry"] -.->|"image pull (MI)"| api & job
```

Notes:

- **Blob uploads from browsers** need a reachable Blob endpoint. Use a dedicated *upload* storage account with public network access limited to SAS + CORS for the SPA origin (or route through Front Door). Keep the account the worker reads from private, and have an Event Grid-triggered copy or a Defender scan gate between the two.
- **Azure OpenAI capacity:** use a Global or Data Zone deployment for chat, or Provisioned Throughput (PTU) for predictable latency. A separate, smaller deployment handles grading and verification.

## 2. Identity and RBAC (no secrets)

```mermaid
flowchart LR
    apiMI(["facility-api<br/>user-assigned MI"])
    jobMI(["facility-worker<br/>user-assigned MI"])

    apiMI -->|"Cognitive Services OpenAI User"| aoai["Azure OpenAI"]
    apiMI -->|"Search Index Data Reader"| srch["AI Search"]
    apiMI -->|"Cosmos DB Built-in Data Contributor"| cos["Cosmos DB"]
    apiMI -->|"Storage Blob Data Contributor<br/>+ Storage Blob Delegator"| st["Storage"]
    apiMI -->|"Azure Service Bus Data Sender"| sb["Service Bus"]

    jobMI -->|"Cognitive Services OpenAI User"| aoai
    jobMI -->|"Search Index Data Contributor"| srch
    jobMI -->|"Cosmos DB Built-in Data Contributor"| cos
    jobMI -->|"Storage Blob Data Reader"| st
    jobMI -->|"Azure Service Bus Data Receiver"| sb
    jobMI -->|"Cognitive Services User"| di["Document Intelligence"]
```

- Key-based auth is **disabled** on OpenAI, Search, Cosmos, Storage and Service Bus (`disableLocalAuth`).
- The API needs **Storage Blob Delegator** to sign user-delegation SAS.
- Search: the API only reads, the worker writes (least privilege).
- Key Vault holds only what can't use Entra ID (for example a future CMMS API key).

## 3. Environments

| Env | Purpose | Notes |
|---|---|---|
| `local` | Developer laptop | `APP_MODE=local`, mock or MSAL auth, no Azure |
| `dev` | Integration | Shared small SKUs, seeded test tenants (Contoso, Fabrikam) |
| `test` | QA, evaluation runs, load tests | Production-like SKUs, golden datasets |
| `prod` | Customers | Zone-redundant where available, private endpoints, PTU optional |

Each environment has its own Entra app registrations (SPA + API) and resource group.

## 4. CI/CD pipeline (GitHub Actions)

```mermaid
flowchart LR
    pr["Pull request"] --> ci
    subgraph ci["CI"]
        w1["web: tsc, eslint,<br/>vitest, vite build"]
        a1["api: ruff, mypy --strict,<br/>pytest"]
        sec["dependency + secret scan,<br/>CodeQL"]
        iac["bicep build + what-if"]
    end
    ci --> merge["merge to main"]
    merge --> build["build api image → ACR<br/>build SPA bundle"]
    build --> dev["deploy dev<br/>(OIDC federated credential,<br/>no stored secrets)"]
    dev --> eval["evaluation gate<br/>golden Q&A: groundedness,<br/>relevance, isolation tests"]
    eval --> test["deploy test<br/>load test (Azure Load Testing)"]
    test --> approve{"manual approval"}
    approve --> prod["deploy prod<br/>Container Apps revision,<br/>traffic split 10% → 100%"]
```

## 5. Observability

```mermaid
sequenceDiagram
    participant SPA
    participant API
    participant AOAI as Azure OpenAI
    participant AI as App Insights

    SPA->>API: request (x-correlation-id: abc)
    API->>API: log + span with tenant_id, correlation_id
    API->>AOAI: chat completion (span, token counts)
    API-->>SPA: response (x-correlation-id: abc)
    API->>AI: traces, dependencies, metrics (OTel exporter)
    Note over SPA,AI: An error shown to the user carries "Reference: abc" for support
```

| Signal | What to track | Alert |
|---|---|---|
| CRAG path mix | % `internal` / `internal_plus_external` / `insufficient` per tenant | Spike in `insufficient` means knowledge gaps for that tenant |
| Latency | p50/p95 time to first stage and to `final` | p95 > 20 s |
| LLM | tokens per request by tier, 429 rate | 429 > 2% |
| Ingestion | queue depth, dead-letter count, docs `failed` by reason | DLQ > 0 |
| Quality | feedback `fixed` rate, thumbs-down rate by asset type | Week-over-week drop |
| Security | 401/403 rate, cross-tenant test failures in CI | Any isolation test failure blocks release |

**Privacy:** prompts, document text and answers are **not** logged by default. Opt-in sampled content logging can be enabled per tenant for debugging, with retention limits.

## 6. Scaling and cost levers

| Lever | Effect |
|---|---|
| Grader model for grade, rewrite and verify | Most LLM calls go to the cheap tier |
| `RETRIEVE_TOP_K` | Fewer passages means fewer grading calls |
| Semantic answer cache 🔜 (tenant + normalised question + KB version) | Repeat questions are near-free |
| APIM per-tenant token quotas | Contains noisy neighbours and supports usage billing |
| Worker replicas cap | Bounds Document Intelligence and embedding spend during bulk imports |
| Pooled vs siloed search | Siloed only for tenants that pay for it |

## 7. Security checklist

- [ ] Front Door WAF in prevention mode, APIM validates JWT audience and issuer pattern before the API sees traffic
- [ ] All data services on private endpoints, public network access disabled (except the upload account, see §1)
- [ ] `disableLocalAuth` on all AI and data services. Managed Identity only
- [ ] Defender for Cloud: Storage (malware scanning on upload), Containers, Key Vault, AI services
- [ ] Azure AI Content Safety Prompt Shields on user input and document content
- [ ] Cross-tenant isolation tests in CI (already in `apps/api/tests`)
- [ ] Pen test and threat model review before the first production tenant
