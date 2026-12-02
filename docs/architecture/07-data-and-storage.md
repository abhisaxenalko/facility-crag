# 07 · Data and storage

| Store | Holds | Partitioning / isolation | Status |
|---|---|---|---|
| Cosmos DB (NoSQL), database `facility` | tenants, documents, feedback, 🔜 sessions, 🔜 audit | `/tenantId` (tenants: `/id`) | ✅ repositories |
| Blob Storage | raw uploaded files, 🔜 parsed artefacts | container per tenant `t-{tenantId}` | ✅ |
| Azure AI Search | chunks + vectors | `tenantId` filter (pooled) or index per tenant (siloed) | ✅ adapter, 🔜 index as code |
| Service Bus | ingestion work items | message per document | ✅ |

---

## 1. Cosmos DB model

```mermaid
erDiagram
    TENANTS ||--o{ DOCUMENTS : "owns"
    TENANTS ||--o{ FEEDBACK : "owns"
    TENANTS ||--o{ SESSIONS : "owns (planned)"
    SESSIONS ||--o{ FEEDBACK : "rated by"
    DOCUMENTS ||--o{ CHUNKS : "indexed as (AI Search)"

    TENANTS {
        string id PK "partition key"
        string name
        string[] entraTenantIds
        string plan
        bool externalFallbackEnabled
        string safetyNotice
        object[] sites
        string isolation
        string searchIndex
    }
    DOCUMENTS {
        string id PK
        string tenantId "partition key"
        string fileName
        string contentType
        int sizeBytes
        string status
        string[] assetTypes
        string[] siteIds
        datetime uploadedAt
        string uploadedBy
        string blobPath
        string error
        int chunkCount
    }
    FEEDBACK {
        string id PK
        string tenantId "partition key"
        string userId
        string sessionId
        bool helpful
        string outcome
        string comment
        datetime at
    }
    SESSIONS {
        string id PK
        string tenantId "partition key"
        string userId
        object request
        object answer
        string cragPath
        float confidence
        datetime createdAt
    }
    CHUNKS {
        string id PK
        string tenantId
        string documentId FK
        string content
        float[] contentVector
    }
```

| Container | Partition key | Main queries | Notes |
|---|---|---|---|
| `tenants` | `/id` | by `entraTenantIds` (cached in-process), point read by `id` | Small and hot |
| `documents` | `/tenantId` | point read; list ordered by `uploadedAt DESC`, name `CONTAINS` | Status updated with **patch** operations |
| `feedback` | `/tenantId` | analytics by tenant and outcome | Append-only |
| `sessions` 🔜 | `/tenantId` (consider hierarchical `/tenantId/userId`) | history per user | TTL by tenant policy |
| `audit` 🔜 | `/tenantId` | compliance export | Who uploaded, deleted or changed roles |

**Why `/tenantId`?** Every API query already has the tenant, so queries are single-partition (cheap and fast) and tenant offboarding is a partition delete. Very large tenants can move to hierarchical partition keys (`/tenantId/…`) to get past the 20 GB logical-partition limit.

## 2. Blob layout

```
storage account (HNS off, versioning + soft delete on)
├── t-contoso/
│   └── raw/
│       ├── 3f1c…/SOP-114 Split System First Response.pdf
│       ├── 9a77…/manuals/Chiller PM checklist.xlsx      ← folder path kept
│       └── c210…/AHU-3 wiring diagram.jpg
└── t-fabrikam/
    └── raw/…
```

- `blob_path(documentId, fileName)` sanitises the name (drops unsafe characters and `..`) and limits it to 300 characters.
- The container name is derived from the tenant ID (`t-` + lowercase, `[a-z0-9-]`, ≤ 63 characters).
- 🔜 Lifecycle policy: move `raw/` to the Cool tier after 30 days. Purge on tenant offboarding.

## 3. Data flow by store

```mermaid
flowchart LR
    up["Upload"] -->|metadata| D[("documents")]
    up -->|bytes| B[("blob raw/")]
    B --> W["worker"] --> I[("search chunks")]
    W -->|status| D
    ask["Troubleshoot"] --> I
    ask -.->|"🔜 persist"| S[("sessions")]
    fb["Feedback"] --> F[("feedback")]
    me["/me + auth"] --> T[("tenants")]
```

## 4. Retention, privacy and deletion

| Data | Default | Notes |
|---|---|---|
| Raw files | Kept until deleted by an admin | Blob soft delete for 14 days |
| Chunks | Removed with the document (`delete_document`) | Deterministic IDs, so nothing is orphaned |
| Sessions 🔜 | 365 days (configurable per tenant) | Questions may mention people or locations. Not used for model training |
| Feedback | Kept for analytics | Free-text comment capped at 2,000 characters |
| Logs | 30–90 days in Log Analytics | Prompts and answers are **not** logged by default. Only IDs, stages, timings and token counts |

Tenant offboarding (🔜): delete the Cosmos partitions, the blob container, and the search documents (or drop the index) for that tenant. Revoke the Enterprise App. Record it in the audit log.

## 5. Backup and DR

| Store | Mechanism |
|---|---|
| Cosmos DB | Continuous backup (point-in-time restore, 30 days) |
| Blob | Versioning, soft delete, GRS/GZRS for production |
| AI Search | Rebuildable from Blob + Cosmos by re-queuing documents (the pipeline is idempotent) |
| Config | Bicep IaC in git 🔜 |
