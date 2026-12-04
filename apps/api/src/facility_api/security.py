"""FastAPI dependencies for authentication, tenant resolution and RBAC."""

import uuid
from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import Depends, HTTPException, Path, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from facility_api.auth.entra import AuthError
from facility_api.deps import Container
from facility_api.schemas import AppRole
from facility_api.tenancy.context import RequestContext

bearer = HTTPBearer(auto_error=False)


def get_container(request: Request) -> Container:
    return request.app.state.container  # type: ignore[no-any-return]


ContainerDep = Annotated[Container, Depends(get_container)]


async def get_context(
    request: Request,
    container: ContainerDep,
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> RequestContext:
    if creds is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, "Missing bearer token", headers={"WWW-Authenticate": "Bearer"}
        )
    try:
        principal = await container.tokens.validate(creds.credentials)
    except AuthError as e:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, str(e), headers={"WWW-Authenticate": "Bearer"}
        ) from e

    tenant = await container.tenants.get_by_entra_tenant(principal.entra_tenant_id)
    if tenant is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Organisation is not onboarded to FacilityAssist")

    ctx = RequestContext(principal, tenant, getattr(request.state, "correlation_id", str(uuid.uuid4())))
    request.state.tenant_id = tenant.id  # for logging middleware
    return ctx


Ctx = Annotated[RequestContext, Depends(get_context)]


def require_roles(*roles: AppRole) -> Callable[[RequestContext], Awaitable[RequestContext]]:
    async def check(ctx: Ctx) -> RequestContext:
        if not ctx.principal.has_any(*roles):
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"Requires role: {' or '.join(roles)}")
        return ctx

    return check


KnowledgeAdminCtx = Annotated[RequestContext, Depends(require_roles("KnowledgeAdmin", "TenantAdmin"))]

SessionIdPath = Annotated[str, Path(pattern=r"^[A-Za-z0-9-]{8,64}$")]


async def rate_limited(ctx: Ctx, container: ContainerDep) -> RequestContext:
    if not container.limiter.allow(f"{ctx.tenant.id}:{ctx.principal.user_id}"):
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many requests, please wait a moment",
            headers={"Retry-After": "10"},
        )
    return ctx


RateLimitedCtx = Annotated[RequestContext, Depends(rate_limited)]
