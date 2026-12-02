from dataclasses import dataclass, field
from typing import Literal, Protocol

from facility_api.schemas import AssetType, Tenant


@dataclass(slots=True)
class Chunk:
    """A searchable unit stored in the index. `tenant_id` is always set by the server."""

    id: str
    tenant_id: str
    document_id: str
    title: str
    content: str
    page: int | None = None
    source_uri: str | None = None
    site_ids: list[str] = field(default_factory=list)  # empty = all sites
    asset_types: list[AssetType] = field(default_factory=list)
    vector: list[float] | None = None


@dataclass(slots=True)
class Passage:
    id: str
    title: str
    content: str
    source: Literal["tenant_kb", "external"]
    score: float = 0.0
    page: int | None = None
    url: str | None = None
    document_id: str | None = None


@dataclass(slots=True)
class SearchScope:
    site_id: str | None = None
    asset_type: AssetType | None = None


class KnowledgeStore(Protocol):
    async def search(self, tenant: Tenant, query: str, scope: SearchScope, top_k: int) -> list[Passage]: ...
    async def upsert(self, tenant: Tenant, chunks: list[Chunk]) -> None: ...
    async def delete_document(self, tenant: Tenant, document_id: str) -> None: ...


class ExternalSearch(Protocol):
    async def search(self, query: str, top_k: int) -> list[Passage]: ...
