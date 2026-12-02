from fastapi import APIRouter, status

from facility_api.schemas import FeedbackRequest
from facility_api.security import ContainerDep, Ctx

router = APIRouter(tags=["feedback"])


@router.post("/feedback", status_code=status.HTTP_204_NO_CONTENT)
async def feedback(body: FeedbackRequest, ctx: Ctx, c: ContainerDep) -> None:
    await c.feedback.add(ctx.tenant.id, ctx.principal.user_id, body)
