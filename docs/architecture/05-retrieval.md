# 05 · Retrieval and knowledge store (`facility_api/retrieval`)

| Status | Capability |
|---|---|
| ✅ | `KnowledgeStore` port with search, upsert and delete-by-document |
| ✅ | Azure AI Search adapter: hybrid (BM25 + vector) + semantic reranker, server-side security filter |
| ✅ | Pooled (shared index + `tenantId` filter) and siloed (index per tenant) routing |
| ✅ | In-memory adapter (TF-IDF-style keyword scoring, tenant-partitioned) for local mode and tests |
| ✅ | `ExternalSearch` port: no-op (Azure default) and fake (local) |
| 🔜 | Index definition as code, external source (Grounding with Bing / OEM library), scoring profiles (boost SOPs and recent work orders), query-time asset synonyms |

---

## 1. Search request flow (Azure)

```mermaid
flowchart LR
    q["query text<br/>+ SearchScope(site, asset)"] --> emb["Embedder.embed(query)<br/>text-embedding-3-large"]
    q --> flt["build_filter(tenant, scope)"]
    emb --> hy
    flt --> hy
    q --> hy["AI Search query<br/>search_text = query (BM25)<br/>vector_queries = kNN 50 on contentVector<br/>filter = security filter<br/>query_type = semantic"]
    hy --> rrf["Reciprocal Rank Fusion<br/>(BM25 + vector)"]
    rrf --> sem["Semantic reranker<br/>top 50 → reranker score"]
    sem --> top["top_k (8) Passages<br/>id, documentId, title, content, page, sourceUri"]
```

**Where the query text comes from.** It is the *standalone* question from the `condense` node (a follow-up rewritten with the conversation history), plus the make, model and fault codes the `perceive` node read from any photo, or a rewritten query on the second pass. `documentId` and `page` are what the API uses to attach the rendered page image to a citation.

**Why hybrid?** Maintenance text mixes exact tokens such as fault codes (`E5`, `U4`), part numbers and model numbers, which keyword search handles best, with paraphrased symptoms ("not blowing cold"), which vectors handle best. The semantic reranker then orders the fused candidates by meaning.

## 2. Security filter

Built only from server-side values (`retrieval/azure_search.build_filter`). Values are OData-escaped (`'` → `''`).

```
tenantId eq 'contoso'
and (not siteIds/any() or siteIds/any(s: s eq 'hq'))
and (not assetTypes/any() or assetTypes/any(a: a eq 'hvac_split'))
```

| Clause | Meaning |
|---|---|
| `tenantId eq …` | **Always present.** Hard isolation in a pooled index |
| `not siteIds/any() or …` | Documents with no site tags apply to all sites. Tagged documents apply only to their sites |
| `not assetTypes/any() or …` | Same rule for asset types. Only an asset type **the user chose** is used here. A type read from a photo goes into the query text instead, because a wrong guess in a filter would hide the right documents |

## 3. Pooled vs siloed tenants

```mermaid
flowchart TB
    subgraph Pooled["Pooled (default, standard plan)"]
        ix1[("fm-knowledge<br/>all pooled tenants<br/>filter tenantId")]
    end
    subgraph Siloed["Siloed (premium / regulated)"]
        ix2[("fm-knowledge-acme")]
        ix3[("fm-knowledge-globex")]
    end
    req["AzureSearchKnowledgeStore._client(tenant)"] --> c{"tenant.isolation"}
    c -->|pooled| ix1
    c -->|"siloed + searchIndex"| ix2
    c -->|"siloed + searchIndex"| ix3
```

| | Pooled | Siloed |
|---|---|---|
| Cost | Lowest, shared replicas and partitions | Index per tenant (counts toward service index limits) |
| Isolation | Logical (filter) | Physical index boundary, optional separate service |
| Noisy neighbour | Shared QPS | Can be placed on a dedicated service |
| Tenant offboarding | Delete by `tenantId` | Drop the index |

The **security filter is applied in both modes**, as defence in depth.

## 4. Index schema (planned definition)

| Field | Type | Attributes | Purpose |
|---|---|---|---|
| `id` | String | key | `{documentId}-{chunkNo:05d}`, deterministic for idempotent re-indexing |
| `tenantId` | String | filterable | Security filter |
| `documentId` | String | filterable | Delete or replace a document's chunks |
| `title` | String | searchable | File name, semantic title field |
| `content` | String | searchable (en.microsoft analyzer) | Heading path + chunk text, semantic content field |
| `page` | Int32 | retrievable | Citation page |
| `sourceUri` | String | retrievable | Blob path for "open source" |
| `siteIds` | Collection(String) | filterable | Site scoping |
| `assetTypes` | Collection(String) | filterable, facetable | Asset scoping, analytics |
| `contentVector` | Collection(Single), 3072 dims | searchable (HNSW, cosine) | Vector search |

Semantic configuration `default`: title = `title`, content = `content`.

## 5. Local adapter

`InMemoryKnowledgeStore` stores `dict[tenant_id → dict[chunk_id → Chunk]]`, so a search can only ever see the caller's partition. Scoring is term frequency × log-IDF over title and content, with stop words removed. Site and asset scope rules match the Azure filter. It is seeded at startup from `apps/api/seed/knowledge.json` (Contoso HVAC, chiller and AHU documents plus a Fabrikam lift procedure, used by the isolation tests).

## 6. External sources (corrective fallback)

```mermaid
flowchart LR
    crag["CRAG external_search node"] --> port["ExternalSearch.search(query, 3)"]
    port --> a["NoExternalSearch<br/>(Azure default today)"]
    port --> b["FakeExternalSearch<br/>(local)"]
    port -.-> c["🔜 Grounding with Bing<br/>via AI Foundry Agent Service"]
    port -.-> d["🔜 Curated OEM manual library<br/>(shared, read-only index)"]
```

Only used when `tenant.externalFallbackEnabled` is true. External passages are labelled `source = external` and the UI badge then reads "Supplemented with external sources".
