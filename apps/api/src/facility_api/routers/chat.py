"""Chat photo uploads and conversation history."""

import uuid

from fastapi import APIRouter, HTTPException, status

from facility_api import assistant
from facility_api.schemas import ChatUploadRequest, ChatUploadResponse, ChatUploadTarget, Conversation
from facility_api.security import ContainerDep, Ctx, RateLimitedCtx, SessionIdPath
from facility_api.storage.blobs import chat_image_path

router = APIRouter(tags=["chat"])


@router.post("/chat/uploads", response_model=ChatUploadResponse)
async def create_chat_uploads(
    body: ChatUploadRequest, ctx: RateLimitedCtx, c: ContainerDep
) -> ChatUploadResponse:
    """Write-only, single-blob, short-lived upload URLs for photos. Any signed-in user may call it;
    the path embeds the user and session, which is how ownership is checked later."""
    s = c.settings
    if any(f.size_bytes > s.max_chat_image_bytes for f in body.files):
        raise HTTPException(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            f"Photos must be under {s.max_chat_image_bytes // 2**20} MB",
        )
    session_id = body.session_id or str(uuid.uuid4())
    await assistant.owned_conversation(c, ctx, session_id)
    targets = []
    for f in body.files:
        path = chat_image_path(ctx.principal.user_id, session_id, f.content_type)
        url = await c.blobs.upload_url(ctx.tenant.id, path, s.chat_upload_sas_minutes)
        targets.append(ChatUploadTarget(blob_path=path, upload_url=url))
    return ChatUploadResponse(session_id=session_id, targets=targets)


@router.get("/conversations/{session_id}", response_model=Conversation)
async def get_conversation(session_id: SessionIdPath, ctx: Ctx, c: ContainerDep) -> Conversation:
    conv = await assistant.owned_conversation(c, ctx, session_id)
    if conv is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation not found")
    return await assistant.with_signed_urls(c, conv)
