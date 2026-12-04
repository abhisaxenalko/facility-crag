import asyncio
import json
import logging
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter
from sse_starlette.sse import EventSourceResponse

from facility_api import assistant
from facility_api.schemas import ConversationTurn, CragStage, GeneratedImage, TroubleshootRequest
from facility_api.security import ContainerDep, RateLimitedCtx
from facility_api.storage.conversations import append_turn, history_pairs, new_conversation

log = logging.getLogger(__name__)
router = APIRouter(tags=["troubleshoot"])

BLOCKED_MESSAGE = "I can't help with that request. Please describe the equipment issue you're working on."


@router.post("/troubleshoot")
async def troubleshoot(req: TroubleshootRequest, ctx: RateLimitedCtx, c: ContainerDep) -> EventSourceResponse:
    """Runs one conversational turn and streams progress as Server-Sent Events.

    Events: session → stage* → final → image? | error (see apps/web/src/api/types.ts StreamEvent).
    Validation that can fail fast (ownership, photos) happens before the stream opens, so the
    client gets a normal HTTP error for it."""
    session_id = req.session_id or str(uuid.uuid4())
    conversation = await assistant.owned_conversation(c, ctx, session_id)
    images = await assistant.load_photos(c, ctx, session_id, req.attachments)
    queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
    log_extra = {"tenant_id": ctx.tenant.id, "correlation_id": ctx.correlation_id}

    async def emit(stage: CragStage, detail: str | None) -> None:
        await queue.put({"type": "stage", "stage": stage, **({"detail": detail} if detail else {})})

    async def run() -> None:
        try:
            verdict = await c.safety.check_prompt(req.question)
            if not verdict.allowed:
                log.warning("Prompt blocked (%s)", verdict.category, extra=log_extra)
                await queue.put({"type": "error", "message": BLOCKED_MESSAGE, "code": "content_blocked"})
                return

            answer = await c.crag.run(
                ctx.tenant, req, emit, history=history_pairs(conversation), images=images
            )
            shown = await assistant.with_image_urls(c, ctx.tenant.id, answer)
            turn_index = len(conversation.turns) if conversation else 0
            await queue.put(
                {
                    "type": "final",
                    "answer": shown.model_dump(mode="json", by_alias=True),
                    "turnIndex": turn_index,
                }
            )

            illustration: tuple[str, GeneratedImage] | None = None
            if assistant.wants_illustration(c, ctx, answer):
                await emit("illustrating", "Drawing an illustration")
                illustration = await assistant.illustrate(c, ctx, session_id, answer)
                if illustration:
                    await queue.put(
                        {"type": "image", "image": illustration[1].model_dump(mode="json", by_alias=True)}
                    )

            conv = conversation or new_conversation(
                ctx.tenant.id, ctx.principal.user_id, session_id, req.question
            )
            append_turn(
                conv,
                ConversationTurn(
                    index=turn_index,
                    question=req.question,
                    input_mode=req.input_mode,
                    attachments=req.attachments,
                    answer=answer,  # stored without signed URLs; they are re-signed on load
                    illustration_path=illustration[0] if illustration else None,
                    at=datetime.now(UTC),
                ),
            )
            await c.conversations.save(conv, c.settings.conversation_ttl_days)
        except Exception:
            log.exception("Turn failed", extra=log_extra)
            await queue.put(
                {"type": "error", "message": f"Something went wrong. Reference: {ctx.correlation_id}"}
            )
        finally:
            await queue.put(None)

    async def events() -> AsyncIterator[dict[str, str]]:
        task = asyncio.create_task(run())
        try:
            yield {"data": json.dumps({"type": "session", "sessionId": session_id})}
            while (item := await queue.get()) is not None:
                yield {"data": json.dumps(item)}
        finally:
            task.cancel()  # client disconnected or stream finished

    return EventSourceResponse(events(), ping=15, headers={"x-correlation-id": ctx.correlation_id})
