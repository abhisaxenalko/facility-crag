import base64
from typing import Any, Protocol

from facility_api.schemas import IngestionStatus, KnowledgeDocument, Paged


class DocumentRepository(Protocol):
    async def create_many(self, docs: list[KnowledgeDocument]) -> None: ...
    async def get(self, tenant_id: str, document_id: str) -> KnowledgeDocument | None: ...
    async def set_status(
        self,
        tenant_id: str,
        document_id: str,
        status: IngestionStatus,
        *,
        error: str | None = None,
        chunk_count: int | None = None,
    ) -> None: ...
    async def list(
        self, tenant_id: str, *, search: str | None, continuation_token: str | None, page_size: int = 100
    ) -> Paged[KnowledgeDocument]: ...


class InMemoryDocumentRepository:
    def __init__(self) -> None:
        self._docs: dict[tuple[str, str], KnowledgeDocument] = {}

    async def create_many(self, docs: list[KnowledgeDocument]) -> None:
        for d in docs:
            self._docs[(d.tenant_id, d.id)] = d

    async def get(self, tenant_id: str, document_id: str) -> KnowledgeDocument | None:
        return self._docs.get((tenant_id, document_id))

    async def set_status(
        self,
        tenant_id: str,
        document_id: str,
        status: IngestionStatus,
        *,
        error: str | None = None,
        chunk_count: int | None = None,
    ) -> None:
        if d := self._docs.get((tenant_id, document_id)):
            self._docs[(tenant_id, document_id)] = d.model_copy(
                update={"status": status, "error": error, "chunk_count": chunk_count or d.chunk_count}
            )

    async def list(
        self, tenant_id: str, *, search: str | None, continuation_token: str | None, page_size: int = 100
    ) -> Paged[KnowledgeDocument]:
        items = sorted(
            (d for (t, _), d in self._docs.items() if t == tenant_id),
            key=lambda d: d.uploaded_at,
            reverse=True,
        )
        if search:
            items = [d for d in items if search.lower() in d.file_name.lower()]
        start = int(base64.urlsafe_b64decode(continuation_token).decode()) if continuation_token else 0
        page = items[start : start + page_size]
        nxt = start + page_size
        token = base64.urlsafe_b64encode(str(nxt).encode()).decode() if nxt < len(items) else None
        return Paged[KnowledgeDocument](items=page, continuation_token=token, total_count=len(items))


class CosmosDocumentRepository:
    """`documents` container, partition key /tenantId. All queries are single-partition."""

    def __init__(self, container: Any) -> None:
        self._c = container

    @staticmethod
    def _to_item(d: KnowledgeDocument) -> dict[str, Any]:
        item = d.model_dump(mode="json", by_alias=True, exclude=set())
        item.update(tenantId=d.tenant_id, uploadedBy=d.uploaded_by, blobPath=d.blob_path)
        return item

    async def create_many(self, docs: list[KnowledgeDocument]) -> None:
        for d in docs:  # TODO: transactional batch per partition for large batches
            await self._c.create_item(self._to_item(d))

    async def get(self, tenant_id: str, document_id: str) -> KnowledgeDocument | None:
        try:
            item = await self._c.read_item(document_id, partition_key=tenant_id)
        except Exception:  # CosmosResourceNotFoundError
            return None
        return KnowledgeDocument.model_validate(item)

    async def set_status(
        self,
        tenant_id: str,
        document_id: str,
        status: IngestionStatus,
        *,
        error: str | None = None,
        chunk_count: int | None = None,
    ) -> None:
        ops: list[dict[str, Any]] = [
            {"op": "set", "path": "/status", "value": status},
            {"op": "set", "path": "/error", "value": error},
        ]
        if chunk_count is not None:
            ops.append({"op": "set", "path": "/chunkCount", "value": chunk_count})
        await self._c.patch_item(document_id, partition_key=tenant_id, patch_operations=ops)

    async def list(
        self, tenant_id: str, *, search: str | None, continuation_token: str | None, page_size: int = 100
    ) -> Paged[KnowledgeDocument]:
        query = "SELECT * FROM d WHERE d.tenantId = @t"
        params: list[dict[str, Any]] = [{"name": "@t", "value": tenant_id}]
        if search:
            query += " AND CONTAINS(d.fileName, @s, true)"
            params.append({"name": "@s", "value": search})
        query += " ORDER BY d.uploadedAt DESC"
        pager = self._c.query_items(
            query, parameters=params, partition_key=tenant_id, max_item_count=page_size
        ).by_page(continuation_token)
        page = await anext(pager, None)
        items = [KnowledgeDocument.model_validate(i) async for i in page] if page is not None else []
        return Paged[KnowledgeDocument](
            items=items, continuation_token=getattr(pager, "continuation_token", None)
        )
