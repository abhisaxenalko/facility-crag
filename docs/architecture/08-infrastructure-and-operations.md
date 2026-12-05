# 08 · Azure infrastructure and operations

> Status: the application code is cloud-ready (Managed Identity, OTel export, a container image that runs either the API or the worker). Deploy-on-push to `main` is live (`.github/workflows/deploy-api.yml`, `deploy-web.yml`), and the multimodal resources are in Bicep (`infra/bicep/multimodal.bicep`). **Full infrastructure as code and network hardening are 🔜 (Phase 6).** This document is the target design; the free-tier deployment actually running is in [10](10-free-tier-azure.md).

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
            aoai["Azure OpenAI<br/>(chat + vision, grader,<br/>embeddings, gpt-image-1)"]
            speech["AI Speech"]
            cs["Content Safety"]
            srch["AI Search (Standard S1+, semantic)"]
            cos["Cosmos DB"]
            st["Storage (Blob)"]
            di["Document Intelligence"]
            sb["Service Bus (Standard / Premium)"]
            kv["Key Vault"]
        end
    end

    apim --> api
    api --> aoai & speech & cs & srch & cos & st & sb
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
    apiMI -->|"Cognitive Services User"| ais["AI Speech + Content Safety"]
    apiMI -->|"Search Index Data Reader"| srch["AI Search"]
    apiMI -->|"Cosmos DB Built-in Data Contributor"| cos["Cosmos DB"]
    apiMI -->|"Storage Blob Data Contributor<br/>+ Storage Blob Delegator"| st["Storage"]
    apiMI -->|"Azure Service Bus Data Sender"| sb["Service Bus"]

    jobMI -->|"Cognitive Services OpenAI User"| aoai
    jobMI -->|"Search Index Data Contributor"| srch
    jobMI -->|"Cosmos DB Built-in Data Contributor"| cos
    jobMI -->|"Storage Blob Data Contributor<br/>(writes pages/ images)"| st
    jobMI -->|"Azure Service Bus Data Receiver"| sb
    jobMI -->|"Cognitive Services User"| di["Document Intelligence"]
```

- Key-based auth is **disabled** on OpenAI, Search, Cosmos, Storage and Service Bus (`disableLocalAuth`).
- The API needs **Storage Blob Delegator** to sign user-delegation SAS (uploads, photos, page images, illustrations).
- The API calls Speech and Content Safety with an Entra token on the resource's **custom subdomain** (keys disabled). With a multi-service Azure AI Services resource, one **Cognitive Services User** assignment covers both.
- The worker needs **write** access to Blob to save rendered PDF pages. With read-only access ingestion still succeeds, but no page images appear.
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

**Built today (single environment):**

| Workflow | Trigger | Does |
|---|---|---|
| ✅ `deploy-api.yml` | push to `main` under `apps/api/**` (not `apps/api/eval/**`) | ruff, mypy, pytest → build `facility-api:<sha>` → update API and worker → `/healthz` |
| ✅ `deploy-web.yml` | push to `main` under `apps/web/**` | lint, typecheck, vitest → build → upload to the Static Web App |
| ✅ `eval.yml` | push to `main` under `crag/**`, `config.py`, `llm/**`, `eval/**`, or by hand | Runs the golden set against live Azure and fails below the gates in `thresholds.json` ([14](14-evaluation.md)) |

The evaluation workflow is the "evaluation gate" above in its first form. It runs **beside** deployment rather than before it: a failure reports a quality drop, but doesn't block or roll back a deploy. With separate `test` and `prod` environments, it becomes the gate between them. All three sign in as `id-fa-github` through OIDC; evaluation adds three read-only data roles (OpenAI User, Search Index Data Reader, Cosmos Data Reader at account scope).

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
| Multimodal | transcription and synthesis latency and errors, photos per turn, vision failures (fallback to text) | Speech 5xx > 1% |
| Safety | Content Safety blocks by category, Content Safety errors (fail-closed refusals), 429s from the per-user limiter | Any sustained Content Safety outage |
| Ingestion | queue depth, dead-letter count, docs `failed` by reason | DLQ > 0 |
| Quality | feedback `fixed` rate, thumbs-down rate by asset type | Week-over-week drop |
| Security | 401/403 rate, cross-tenant test failures in CI | Any isolation test failure blocks release |

**Traces:** each CRAG node is a span (`crag.perceive`, `crag.condense`, `crag.retrieve`, …) tagged with `tenant.id`, so one slow node is easy to spot.

**Privacy:** prompts, transcripts, photos, document text and answers are **not** logged by default (only sizes and verdict categories). Opt-in sampled content logging can be enabled per tenant for debugging, with retention limits.

## 6. Scaling and cost levers

| Lever | Effect |
|---|---|
| Grader model for condense, grade, rewrite and verify | Most LLM calls go to the cheap tier |
| Photos re-encoded and capped; vision only in perceive and generate | Bounded vision tokens per turn |
| Read aloud on demand (auto only for spoken questions) | TTS cost only when someone listens |
| Illustrations off by default, per tenant | No image-generation spend unless a tenant pays for it |
| `RETRIEVE_TOP_K` | Fewer passages means fewer grading calls |
| Semantic answer cache 🔜 (tenant + normalised question + KB version) | Repeat questions are near-free |
| APIM per-tenant token quotas (today: in-process per-user limit, 30 a minute) | Contains noisy neighbours and supports usage billing |
| Worker replicas cap | Bounds Document Intelligence and embedding spend during bulk imports |
| Pooled vs siloed search | Siloed only for tenants that pay for it |

## 7. Security checklist

- [ ] Front Door WAF in prevention mode, APIM validates JWT audience and issuer pattern before the API sees traffic
- [ ] All data services on private endpoints, public network access disabled (except the upload account, see §1)
- [ ] `disableLocalAuth` on all AI and data services. Managed Identity only
- [ ] Defender for Cloud: Storage (malware scanning on upload), Containers, Key Vault, AI services
- [x] Azure AI Content Safety Prompt Shields and moderation on user input; moderation on photos and generated images; fail closed
- [ ] Prompt Shields document analysis on uploaded content at ingestion
- [x] Photos re-encoded (EXIF/GPS stripped); audio never stored; chat data deleted after 30 days
- [x] Per-user rate limit on questions, uploads and speech (🔜 move to APIM per tenant)
- [ ] Cross-tenant isolation tests in CI (already in `apps/api/tests`)
- [ ] Pen test and threat model review before the first production tenant
