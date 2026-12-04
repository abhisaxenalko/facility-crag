"""Chat-turn helpers shared by the routers: ownership checks, photo intake, signing image URLs
and the optional illustration. Kept out of the routers so the rules are in one place."""

import asyncio
import logging

from fastapi import HTTPException, status

from facility_api.crag import prompts
from facility_api.deps import Container
from facility_api.imaging.images import InvalidImage, sanitize_photo
from facility_api.llm.base import ImageInput
from facility_api.schemas import Attachment, Conversation, GeneratedImage, ResolutionAnswer
from facility_api.storage.blobs import chat_prefix, generated_image_path, page_image_path
from facility_api.tenancy.context import RequestContext

log = logging.getLogger(__name__)
ILLUSTRATION_CAPTION = "AI-generated illustration for orientation only. Follow the cited manual pages."


async def owned_conversation(c: Container, ctx: RequestContext, session_id: str) -> Conversation | None:
    """The caller's conversation, None if it doesn't exist yet. Someone else's → 404 (not 403,
    so session ids can't be probed)."""
    conv = await c.conversations.get(ctx.tenant.id, session_id)
    if conv is not None and conv.user_id != ctx.principal.user_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation not found")
    return conv


async def load_photos(
    c: Container, ctx: RequestContext, session_id: str, attachments: list[Attachment]
) -> list[ImageInput]:
    """Reads, validates, sanitises and moderates photos the caller uploaded for this session."""
    prefix = chat_prefix(ctx.principal.user_id, session_id)
    images: list[ImageInput] = []
    for a in attachments:
        # Ownership by path: only blobs under the caller's own session prefix can be referenced,
        # so one user can never pull another user's (or tenant's) photo into their answer.
        if not a.blob_path.startswith(prefix) or ".." in a.blob_path:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Attachment does not belong to this session")
        if not await c.blobs.exists(ctx.tenant.id, a.blob_path):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Attachment not uploaded")
        raw = await c.blobs.read(ctx.tenant.id, a.blob_path)
        if len(raw) > c.settings.max_chat_image_bytes:
            raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "Photo is too large")
        try:
            clean = await asyncio.to_thread(sanitize_photo, raw)
        except InvalidImage as e:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Attachment is not a supported image") from e
        verdict = await c.safety.check_image(clean)
        if not verdict.allowed:
            log.warning("Photo blocked", extra={"tenant_id": ctx.tenant.id, "category": verdict.category})
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "This photo can't be processed")
        # Keep only the sanitised copy (no EXIF/GPS) in storage.
        await c.blobs.write(ctx.tenant.id, a.blob_path, clean, "image/jpeg")
        images.append(ImageInput(clean, "image/jpeg"))
    return images


async def with_image_urls(c: Container, tenant_id: str, answer: ResolutionAnswer) -> ResolutionAnswer:
    """Adds short-lived page-image URLs to citations whose source page was rendered."""
    minutes = c.settings.read_sas_minutes

    async def sign(cit_doc: str | None, page: int | None) -> str | None:
        if not cit_doc or not page:
            return None
        path = page_image_path(cit_doc, page)
        return (
            await c.blobs.read_url(tenant_id, path, minutes)
            if await c.blobs.exists(tenant_id, path)
            else None
        )

    urls = await asyncio.gather(*(sign(ct.document_id, ct.page) for ct in answer.citations))
    return answer.model_copy(
        update={
            "citations": [
                ct.model_copy(update={"page_image_url": u})
                for ct, u in zip(answer.citations, urls, strict=True)
            ]
        }
    )


def wants_illustration(c: Container, ctx: RequestContext, answer: ResolutionAnswer) -> bool:
    return (
        ctx.tenant.image_generation_enabled
        and answer.crag_path != "insufficient"
        and bool(answer.steps)
        # Never illustrate high-risk work: a plausible-looking wrong picture is worse than none.
        and not answer.requires_certified_technician
    )


async def illustrate(
    c: Container, ctx: RequestContext, session_id: str, answer: ResolutionAnswer
) -> tuple[str, GeneratedImage] | None:
    subject = answer.observation.description if answer.observation else ""
    subject = (subject + " " + answer.summary).strip()[:400]
    try:
        png = await c.images.generate(prompts.ILLUSTRATE_TEMPLATE.format(subject=subject))
        verdict = await c.safety.check_image(png)
        if not verdict.allowed:
            log.warning("Generated image blocked", extra={"tenant_id": ctx.tenant.id})
            return None
        path = generated_image_path(ctx.principal.user_id, session_id)
        await c.blobs.write(ctx.tenant.id, path, png, "image/png")
        url = await c.blobs.read_url(ctx.tenant.id, path, c.settings.read_sas_minutes)
        return path, GeneratedImage(url=url, caption=ILLUSTRATION_CAPTION)
    except Exception:  # illustrations are optional; never fail the turn for one
        log.exception("Illustration failed", extra={"tenant_id": ctx.tenant.id})
        return None


async def with_signed_urls(c: Container, conv: Conversation) -> Conversation:
    """Re-signs expired image URLs when a stored conversation is loaded."""
    turns = []
    for t in conv.turns:
        answer = await with_image_urls(c, conv.tenant_id, t.answer)
        illustration = None
        if t.illustration_path:
            url = await c.blobs.read_url(conv.tenant_id, t.illustration_path, c.settings.read_sas_minutes)
            illustration = GeneratedImage(url=url, caption=ILLUSTRATION_CAPTION)
        turns.append(t.model_copy(update={"answer": answer, "illustration": illustration}))
    return conv.model_copy(update={"turns": turns})
