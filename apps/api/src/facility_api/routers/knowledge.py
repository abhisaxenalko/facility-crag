import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request, Response, status

from facility_api.ingestion.parsers import SUPPORTED_EXTS, ext_of
from facility_api.schemas import CreateUploadBatchRequest, KnowledgeDocument, Paged, UploadTarget
from facility_api.security import ContainerDep, KnowledgeAdminCtx
from facility_api.storage.blobs import blob_path

router = APIRouter(prefix="/knowledge", tags=["knowledge"])


@router.post("/upload-batches", response_model=list[UploadTarget])
async def create_upload_batch(
    body: CreateUploadBatchRequest, ctx: KnowledgeAdminCtx, c: ContainerDep
) -> list[UploadTarget]:
    s = c.settings
    if len(body.files) > s.max_upload_batch:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"At most {s.max_upload_batch} files per batch")
    tenant_sites = {site.id for site in ctx.tenant.sites}
    if unknown := set(body.site_ids) - tenant_sites:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Unknown sites: {sorted(unknown)}")
    for f in body.files:
        if ext_of(f.file_name) not in SUPPORTED_EXTS:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Unsupported file type: {f.file_name}")
        if f.size_bytes > s.max_upload_bytes:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"File too large: {f.file_name}")

    now = datetime.now(UTC)
    docs, targets = [], []
    for f in body.files:
        doc_id = str(uuid.uuid4())
        path = blob_path(doc_id, f.file_name)
        docs.append(
            KnowledgeDocument(
                id=doc_id,
                tenant_id=ctx.tenant.id,
                file_name=f.file_name,
                content_type=f.content_type,
                size_bytes=f.size_bytes,
                status="uploading",
                asset_types=body.asset_types,
                site_ids=body.site_ids,
                uploaded_at=now,
                uploaded_by=ctx.principal.user_id,
                blob_path=path,
            )
        )
        url = await c.blobs.upload_url(ctx.tenant.id, path, s.upload_sas_minutes)
        targets.append(UploadTarget(client_file_id=f.client_file_id, document_id=doc_id, upload_url=url))
    await c.documents.create_many(docs)
    return targets


@router.post("/documents/{document_id}/complete", status_code=status.HTTP_202_ACCEPTED)
async def complete_upload(document_id: str, ctx: KnowledgeAdminCtx, c: ContainerDep) -> None:
    doc = await c.documents.get(ctx.tenant.id, document_id)  # tenant-scoped lookup: other tenants get 404
    if doc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found")
    if doc.status not in ("uploading", "failed"):
        return  # idempotent
    if not await c.blobs.exists(ctx.tenant.id, doc.blob_path):
        raise HTTPException(status.HTTP_409_CONFLICT, "Upload not found in storage")
    await c.documents.set_status(ctx.tenant.id, document_id, "queued")
    await c.queue.enqueue(ctx.tenant.id, document_id)


@router.get("/documents", response_model=Paged[KnowledgeDocument])
async def list_documents(
    ctx: KnowledgeAdminCtx,
    c: ContainerDep,
    search: Annotated[str | None, Query(max_length=200)] = None,
    continuation_token: Annotated[str | None, Query(alias="continuationToken")] = None,
) -> Paged[KnowledgeDocument]:
    return await c.documents.list(ctx.tenant.id, search=search, continuation_token=continuation_token)


dev_router = APIRouter(prefix="/_dev", tags=["dev"], include_in_schema=False)


@dev_router.put("/blobs/{container}/{path:path}", status_code=status.HTTP_201_CREATED)
async def dev_put_blob(container: str, path: str, request: Request, c: ContainerDep) -> None:
    """Local mode stand-in for a Blob Storage SAS PUT. Never mounted in azure mode."""
    from facility_api.storage.blobs import LocalBlobGateway

    blobs = c.blobs
    assert isinstance(blobs, LocalBlobGateway)
    target = (blobs.root / container / path).resolve()
    if not target.is_relative_to(blobs.root.resolve()):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid path")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(await request.body())


@dev_router.get("/blobs/{container}/{path:path}")
async def dev_get_blob(container: str, path: str, c: ContainerDep) -> Response:
    """Local mode stand-in for a read-SAS URL (page images, illustrations, chat photos)."""
    import mimetypes

    from facility_api.storage.blobs import LocalBlobGateway

    blobs = c.blobs
    assert isinstance(blobs, LocalBlobGateway)
    target = (blobs.root / container / path).resolve()
    if not target.is_relative_to(blobs.root.resolve()) or not target.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    media = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
    return Response(target.read_bytes(), media_type=media)
