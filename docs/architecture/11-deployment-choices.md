# 11 · Why it's built this way: the deployment choices explained

[09](09-deploy-to-azure.md) and [10](10-free-tier-azure.md) say **what** to click and type. This document says **why**. For every step it covers the choice we made, the core concept behind it, why it fits FacilityAssist, and when you would choose differently.

Read it alongside the step-by-step guides, or on its own to understand the design before changing it.

Each choice uses the same four headings:

- **Choice:** what we picked.
- **Core concept:** the idea you need to understand it.
- **Why here:** why it suits this app.
- **Change it when:** the signal that a different choice is now better.

---

## 0. Five ideas behind almost every choice

| Idea | What it means here | Where you see it |
|---|---|---|
| **No keys, anywhere** | Every service is reached with an Entra ID identity and a short-lived token, never an API key or connection string | `DefaultAzureCredential`, key access disabled on Storage, local auth off on Service Bus, OIDC for GitHub |
| **Least privilege, split by job** | Each identity gets only the roles its job needs, scoped to one resource (sometimes one queue) | API and worker have different roles; GitHub can deploy but not read data |
| **Tenant isolation at every layer** | A customer's data is separated in the token, the database, the search index and storage | `tid` → tenant record, `/tenantId` partition key, `tenantId` search filter, `t-<tenant>` blob container |
| **Pay for use** | Idle means (nearly) zero cost: free tiers, scale to zero, consumption billing | Container Apps min 0 replicas, free tiers, Static Web Apps Free |
| **Slow work happens off the request path** | Uploads go straight to storage, and parsing happens in a background worker fed by a queue | Upload SAS → Blob, Service Bus `ingest` queue → worker |

---

## 1. Azure structure: tenant, subscription, resource group, region

**Choice.** One Entra tenant (your Default Directory), one subscription, one resource group `rg-facilityassist-free`, one region (East US). Cosmos DB is the exception: it went to East US 2 because East US had no free capacity.

**Core concept.** These are four different boundaries, each with its own job:
- **Tenant:** *who* exists (users and apps).
- **Subscription:** *who pays*, and where quotas apply.
- **Resource group:** *what lives and dies together*. Deleting the group deletes everything in it.
- **Region:** *where it physically runs*.

See the [hierarchy picture](images/azure-hierarchy.svg).

**Why here.** One resource group makes cleanup a single command. One region keeps calls between services fast, and Azure doesn't charge for traffic between them. Model quotas (TPM) are per subscription *and* per region, so keeping the models in the same region as the app avoids surprises.

**Change it when.** You have separate environments (dev, test, prod): use one resource group each, and ideally one subscription each, so quotas and permissions don't leak between them. You need a second region for disaster recovery. Or a customer requires data residency in a specific geography.

---

## 2. The AI models (Foundry resource and deployments)

**Choice.** One **Foundry resource** (`rag-facilityassist`, which includes Azure OpenAI) with two **deployments**:
- `gpt-4.1-mini` (Global Standard, 100K tokens per minute): used for both answering and grading.
- `text-embedding-3-large` (Standard, raised to 145K TPM): used for search vectors.

**Core concept.**
- A **deployment** is a named, quota-limited instance of a model. The code calls the deployment name, not the model, so you can swap models without code changes.
- **TPM and RPM** (tokens and requests per minute) are the rate limits. Going over them returns HTTP 429; the client retries 4 times, then fails.
- **Global Standard** sends each request to whichever Azure region has capacity. It gets the highest default quota. Data at rest still stays in your geography.
- **Standard** processes requests in the resource's own region.
- **Embeddings** turn text into a 3,072-number vector, so "unit not cooling" and "no cold air" end up close together.

**Why here.** The *corrective* part of Corrective RAG is the grader: it asks "is this passage relevant? yes or no" for every retrieved passage. That's a small, simple task, so a cheap, fast model is enough. On the free setup we use the same mini model for answers too, to keep costs in cents. The embedding model's default quota was too low for a 64-chunk batch (about 45K tokens per request), so we raised it.

**The same resource also serves Speech and Content Safety.** A Foundry (Azure AI Services) resource is multi-service, so `SPEECH_ENDPOINT` and `CONTENT_SAFETY_ENDPOINT` both point at `https://rag-facilityassist.cognitiveservices.azure.com`. The API's identity has **Cognitive Services User** on it, and every call uses an Entra token on that **custom subdomain** (regional endpoints don't accept Entra tokens). gpt-4.1-mini also reads photos, so vision needs no extra deployment. `gpt-image-1` illustrations are not deployed: the model needs separate approval, and every tenant has the flag off.

**Change it when.** Answer quality matters more than cost: point `AZURE_OPENAI_CHAT_DEPLOYMENT` at a larger model, and keep the grader on mini. You see 429 errors: raise TPM, or add a second deployment. A customer forbids processing outside their region: use Standard or Data Zone deployments instead of Global.

---

## 3. Document Intelligence (F0)

**Choice.** A Document Intelligence resource on the free **F0** tier, using the layout model.

**Core concept.** PDFs and scans aren't text; they're positioned glyphs or images. A **layout model** does OCR (reading text from images), then rebuilds reading order, headings and tables. Without it, a two-column manual or a table of fault codes turns into scrambled text and retrieval suffers.

**Why here.** Equipment manuals are full of tables and scanned pages. F0 is free, but reads only the **first 2 pages** of each document and 500 pages a month. That's why the sample knowledge base uses Markdown, which the app parses itself, in full.

**Change it when.** Real manuals arrive. S0 reads every page and costs per page.

---

## 4. AI Search (Free)

**Choice.** AI Search on the **Free** tier: one shared index `fm-knowledge`, hybrid search, and **semantic ranker switched off** (`AZURE_SEARCH_SEMANTIC_RANKER=false`).

**Core concept.**
- **Hybrid search** runs two searches and merges them:
  - **keyword (BM25)** finds exact terms like "E4" or "CN7"
  - **vector** finds meaning ("fan not spinning" matches "fan motor fault")
  - **Reciprocal Rank Fusion** merges the two ranked lists
- **Semantic ranker** is an optional second pass that re-orders the top results with a language model. The Free tier doesn't have it, which is why the code has a setting to turn it off.
- **Filters as security:** every query adds `tenantId eq '<tenant>'`, set by the server from the signed-in user's token. A user can't search another tenant's chunks, even though they share one index.
- **HNSW (cosine)** is the vector index algorithm: approximate nearest-neighbour search that stays fast as the index grows.

**Why here.** Facility questions mix exact codes with vague symptoms, so hybrid beats either search alone. One shared index filtered by tenant (the "pooled" model) is the cheapest way to serve many small customers.

**Change it when.** You outgrow 50 MB and 3 indexes: move to Basic, which also unlocks the semantic ranker; set the flag back to `true`. A customer requires physical separation: set their tenant to `"isolation": "siloed"` and give them their own index, which the code already supports.

---

## 5. Cosmos DB (free tier)

**Choice.** One account with the free tier, database `facility` with **1,000 RU/s shared** across four containers:

| Container | Partition key |
|---|---|
| `tenants` | `/id` |
| `documents` | `/tenantId` |
| `feedback` | `/tenantId` |
| `conversations` | `/tenantId`, TTL on (each item expires after 30 days) |

**Core concept.**
- **Request Units (RU)** are Cosmos DB's currency. Every read and write costs RUs: a small point read is about 1 RU, and the upload status update you saw in the worker log cost about 11.6 RU.
- **Shared (database-level) throughput** lets containers share one RU budget. Dedicated throughput needs at least 400 RU/s *per container*: 4 × 400 = 1,600, more than the free 1,000.
- **Item TTL** deletes old conversations automatically. The container has TTL switched on with no default (`--ttl -1`), and each conversation carries its own `ttl`, so retention is a setting, not a clean-up job.
- **Partition key** decides how data is spread out and which queries are cheap. With `/tenantId`, all of one customer's data sits in one logical partition. "List my documents" stays inside that partition, and a query can't accidentally scan other tenants.
- The free tier applies only to **provisioned** throughput, not serverless, and only to one account per subscription.

**Why here.** The data is small and always accessed per tenant. Tenant records are tiny and looked up by Entra tenant ID, then cached in each API replica (`tenancy/repository.py`).

**Change it when.** One tenant nears **20 GB** (the logical-partition limit): use a hierarchical partition key such as `/tenantId` + `/documentId`. Traffic exceeds 1,000 RU/s: raise throughput or enable autoscale. Note that geo-redundancy was switched off on purpose to save cost.

---

## 6. Blob Storage and the upload path

**Choice.** Standard LRS storage, **shared-key access disabled**, one container per tenant (`t-<tenantId>`). Browsers upload **directly to Blob Storage** using a short-lived **user delegation SAS**, and Blob CORS allows the app's origins.

**Core concept.**
- **Valet key pattern:** instead of streaming a 500 MB file through the API, the API hands the browser a "key" that works for one blob, for a few minutes, with create and write permission only. The upload goes straight to storage, and the API stays small and cheap.
- **User delegation SAS** is signed with a key the API gets *using its Entra identity*, not the account key. That's why uploads still work with key access disabled, and why the API needs a data role on the account. The code refreshes this key every few hours (`storage/blobs.py`).
- **CORS:** the browser blocks a page on one origin from calling another origin (`…blob.core.windows.net`) unless that server allows it. The rule allows `PUT` and the browser's pre-flight `OPTIONS` from the app's origins.
- **LRS** keeps 3 copies in one datacenter. ZRS spreads them across zones, and GRS across regions.

**Why here.** Disabling keys removes the most common Azure data leak: a leaked account key unlocks everything. A container per tenant gives a clean boundary and makes "delete this customer" one operation.

**More than uploads now.** The same per-tenant container also holds rendered PDF pages (`pages/`, written by the worker), chat photos (`chat/<user>/<session>/`) and illustrations (`generated/…`). Everything the browser displays uses a **read-only** SAS for one blob, valid 10 minutes. Photos are uploaded with a write-only SAS, and the API checks the path belongs to the caller before reading it.

**Change it when.** You need resilience against a datacenter outage (ZRS) or a regional one (GRS). You need more lifecycle rules, such as moving old manuals to the cool tier (`infra/bicep/multimodal.bicep` already deletes `chat/` and `generated/` after 30 days).

---

## 7. Service Bus and the background worker

**Choice.** Service Bus **Basic** with local (key) auth disabled, and one queue `ingest`:
- lock duration **5 minutes**
- **dead-lettering** on expiry
- **max delivery count 10**

The worker also renews locks for up to 30 minutes while it processes a large file.

**Core concept.**
- **Queue-based load leveling:** uploads can arrive in bursts, and the worker processes them at its own pace. The user isn't kept waiting, and a spike can't overload the parser.
- **Peek-lock:** the worker *borrows* a message. It stays hidden for the lock duration, and the worker *completes* it only on success. If the worker crashes, the lock runs out and the message reappears. This is **at-least-once** delivery, so processing a file twice must be harmless.
- **Lock renewal:** parsing a long manual can take longer than the 5-minute maximum lock, so the worker keeps extending it (`AutoLockRenewer` in `ingestion/worker.py`).
- **Dead-letter queue:** a "poison" message that fails 10 times is moved aside instead of blocking the queue forever.

**Why here.** Ingestion is slow (OCR, chunking, embedding) and spiky. Basic tier covers plain queues for cents.

**Change it when.** You need topics (several consumers per event), sessions (strict ordering) or duplicate detection: move to Standard.

---

## 8. Identity and access: keyless, least privilege

**Choice.** No keys in code or config. Locally the app signs in as **you** (`az login`); in Azure it signs in as **user-assigned managed identities** `id-fa-api` and `id-fa-worker`, each with its own role list.

```mermaid
flowchart LR
    subgraph Laptop["On your laptop"]
        you["You<br/>az login"]
    end
    subgraph Cloud["In Azure"]
        mi1["id-fa-api"]
        mi2["id-fa-worker"]
    end
    gh["GitHub Actions<br/>OIDC → id-fa-github"]
    you -->|"same data roles"| svc[("OpenAI · Search · Cosmos<br/>Blob · Service Bus · DI")]
    mi1 -->|"read search, issue upload SAS,<br/>send to queue"| svc
    mi2 -->|"parse, write search,<br/>read blobs, receive"| svc
    gh -->|"push image, update apps<br/>(no data access)"| apps["ACR + Container Apps"]
```

**Core concept.**
- **`DefaultAzureCredential`** tries a chain of identity sources: environment, workload identity, managed identity, Azure CLI, and others. The *same code* signs in as you on a laptop and as a managed identity in Azure. Nothing changes but the environment.
- **Control plane vs data plane.** *Owner* and *Contributor* let you **manage** a resource: create it, change settings, delete it. They don't let you **use its data**. Reading a document or calling a model needs a **data role** such as *Cognitive Services User* or *Storage Blob Data Reader*. You hit this with Document Intelligence: you were Owner of the subscription, but still needed *Cognitive Services User*.
- **Least privilege, split by job:**

  | | API | Worker |
  |---|---|---|
  | Search | read (*Data Reader*) | write (*Data Contributor*) |
  | Blob | issue SAS, rewrite photos (*Data Contributor*) | read files, write page images (*Data Contributor*) |
  | Service Bus | send | receive |
  | Document Intelligence | none | *Cognitive Services User* |
  | Speech + Content Safety | *Cognitive Services User* | none |
  | Cosmos DB | tenants, documents, feedback, conversations | document status |

  The worker started with *Data Reader* on Blob. Page images need it to **write**, so it was raised to *Data Contributor*; until then ingestion succeeded but every PDF showed "page images could not be rendered".

  If one identity is compromised, the damage is limited to that job.
- **User-assigned vs system-assigned identity:**
  - A system-assigned identity exists only *after* the app is created.
  - But the app must pull its image from the registry *while* being created, which needs *AcrPull* first.
  - A user-assigned identity exists beforehand, so it can be granted AcrPull ahead of time. It also survives deleting and recreating the app.
- **`AZURE_CLIENT_ID`** tells `DefaultAzureCredential` *which* user-assigned identity to use. Without it, every Azure call fails.
- **Cosmos DB has its own data-role system**, separate from Azure RBAC. That's why its role (`…0002`, Data Contributor) can only be granted by CLI.
- One code lesson came from this: async Azure credentials need the `aiohttp` package. It was missing, and only showed up once the app first ran against real Azure.

**Change it when.** You need to know who did what: send the activity logs to Log Analytics and alert on role changes. You have many apps: group the roles in a custom role or deploy them with infrastructure as code.

---

## 9. Sign-in: Entra app registrations

**Choice.** Two **multitenant** app registrations:
- **FacilityAssist API**: exposes scope `access_as_user`, defines 4 app roles, issues v2 tokens, and lists the SPA in `knownClientApplications`.
- **FacilityAssist Web**: a SPA platform registration with the API permission, admin-consented.

Users get roles assigned under **Enterprise applications**.

**Core concept.**
- **Two registrations, because there are two roles in OAuth.**
  - The **API** is the *resource server*: it receives tokens and checks them.
  - The **SPA** is a *public client*: it runs in the browser, can't keep a secret, and so signs in with **authorization code + PKCE**.
  - The **"Single-page application"** platform type is what allows that browser-based token exchange.
- **Multitenant:** a customer's users sign in with their *own* company accounts. Every token carries the customer's directory ID (`tid`), which the API maps to a tenant record. A `tid` with no record is rejected, so "anyone can sign in" never means "anyone gets in".
- **Scope (`scp`) vs roles (`roles`):**
  - The scope says *this token is meant for my API, acting for a user*. The API rejects tokens without `access_as_user`.
  - Roles say *what this user may do inside the app*, for example only KnowledgeAdmin and TenantAdmin can upload.
  - The API checks both on every request (`auth/entra.py`).
- **Roles live in the API's access token, not in the sign-in (ID) token.** They're defined on the API registration, so Entra puts them only in tokens issued *for the API*. This caused the hidden Knowledge base tab: the SPA read the ID token. It now reads the access token (`auth/tokenRoles.ts`). That only controls what the UI shows; the API enforces the roles itself.
- **App registration vs Enterprise application.** The *registration* is the app's definition, one per app. The *Enterprise application* (service principal) is the app *installed in a directory*: one in yours, one in each customer's. Roles are assigned there, by each directory's own admin. Entra ID Free can assign roles to users only; groups need P1.
- **v2 tokens (`requestedAccessTokenVersion: 2`).** The API only accepts the v2 issuer format, `https://login.microsoftonline.com/<tid>/v2.0`. v1 tokens would fail that check.
- **`knownClientApplications`** gives **combined consent**: when a customer's admin consents to the Web app, the API is installed in their directory in the same step.
- **Admin consent and the "unverified publisher" warning.** Microsoft stops ordinary users from consenting to unverified multitenant apps, so a customer's admin consents once for everyone. That's the intended onboarding flow anyway.
- **Authority (where sign-in starts):**
  - `/organizations` lets work accounts from *any* directory sign in. That's right for real customers.
  - Your Gmail address is a *personal Microsoft account* invited as a guest, and `/organizations` doesn't accept personal accounts. So both builds use your **tenant-specific** authority `…/70470f19-…`.
  - Settings for personal accounts take a few minutes longer to update, which explains the redirect error that cleared itself.
- **Redirect URIs must match exactly** (scheme, host, port, no trailing slash). They're the allow-list of places Entra will send tokens.

**Change it when.** You onboard real customers: switch the authority to `/organizations` and verify the publisher. You want automatic role mapping from customer groups (P1 on their side).

---

## 10. Tenant onboarding

**Choice.** One JSON tenant record per customer (`infra/tenants/<id>.json`), validated and saved to Cosmos DB by `infra/scripts/onboard_tenant.py`, plus a blob container `t-<id>`. Isolation is set to **pooled**.

**Core concept.**
- **Tenant (business) vs directory (Entra).** A *tenant record* is your customer. Its `entraTenantIds` says which Entra directories sign in as that customer. One customer can have several directories, for example after a merger.
- **Pooled vs siloed.** *Pooled* shares the index and containers and separates data by `tenantId`; it's cheap and fits many small customers. *Siloed* gives a customer their own index; it costs more but is easier to prove and to delete.
- The API caches tenant lookups in each replica, so a newly onboarded tenant needs an **API restart**.

**Why here.** Onboarding is rare and important, so it's a reviewed file plus a script rather than a self-service screen.

---

## 11. Running on your laptop first

**Choice.** API, worker and website on your laptop, talking to real Azure services, signed in with `az login`.

**Core concept.** This splits "does it work in Azure?" into two questions: *are the services and permissions right?* and *is the hosting right?* The **Vite dev proxy** sends `/api` to `localhost:8000`, so the browser sees a single origin and no CORS settings are needed locally. You gave yourself the same data roles the identities later received, so a permission that works for you works for them.

**Why here.** Problems are much quicker to fix locally, and this is where we found them: the missing `aiohttp`, the missing Document Intelligence role, and the roles-in-ID-token bug.

---

## 12. Hosting: Container Apps, Static Web Apps, Container Registry

**Choice.**

| Part | Where | Size and scaling |
|---|---|---|
| React site | **Static Web Apps (Free)** | — |
| API | **Container Apps** `ca-fa-api` | 0.25 vCPU, 0.5 GiB, 0–2 replicas, public HTTPS |
| Worker | **Container Apps** `ca-fa-worker` | 0.5 vCPU, 1 GiB, 0–2 replicas, no public address, KEDA Service Bus scaler (`messageCount=5`) |

The image is in **Container Registry (Basic)**, and logs go to **Log Analytics**.

**Core concept.**
- **Scale to zero.** With 0 replicas you pay nothing; the first request after a quiet period waits about 20–30 seconds while a replica starts (a *cold start*). The free monthly allowance covers light use: 180,000 vCPU-seconds, 360,000 GiB-seconds and 2 million requests.
- **KEDA** (Kubernetes Event-Driven Autoscaling) decides how many replicas to run from an *event source*: here, the number of messages in `ingest`. It checks every 30 seconds and scales back down after 5 idle minutes. It reads the queue length with the worker's identity, which is why that identity needs *Data Owner* on **that one queue**.
- **One image, two commands.** API and worker share code (models, storage, search), so they're built once. The worker just runs `facility-worker` instead of the web server. They can never drift apart in version.
- **Why the worker is an app, not a job.** A long-running receiver with lock renewal handles a stream of files and keeps its connection open. KEDA starts it only when there's work, so you still pay nothing while it's idle.
- **Static Web Apps** serves the built files from a global edge network, for free. `staticwebapp.config.json` adds the **SPA fallback**, so `/knowledge` loads `index.html` instead of a 404, plus security headers. The API lives on another origin, so the API's `CORS_ORIGINS` lists the site's address.
- **Private registry with identity pull.** The apps pull images with *AcrPull* through their managed identities, so the registry's admin user and password are never enabled.

**Why not the alternatives?**

| Alternative | Why not here |
|---|---|
| App Service | Simple, but no scale to zero on its paid plans, so you pay while idle |
| AKS (Kubernetes) | Full control, but you run a cluster: too much operations work for one API and one worker |
| Azure Functions | Good for short jobs; long OCR runs, lock renewal and the shared image fit Container Apps better |

**Change it when.** Cold starts hurt users: set the API's minimum replicas to 1 (always on, costs money). You need private networking: use a VNet-integrated environment with private endpoints, as in 09's hardening step.

---

## 13. Building the image

**Choice.** First by hand on the laptop with Docker, then by **GitHub Actions** runners. We don't build in Azure.

**Core concept.** `az acr build` (ACR Tasks) builds in Azure, but free-credit subscriptions block it (`TasksOperationsNotAllowed`). A build is just "turn source into an image and push it", so any machine with Docker can do it.

**Two details:**
- The Dockerfile pins the `uv` tool version, because `uv.lock` uses a format older `uv` versions can't read.
- The image is checked before pushing: it starts, imports the worker, and has `aiohttp`.

**Change it when.** On a paid subscription, ACR Tasks works too. GitHub runners are still a good default because tests run first.

---

## 14. CI/CD: GitHub Actions with OIDC

**Choice.** Three workflows:
- **`deploy-api`** runs on changes to `apps/api/**` (except `eval/`): tests, build, push `facility-api:<commit sha>`, update both apps, health check.
- **`deploy-web`** runs on changes to `apps/web/**`: tests, build, upload.
- **`eval`** runs on changes to the CRAG pipeline, model layer or evaluation code: scores the golden set against live Azure, and fails below the quality gates ([14](14-evaluation.md)).

GitHub signs in to Azure as `id-fa-github` through a **federated credential**. There's no Azure password in GitHub.

**Core concept.**
- **Workload identity federation (OIDC).** For each run, GitHub issues a signed token that says *this is repo X, branch main*. Azure trusts it only if the **issuer, subject and audience** match the federated credential, and then gives a short-lived Azure token. There's no long-lived secret to leak or rotate.
- **Immutable subject.** Your repo's subject includes numeric IDs (`repo:abhisaxenalko@100419022/facility-crag@1480815478:ref:refs/heads/main`). Renaming or deleting the repo, and someone recreating that name, can't inherit your Azure access.
- **Branch-scoped trust.** Only runs on `main` can deploy. A pull request from a branch can run tests but can't sign in to Azure.
- **Least privilege per job.** For deploying, `id-fa-github` has *AcrPush*, *Container Apps Contributor* on the two apps and *Reader* on the group. The evaluation workflow added three **read-only** data roles: *Cognitive Services OpenAI User*, *Search Index Data Reader* and *Cosmos DB Built-in Data Reader*. So it can now read knowledge chunks and tenant records, and spend model tokens, but it still can't change any data. Only runs on `main` of this repo can use it.
- **Evaluation beside deployment, not in front of it.** A failed evaluation reports a quality drop but doesn't block a deploy. With one environment, blocking would leave a known-broken build unfixable; with staging and production, it becomes the gate between them.
- **The test gate.** Lint, type checks and tests run first, and a failure stops the deploy.
- **Immutable, traceable images.** Tagging with the commit SHA means every running container points to an exact commit. Rollback is "update the app to the previous SHA".
- **Variables vs secrets.** The `VITE_*` values are compiled into the JavaScript that every visitor downloads, so they're public by nature and stored as *variables*. The Static Web Apps deployment token can overwrite your site, so it's a *secret*.
- **Path filters and concurrency.** Only the changed part deploys, and two deploys of the same part never overlap.

**Change it when.** You add environments: deploy to staging on merge, then to production on approval, using GitHub *environments*. Note that environments change the OIDC subject, so each one needs its own federated credential. You want infrastructure changes in the pipeline too: add Bicep or Terraform. You want the deployer to have no data access at all again: give evaluation its own identity (for example `id-fa-eval`) with its own federated credential, and keep the data roles there.

---

## 15. Cost and observability

**Choice.**
- Token usage from **Azure OpenAI metrics**: Processed Prompt Tokens and Generated Completion Tokens, split by deployment.
- Money from **Cost Management** (grouped by meter), with a **budget alert**.
- Container logs in Log Analytics.
- Application Insights is wired in the code but **off** for now (no connection string set).

**Core concept.**
- **Usage and cost are different systems.** Metrics are near-real-time counts. Cost appears 8–24 hours later, after pricing is applied.
- **Free-credit accounts** draw from the credit first and stop resources when it, or the 30-day period, ends. They never charge the card unless you upgrade.
- **Tracing.** Each CRAG node already emits an OpenTelemetry span (`crag.perceive`, `crag.condense`, `crag.retrieve`, …) tagged with the tenant ID. Setting `APPLICATIONINSIGHTS_CONNECTION_STRING` shows each question as a timeline. Token counts per step are the next addition.
- **Multimodal costs** on this setup: speech is charged per audio hour (transcription) and per character (voice), Content Safety per call. For demo use these are cents.

**Change it when.** Before real users: turn on Application Insights, add per-step spans and token counts, and alert on error rate and 429s.

---

## Summary table

| # | Step | Choice | Core concept |
|---|---|---|---|
| 1 | Structure | One resource group, one region | Tenant, subscription, group and region are different boundaries |
| 2 | Models | gpt-4.1-mini (Global Standard, also vision), text-embedding-3-large; same resource for Speech and Content Safety | Deployments, TPM quotas, a cheap grader model, multi-service endpoint |
| 3 | Document reading | Document Intelligence F0, layout | OCR plus reading order and tables |
| 4 | Search | AI Search Free, hybrid, no semantic ranker | BM25 + vectors + RRF; tenant filter as security |
| 5 | Database | Cosmos free tier, shared 1,000 RU/s, `/tenantId`, TTL for conversations | RUs, shared throughput, partition key = tenant, item TTL |
| 6 | Files | Blob, keys off, user delegation SAS, container per tenant | Valet key pattern, CORS |
| 7 | Queue | Service Bus Basic, 5-min lock, DLQ after 10 | Load leveling, peek-lock, at-least-once, poison messages |
| 8 | Access | Managed identities, role split by job | Keyless, control vs data plane, least privilege |
| 9 | Sign-in | 2 multitenant registrations, scope + roles, v2 | OAuth resource vs public client, PKCE, consent |
| 10 | Onboarding | Tenant JSON → Cosmos, pooled | Customer vs directory, pooled vs siloed |
| 11 | Local first | `az login` + Vite proxy | Separate "services right?" from "hosting right?" |
| 12 | Hosting | Container Apps (0–2), SWA Free, ACR Basic | Scale to zero, KEDA, one image with two commands |
| 13 | Image build | Docker on laptop, then GitHub runners | Build anywhere; ACR Tasks blocked on free credit |
| 14 | CI/CD | GitHub Actions + OIDC, SHA tags, evaluation beside deployment | Federated identity, test gate, rollback, least privilege per job |
| 15 | Cost & monitoring | Metrics, Cost analysis, budget | Usage ≠ cost; spans per node ready, App Insights next |

Related reading:
- Design in depth: [02 · Identity and tenancy](02-identity-and-tenancy.md), [05 · Retrieval](05-retrieval.md), [06 · Ingestion](06-ingestion.md), [08 · Infrastructure and operations](08-infrastructure-and-operations.md)
- How to do it: [09 · Deploying to Azure](09-deploy-to-azure.md), [10 · Free-tier setup](10-free-tier-azure.md)
