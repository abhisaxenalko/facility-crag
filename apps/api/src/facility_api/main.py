import logging
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from facility_api.config import Settings, get_settings
from facility_api.deps import build_container
from facility_api.routers import chat, feedback, knowledge, me, speech, troubleshoot

log = logging.getLogger("facility_api")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    if settings.applicationinsights_connection_string:
        from azure.monitor.opentelemetry import configure_azure_monitor

        configure_azure_monitor(connection_string=settings.applicationinsights_connection_string)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.container = build_container(settings)
        log.info("FacilityAssist API started in %s mode", settings.app_mode)
        yield

    app = FastAPI(
        title="FacilityAssist API",
        version="0.2.0",
        lifespan=lifespan,
        docs_url="/api/docs" if settings.is_local else None,
        openapi_url="/api/openapi.json" if settings.is_local else None,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST", "PUT"],
        allow_headers=["Authorization", "Content-Type", "x-correlation-id"],
        expose_headers=["x-correlation-id"],
    )

    @app.middleware("http")
    async def correlation(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        cid = request.headers.get("x-correlation-id") or str(uuid.uuid4())
        request.state.correlation_id = cid[:64]
        response = await call_next(request)
        response.headers["x-correlation-id"] = request.state.correlation_id
        return response

    for r in (me.router, troubleshoot.router, chat.router, speech.router, feedback.router, knowledge.router):
        app.include_router(r, prefix="/api")
    if settings.is_local:
        app.include_router(knowledge.dev_router, prefix="/api")

    @app.get("/healthz", include_in_schema=False)
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    return app


def run() -> None:
    import uvicorn

    uvicorn.run(
        "facility_api.main:create_app",
        factory=True,
        host="0.0.0.0",  # noqa: S104 (container ingress)
        port=8000,
        reload=get_settings().is_local,
    )
