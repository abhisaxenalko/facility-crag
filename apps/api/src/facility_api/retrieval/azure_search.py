"""Azure AI Search knowledge store: hybrid (BM25 + vector), reranked by the semantic ranker when enabled.

Index fields (see infra/search-index.json): id, tenantId (filterable), documentId (filterable),
title, content, page, sourceUri, siteIds (Collection, filterable), assetTypes (Collection, filterable),
contentVector (3072 dims for text-embedding-3-large).
"""

from typing import Any

from azure.core.credentials_async import AsyncTokenCredential
from azure.search.documents.aio import SearchClient
from azure.search.documents.models import VectorizedQuery

from facility_api.config import Settings
from facility_api.llm.base import Embedder
from facility_api.schemas import Tenant

from .base import Chunk, Passage, SearchScope


def odata_str(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def build_filter(tenant: Tenant, scope: SearchScope) -> str:
    """Server-side security filter. tenantId always comes from the resolved tenant, never from client input."""
    parts = [f"tenantId eq {odata_str(tenant.id)}"]
    if scope.site_id:
        parts.append(f"(not siteIds/any() or siteIds/any(s: s eq {odata_str(scope.site_id)}))")
    if scope.asset_type:
        parts.append(f"(not assetTypes/any() or assetTypes/any(a: a eq {odata_str(scope.asset_type)}))")
    return " and ".join(parts)


def ranking_options(settings: Settings) -> dict[str, Any]:
    """Semantic reranking on paid tiers. The Free tier rejects semantic queries, so it can be switched off."""
    if not settings.azure_search_semantic_ranker:
        return {}
    return {"query_type": "semantic", "semantic_configuration_name": settings.azure_search_semantic_config}


class AzureSearchKnowledgeStore:
    def __init__(self, settings: Settings, credential: AsyncTokenCredential, embedder: Embedder) -> None:
        self._settings = settings
        self._credential = credential
        self._embedder = embedder
        self._clients: dict[str, SearchClient] = {}

    def _client(self, tenant: Tenant) -> SearchClient:
        # Pooled tenants share one index (filtered by tenantId). Siloed tenants get their own index.
        index = (
            tenant.search_index
            if tenant.isolation == "siloed" and tenant.search_index
            else self._settings.azure_search_index
        )
        if index not in self._clients:
            self._clients[index] = SearchClient(self._settings.azure_search_endpoint, index, self._credential)
        return self._clients[index]

    async def search(self, tenant: Tenant, query: str, scope: SearchScope, top_k: int) -> list[Passage]:
        [vector] = await self._embedder.embed([query])
        results = await self._client(tenant).search(
            search_text=query,
            vector_queries=[VectorizedQuery(vector=vector, k_nearest_neighbors=50, fields="contentVector")],
            filter=build_filter(tenant, scope),
            **ranking_options(self._settings),
            top=top_k,
            select=["id", "documentId", "title", "content", "page", "sourceUri"],
        )
        out: list[Passage] = []
        async for r in results:
            out.append(
                Passage(
                    id=r["id"],
                    title=r["title"],
                    content=r["content"],
                    source="tenant_kb",
                    score=float(r.get("@search.reranker_score") or r.get("@search.score") or 0),
                    page=r.get("page"),
                    url=r.get("sourceUri"),
                    document_id=r.get("documentId"),
                )
            )
        return out

    async def upsert(self, tenant: Tenant, chunks: list[Chunk]) -> None:
        docs = []
        for c in chunks:
            if c.tenant_id != tenant.id:
                raise ValueError("Chunk tenant does not match target tenant")
            docs.append(
                {
                    "id": c.id,
                    "tenantId": c.tenant_id,
                    "documentId": c.document_id,
                    "title": c.title,
                    "content": c.content,
                    "page": c.page,
                    "sourceUri": c.source_uri,
                    "siteIds": c.site_ids,
                    "assetTypes": c.asset_types,
                    "contentVector": c.vector,
                }
            )
        client = self._client(tenant)
        for i in range(0, len(docs), 500):  # service limit is 1000 docs / 16 MB per batch
            await client.merge_or_upload_documents(docs[i : i + 500])

    async def delete_document(self, tenant: Tenant, document_id: str) -> None:
        client = self._client(tenant)
        flt = f"tenantId eq {odata_str(tenant.id)} and documentId eq {odata_str(document_id)}"
        ids = [{"id": r["id"]} async for r in await client.search(search_text="*", filter=flt, select=["id"])]
        if ids:
            await client.delete_documents(ids)
