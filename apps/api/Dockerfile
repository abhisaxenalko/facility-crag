# syntax=docker/dockerfile:1
FROM python:3.12-slim AS build
# Keep in step with the uv that writes uv.lock (lock revision 5 needs a recent uv).
COPY --from=ghcr.io/astral-sh/uv:0.12 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
RUN uv sync --frozen --no-dev

FROM python:3.12-slim
RUN useradd --create-home --uid 10001 app
WORKDIR /app
COPY --from=build --chown=app /app /app
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 APP_MODE=azure
USER app
EXPOSE 8000
# Same image runs the API (default) or the ingestion worker: `facility-worker`
CMD ["uvicorn", "facility_api.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
