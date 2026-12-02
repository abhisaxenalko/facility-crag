# 10 · Free-tier Azure setup (laptop + Azure free tiers)

This is the **low-cost** way to run FacilityAssist against **real** Azure AI services. It's meant for learning, demos and development. The API, worker and React app run **on your laptop** and sign in to Azure **as you** (`az login`). The data and AI services run in Azure on their **free tiers**.

It's a variant of the full guide, [09 · Deploying to Azure](09-deploy-to-azure.md). Steps that are identical link there. Everything that differs is written out here.

| | |
|---|---|
| **Cost** | About **$0** for the services, plus **Azure OpenAI tokens** (no free tier; light testing is cents to a few dollars) and a few cents for Service Bus Basic and Blob storage. A new Azure account's starter credit covers all of it |
| **Not for** | Real customers or real document volumes. The free-tier limits below make it unsuitable for production |
| **Time** | About 2 hours |

---

## 1. What runs where

```mermaid
flowchart LR
    subgraph Laptop["Your laptop (az login = your identity)"]
        web["React app<br/>npm run dev :5173"]
        api["API<br/>uv run facility-api :8000"]
        wrk["Worker<br/>uv run facility-worker"]
        web -->|"/api via Vite proxy"| api
    end
    subgraph Azure["Azure (free tiers)"]
        entra[["Entra ID<br/>Free"]]
        aoai[["Azure OpenAI<br/>pay per token"]]
        srch[["AI Search<br/>Free"]]
        di[["Document Intelligence<br/>F0"]]
        cos[["Cosmos DB<br/>free tier"]]
        st[["Blob Storage<br/>LRS"]]
        sb[["Service Bus<br/>Basic"]]
    end
    web -->|"sign in"| entra
    web -.->|"upload with SAS"| st
    api --> aoai & srch & cos & st & sb
    sb --> wrk
    wrk --> di & aoai & srch & cos & st
```

Compared with the full guide, there are **no managed identities, Container Apps, Container Registry, Static Web App, Log Analytics or Application Insights**. Those are the hosting costs, and your laptop replaces them.

## 2. Free-tier limits you will hit

| Service | Tier here | Limit | What it means for the app |
|---|---|---|---|
| AI Search | **Free** | 50 MB storage, 3 indexes, no SLA, **no semantic ranker**, one Free service per subscription | Set `AZURE_SEARCH_SEMANTIC_RANKER=false` (plain hybrid ranking). With 3072-dimension vectors, that's room for only **a few thousand chunks**, about 50–150 typical manuals |
| Document Intelligence | **F0** | **Only the first 2 pages of each file** are analysed, and there's a monthly page cap | Fine to prove that PDF/Office/image parsing works. Useless for full manuals. Text, CSV, JSON and Markdown files aren't affected, because the app parses them itself |
| Cosmos DB | **Free tier** | 1,000 RU/s and 25 GB free. One free-tier account per subscription. **Must be chosen when the account is created** | Plenty for dev. Throughput is shared by the three containers |
| Service Bus | **Basic** | No duplicate detection, no topics | A double-clicked "complete" may ingest a file twice. Harmless: ingestion is idempotent |
| Azure OpenAI | Standard / GlobalStandard | **No free tier** | Keep capacity low and watch the budget alert (step 13) |
| Entra ID | Free | Roles can be assigned to **users only**; assigning to **groups** needs P1 | Assign roles person by person |

---

## 3. Steps

Commands are **Bash**. On Windows, use **Git Bash** (already installed with Git). Run them from the repository root.

### Step 1 · Azure account and a work account for sign-in

1. Create a free Azure account at <https://azure.microsoft.com/free>. A **personal Microsoft account** (outlook.com, gmail and so on) is fine. Azure creates a directory (Entra tenant) for you, named something like *Default Directory*.
2. **Create a work account to sign in to the app with.** The app only accepts work or school accounts, which your personal account isn't. In the [Entra admin center](https://entra.microsoft.com), go to **Identity → Users → All users → New user → Create new user**:
   - **User principal name:** `tech1@<yourdirectory>.onmicrosoft.com`
   - Copy the generated password. You'll change it on first sign-in.
3. Note your **Tenant ID** from **Identity → Overview**.

> You (the personal account) are the subscription owner and create everything. `tech1` is just an app user. You can create more test users the same way, such as an admin with the `KnowledgeAdmin` role.

### Step 2 · Tools on your laptop

You need the Azure CLI, Node.js 20+ and uv (Node and uv are already set up if you ran the app locally):

```powershell
winget install -e --id Microsoft.AzureCLI
```

Close and reopen Git Bash, then sign in and register the providers:

```bash
az login                      # choose your personal account; pick the free subscription if asked
az account show --query "{subscription:name, tenant:tenantId, user:user.name}" -o table
for p in Microsoft.CognitiveServices Microsoft.Search Microsoft.DocumentDB Microsoft.Storage Microsoft.ServiceBus; do
  az provider register --namespace $p
done
```

### Step 3 · Names and the variables file

This is the same idea as [09 step 0](09-deploy-to-azure.md#step-0--name-everything-and-save-the-names), with fewer resources:

```bash
cat > ~/fa-free.env <<'EOF'
export UNIQ=abc01            # lowercase letters/digits, max 10 chars
export ENV=free
export LOC=eastus2           # must offer Azure OpenAI gpt-4.1-mini + text-embedding-3-large
export RG=rg-facilityassist-$ENV
export AOAI=aoai-fa-$UNIQ-$ENV
export DI=di-fa-$UNIQ-$ENV
export SRCH=srch-fa-$UNIQ-$ENV
export COSMOS=cosmos-fa-$UNIQ-$ENV
export ST=stfa$UNIQ$ENV
export SB=sb-fa-$UNIQ-$ENV
EOF
source ~/fa-free.env
save() { echo "export $1=\"$2\"" >> ~/fa-free.env; export "$1=$2"; echo "saved $1"; }

az group create -n $RG -l $LOC -o table
save ME "$(az ad signed-in-user show --query id -o tsv)"
save HOME_TENANT_ID "$(az account show --query tenantId -o tsv)"
```

### Step 4 · Azure OpenAI (the only real cost)

Follow [09 step 3](09-deploy-to-azure.md#step-3--azure-openai-and-model-deployments), with two changes to save money:

- Deploy **only two models**: `gpt-4.1-mini` and `text-embedding-3-large`, at low capacity (`--sku-capacity 20` and `30`).
- Use the mini model for both chat and grading by setting `AZURE_OPENAI_CHAT_DEPLOYMENT=gpt-4.1-mini` (step 10). Answers are a little less polished, at a fraction of the cost.

```bash
az cognitiveservices account create -n $AOAI -g $RG -l $LOC --kind OpenAI --sku S0 --custom-domain $AOAI --yes -o none
save AOAI_ENDPOINT "$(az cognitiveservices account show -n $AOAI -g $RG --query properties.endpoint -o tsv)"
save AOAI_ID "$(az cognitiveservices account show -n $AOAI -g $RG --query id -o tsv)"

az cognitiveservices account deployment create -g $RG -n $AOAI --deployment-name gpt-4.1-mini \
  --model-name gpt-4.1-mini --model-version "2025-04-14" --model-format OpenAI --sku-name GlobalStandard --sku-capacity 20
az cognitiveservices account deployment create -g $RG -n $AOAI --deployment-name text-embedding-3-large \
  --model-name text-embedding-3-large --model-version "1" --model-format OpenAI --sku-name Standard --sku-capacity 30
```

> **If the free account refuses to create Azure OpenAI**, upgrade the subscription to pay-as-you-go (portal → Subscriptions → Upgrade). The remaining credit is kept, the free tiers stay free, and you only pay once the credit runs out.

### Step 5 · Document Intelligence (F0)

```bash
az cognitiveservices account create -n $DI -g $RG -l $LOC --kind FormRecognizer --sku F0 --custom-domain $DI --yes -o none
save DI_ENDPOINT "$(az cognitiveservices account show -n $DI -g $RG --query properties.endpoint -o tsv)"
save DI_ID "$(az cognitiveservices account show -n $DI -g $RG --query id -o tsv)"
```

### Step 6 · AI Search (Free) and the index

```bash
az search service create -n $SRCH -g $RG -l $LOC --sku free \
  --auth-options aadOrApiKey --aad-auth-failure-mode http401WithBearerChallenge -o none
save SRCH_ENDPOINT "https://$SRCH.search.windows.net"
save SRCH_ID "$(az search service show -n $SRCH -g $RG --query id -o tsv)"

az role assignment create --assignee-object-id $ME --assignee-principal-type User --role "Search Service Contributor"    --scope $SRCH_ID -o none
az role assignment create --assignee-object-id $ME --assignee-principal-type User --role "Search Index Data Contributor" --scope $SRCH_ID -o none
# wait a few minutes for the roles to apply, then:
az rest --method put --url "$SRCH_ENDPOINT/indexes/fm-knowledge?api-version=2024-07-01" \
  --resource "https://search.azure.com" --headers "Content-Type=application/json" --body @infra/search-index.json
```

The index definition is the same as in the full setup. Its semantic configuration is simply unused on the Free tier.

### Step 7 · Cosmos DB (free tier)

The differences from [09 step 6](09-deploy-to-azure.md#step-6--cosmos-db): **free tier instead of serverless**, and throughput is set once on the database and shared by all containers.

```bash
az cosmosdb create -n $COSMOS -g $RG --locations regionName=$LOC failoverPriority=0 isZoneRedundant=False \
  --enable-free-tier true --default-consistency-level Session -o none
save COSMOS_ENDPOINT "$(az cosmosdb show -n $COSMOS -g $RG --query documentEndpoint -o tsv)"
save COSMOS_ID "$(az cosmosdb show -n $COSMOS -g $RG --query id -o tsv)"

az cosmosdb sql database create -a $COSMOS -g $RG -n facility --throughput 1000 -o none   # = the free allowance
az cosmosdb sql container create -a $COSMOS -g $RG -d facility -n tenants   -p /id       -o none
az cosmosdb sql container create -a $COSMOS -g $RG -d facility -n documents -p /tenantId -o none
az cosmosdb sql container create -a $COSMOS -g $RG -d facility -n feedback  -p /tenantId -o none
az resource update --ids $COSMOS_ID --set properties.disableLocalAuth=true --latest-include-preview -o none
```

> "Free tier is already used in this subscription" means another Cosmos account has it. Delete that account, or drop `--enable-free-tier` and use `--capabilities EnableServerless` instead (pay per request: cents at dev volumes).

### Step 8 · Blob storage and CORS

```bash
az storage account create -n $ST -g $RG -l $LOC --sku Standard_LRS --kind StorageV2 \
  --min-tls-version TLS1_2 --allow-blob-public-access false --allow-shared-key-access false -o none
save ST_URL "https://$ST.blob.core.windows.net"
save ST_ID "$(az storage account show -n $ST -g $RG --query id -o tsv)"
```

Browsers upload straight to Blob Storage, so allow the local dev origin. In the portal, open **storage account → Settings → Resource sharing (CORS) → Blob service** and add:

| Allowed origins | Allowed methods | Allowed headers | Exposed headers | Max age |
|---|---|---|---|---|
| `http://localhost:5173` | `PUT`, `OPTIONS` | `*` | `*` | `3600` |

### Step 9 · Service Bus (Basic)

```bash
az servicebus namespace create -g $RG -n $SB -l $LOC --sku Basic -o none
az servicebus queue create -g $RG --namespace-name $SB -n ingest --lock-duration PT5M --max-delivery-count 10 -o none
az servicebus namespace update -g $RG -n $SB --disable-local-auth true -o none
save SB_FQDN "$SB.servicebus.windows.net"
save SB_ID "$(az servicebus namespace show -g $RG -n $SB --query id -o tsv)"
```

The only difference from the full guide: **no duplicate-detection flags** (Basic doesn't support them).

### Step 10 · Give *yourself* the roles the API and worker need

On your laptop, the API and worker run **as you**, so your user gets the union of both identities' roles from [09 step 9](09-deploy-to-azure.md#step-9--role-assignments-who-can-use-what):

```bash
me() { az role assignment create --assignee-object-id $ME --assignee-principal-type User --role "$1" --scope "$2" -o none && echo "  ✓ $1"; }
me "Cognitive Services OpenAI User"   $AOAI_ID
me "Cognitive Services User"          $DI_ID
me "Search Index Data Contributor"    $SRCH_ID      # already done in step 6; harmless to repeat
me "Storage Blob Data Contributor"    $ST_ID        # signs upload SAS, reads files
me "Azure Service Bus Data Sender"    $SB_ID
me "Azure Service Bus Data Receiver"  $SB_ID
az cosmosdb sql role assignment create -a $COSMOS -g $RG --scope "/" --principal-id $ME \
  --role-definition-id 00000000-0000-0000-0000-000000000002 -o none && echo "  ✓ Cosmos Data Contributor"
```

Wait about 10 minutes before running the app, because role assignments take a while to apply.

### Step 11 · Entra app registrations

Do [09 step 11](09-deploy-to-azure.md#step-11--entra-id-app-registrations-sign-in) exactly as written, with **one change**: the SPA's only redirect URI is `http://localhost:5173` (there's no Static Web App).

Then assign roles to your test user. Go to **Enterprise applications → FacilityAssist API (dev) → Users and groups → Add user/group**, select `tech1`, and assign `Technician`. Repeat the assignment and pick `KnowledgeAdmin`.

```bash
save API_APP_ID "<FacilityAssist API client ID>"
save SPA_APP_ID "<FacilityAssist SPA client ID>"
```

### Step 12 · Configure and run the app locally

**API and worker settings.** This writes `apps/api/.env`, which git ignores:

```bash
cat > apps/api/.env <<EOF
APP_MODE=azure
LOG_LEVEL=INFO
ENTRA_API_CLIENT_ID=$API_APP_ID
ENTRA_API_AUDIENCE=api://$API_APP_ID
AZURE_OPENAI_ENDPOINT=$AOAI_ENDPOINT
AZURE_OPENAI_CHAT_DEPLOYMENT=gpt-4.1-mini
AZURE_OPENAI_GRADER_DEPLOYMENT=gpt-4.1-mini
AZURE_OPENAI_EMBEDDING_DEPLOYMENT=text-embedding-3-large
AZURE_SEARCH_ENDPOINT=$SRCH_ENDPOINT
AZURE_SEARCH_SEMANTIC_RANKER=false
COSMOS_ENDPOINT=$COSMOS_ENDPOINT
STORAGE_ACCOUNT_URL=$ST_URL
DOCINTEL_ENDPOINT=$DI_ENDPOINT
SERVICEBUS_FQDN=$SB_FQDN
EOF
```

There's **no `AZURE_CLIENT_ID`** here. Without it, `DefaultAzureCredential` falls through to your Azure CLI login.

**Front-end settings** (`apps/web/.env.local`, also ignored by git). The API base stays `/api`: the Vite dev server forwards it to port 8000, so the API needs no CORS setting.

```bash
cat > apps/web/.env.local <<EOF
VITE_AUTH_MODE=msal
VITE_API_MODE=http
VITE_ENTRA_CLIENT_ID=$SPA_APP_ID
VITE_ENTRA_AUTHORITY=https://login.microsoftonline.com/organizations
VITE_API_SCOPE=api://$API_APP_ID/access_as_user
VITE_API_BASE_URL=/api
EOF
```

> This overwrites the mock-mode `.env.local`. To go back to fully offline mode, set `VITE_AUTH_MODE=mock` and `APP_MODE=local`.

**Onboard your directory as a tenant.** Follow [09 step 15](09-deploy-to-azure.md#step-15--onboard-the-first-customer-tenant), parts C and D. Use `$HOME_TENANT_ID` in `entraTenantIds`:

```bash
cp infra/tenants/contoso.example.json infra/tenants/mytenant.json   # edit id, name, sites, entraTenantIds
(cd apps/api && uv run python ../../infra/scripts/onboard_tenant.py --cosmos-endpoint $COSMOS_ENDPOINT ../../infra/tenants/mytenant.json)
az storage container-rm create -g $RG --storage-account $ST -n t-<tenantId> -o none
```

**Run the three processes**, each in its own terminal:

```bash
cd apps/api && uv run facility-api          # terminal 1: "FacilityAssist API started in azure mode"
cd apps/api && uv run facility-worker       # terminal 2: waits quietly for queue messages
cd apps/web && npm run dev                  # terminal 3: open http://localhost:5173
```

Sign in as `tech1@…onmicrosoft.com`, then run the [09 smoke tests](09-deploy-to-azure.md#step-16--smoke-test) 3 to 7. Use small files: text, CSV and Markdown are parsed in full, while PDFs and Office files only get their first 2 pages on F0.

### Step 13 · Make sure it stays (nearly) free

1. **Budget alert:** portal → **Cost Management → Budgets → Add**. Set a monthly budget of $5 with email alerts at 50%, 80% and 100%.
2. **Check daily for the first week:** **Cost Management → Cost analysis**, grouped by resource. Azure OpenAI should be the only line that grows.
3. **Stop when idle:** nothing runs in Azure when your laptop is off. The free tiers have no idle cost, and Service Bus Basic and Storage cost cents.
4. **Delete when done:** `az group delete -n $RG --yes`, then purge Azure OpenAI and Document Intelligence as in [09 appendix B](09-deploy-to-azure.md#appendix-b--delete-everything).

---

## 4. Troubleshooting (free-tier specific)

The [full troubleshooting table](09-deploy-to-azure.md#troubleshooting) also applies. These are the extra cases:

| Symptom | Cause | Fix |
|---|---|---|
| Search returns **400** mentioning `semantic` | Semantic ranker requested on the Free tier | `AZURE_SEARCH_SEMANTIC_RANKER=false` in `apps/api/.env`, restart the API |
| Documents fail at **indexing** with a quota or storage-limit error | 50 MB Free-tier storage is full | Delete documents, or move to Basic (paid) |
| PDF answers miss content beyond page 2 | Document Intelligence F0 only reads 2 pages | Expected on F0. Use S0 for full documents |
| Sign-in fails: "account does not exist in tenant" or "personal accounts not supported" | Signed in with the personal account | Sign in as the `…onmicrosoft.com` work user (step 1) |
| API logs: `DefaultAzureCredential failed to retrieve a token` | Not logged in, or logged in to another tenant | `az login --tenant $HOME_TENANT_ID` and check `az account show` |
| API logs: 403 from Cosmos, Storage, Search or Service Bus | Your own role missing or not yet applied | Step 10. Wait 10 minutes |
| "Free tier is already used" (Cosmos) or "only one free service" (Search) | One free instance per subscription | Reuse or delete the existing one |

## 5. Moving up to the full deployment later

Nothing is thrown away. To move to [09](09-deploy-to-azure.md), you:

- add managed identities, Container Apps, Container Registry, a Static Web App and monitoring (09 steps 1, 2, 10, 12–14)
- upgrade **AI Search to Basic or Standard** (a new service: the Free tier can't be upgraded in place), recreate the index, set `AZURE_SEARCH_SEMANTIC_RANKER=true`, and re-queue documents to re-index them
- move **Document Intelligence to S0** and **Service Bus to Standard** (a new queue with duplicate detection)
- keep Cosmos DB, Blob Storage, Azure OpenAI and the Entra app registrations as they are, adding the Static Web App URL to the SPA's redirect URIs
