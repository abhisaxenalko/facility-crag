from fastapi import APIRouter

from facility_api.schemas import MeResponse, TenantProfile
from facility_api.security import Ctx

router = APIRouter(tags=["me"])


@router.get("/me", response_model=MeResponse)
async def me(ctx: Ctx) -> MeResponse:
    t = ctx.tenant
    return MeResponse(tenant=TenantProfile.model_validate(t.model_dump()), sites=t.sites)
