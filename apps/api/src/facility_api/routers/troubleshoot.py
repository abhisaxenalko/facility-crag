import asyncio
import json
import logging
import uuid
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter
from sse_starlette.sse import EventSourceResponse

from facility_api.schemas import CragStage, TroubleshootRequest
from facility_api.security import ContainerDep, Ctx

log = logging.getLogger(__name__)
router = APIRouter(tags=["troubleshoot"])


@router.post("/troubleshoot")
async def troubleshoot(req: TroubleshootRequest, ctx: Ctx, c: ContainerDep) -> EventSourceResponse:
    """Runs the CRAG pipeline and streams progress as Server-Sent Events.

    Events: session → stage* → final | error (see apps/web/src/api/types.ts StreamEvent)."""
    session_id = req.session_id or str(uuid.uuid4())
    queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()

    async def emit(stage: CragStage, detail: str | None) -> None:
        await queue.put({"type": "stage", "stage": stage, **({"detail": detail} if detail else {})})

    async def run() -> None:
        try:
            # TODO(Phase 5): Azure AI Content Safety Prompt Shields on req.question before retrieval.
            answer = await c.crag.run(ctx.tenant, req, emit)
            await queue.put({"type": "final", "answer": answer.model_dump(mode="json", by_alias=True)})
        except Exception:
            log.exception(
                "CRAG run failed", extra={"tenant_id": ctx.tenant.id, "correlation_id": ctx.correlation_id}
            )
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
