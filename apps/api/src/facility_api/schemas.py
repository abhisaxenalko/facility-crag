"""API DTOs. Source of truth for apps/web/src/api/types.ts (camelCase on the wire)."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel


class ApiModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, serialize_by_alias=True)


AppRole = Literal["Technician", "Supervisor", "KnowledgeAdmin", "TenantAdmin"]
AssetType = Literal[
    "hvac_split", "hvac_vrf", "chiller", "ahu", "boiler", "electrical", "plumbing", "lift", "other"
]
CragStage = Literal[
    "retrieving", "grading", "refining", "rewriting", "external_search", "generating", "verifying"
]
CragPath = Literal["internal", "internal_plus_external", "insufficient"]
IngestionStatus = Literal["uploading", "queued", "parsing", "indexing", "ready", "failed"]


# ---------- tenancy ----------
class Site(ApiModel):
    id: str
    name: str


class TenantProfile(ApiModel):
    id: str
    name: str
    plan: Literal["standard", "premium"] = "standard"
    external_fallback_enabled: bool = False
    safety_notice: str | None = None


class Tenant(TenantProfile):
    """Internal tenant record (Cosmos `tenants` container). Not all fields go to clients."""

    entra_tenant_ids: list[str]
    sites: list[Site] = []
    isolation: Literal["pooled", "siloed"] = "pooled"
    search_index: str | None = None  # set when isolation == "siloed"


class MeResponse(ApiModel):
    tenant: TenantProfile
    sites: list[Site]


# ---------- troubleshoot ----------
class TroubleshootRequest(ApiModel):
    session_id: str | None = None
    question: Annotated[str, Field(min_length=3, max_length=4000)]
    site_id: str | None = None
    asset_type: AssetType | None = None
    asset_model: Annotated[str | None, Field(max_length=200)] = None


class Citation(ApiModel):
    id: str
    title: str
    source: Literal["tenant_kb", "external"]
    page: int | None = None
    url: str | None = None
    snippet: str


class ResolutionStep(ApiModel):
    order: int
    instruction: str
    caution: str | None = None
    citation_ids: list[str] = []


class ResolutionAnswer(ApiModel):
    summary: str
    safety_warnings: list[str]
    requires_certified_technician: bool
    tools_and_parts: list[str]
    steps: list[ResolutionStep]
    verification: list[str]
    escalate_if: list[str]
    citations: list[Citation]
    crag_path: CragPath
    confidence: Annotated[float, Field(ge=0, le=1)]


# ---------- feedback ----------
class FeedbackRequest(ApiModel):
    session_id: str
    helpful: bool | None = None
    outcome: Literal["fixed", "not_fixed", "escalated"] | None = None
    comment: Annotated[str | None, Field(max_length=2000)] = None


# ---------- knowledge ingestion ----------
class UploadFileSpec(ApiModel):
    client_file_id: str
    file_name: Annotated[str, Field(min_length=1, max_length=1024)]
    content_type: str
    size_bytes: Annotated[int, Field(gt=0)]


class CreateUploadBatchRequest(ApiModel):
    files: Annotated[list[UploadFileSpec], Field(min_length=1)]
    asset_types: list[AssetType] = []
    site_ids: list[str] = []


class UploadTarget(ApiModel):
    client_file_id: str
    document_id: str
    upload_url: str


class KnowledgeDocument(ApiModel):
    id: str
    tenant_id: str = Field(exclude=True)
    file_name: str
    content_type: str
    size_bytes: int
    status: IngestionStatus
    asset_types: list[AssetType] = []
    site_ids: list[str] = []
    uploaded_at: datetime
    uploaded_by: str = Field(exclude=True, default="")
    blob_path: str = Field(exclude=True, default="")
    error: str | None = None
    chunk_count: int | None = None


class Paged[T](ApiModel):
    items: list[T]
    continuation_token: str | None = None
    total_count: int | None = None
