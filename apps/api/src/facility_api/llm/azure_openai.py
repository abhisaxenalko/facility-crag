import base64
import json
import logging
from collections.abc import Sequence
from typing import Any

from azure.identity.aio import DefaultAzureCredential, get_bearer_token_provider
from openai import AsyncAzureOpenAI

from facility_api.config import Settings

from .base import ImageInput, M, ModelTier

log = logging.getLogger(__name__)
COGNITIVE_SCOPE = "https://cognitiveservices.azure.com/.default"


def _client(
    settings: Settings, credential: DefaultAzureCredential, api_version: str | None = None
) -> AsyncAzureOpenAI:
    return AsyncAzureOpenAI(
        azure_endpoint=settings.azure_openai_endpoint,
        api_version=api_version or settings.azure_openai_api_version,
        azure_ad_token_provider=get_bearer_token_provider(credential, COGNITIVE_SCOPE),
        max_retries=4,  # SDK retries 429/5xx with backoff
        timeout=60,
    )


class AzureOpenAILLM:
    """Azure OpenAI via Entra ID (Managed Identity in Azure, `az login` locally). No API keys."""

    def __init__(self, settings: Settings, credential: DefaultAzureCredential) -> None:
        self._client = _client(settings, credential)
        self._deployments: dict[ModelTier, str] = {
            "chat": settings.azure_openai_chat_deployment,
            "grader": settings.azure_openai_grader_deployment,
        }

    async def structured(
        self,
        *,
        system: str,
        user: str,
        schema: type[M],
        tier: ModelTier = "chat",
        images: Sequence[ImageInput] = (),
    ) -> M:
        response_format: Any = {
            "type": "json_schema",
            "json_schema": {"name": schema.__name__, "schema": schema.model_json_schema(), "strict": False},
        }
        user_content: Any = user
        if images:
            # Vision always goes to the chat tier (gpt-4.1); the mini grader is not used for images.
            tier = "chat"
            user_content = [
                {"type": "text", "text": user},
                *(
                    {"type": "image_url", "image_url": {"url": i.data_url(), "detail": "auto"}}
                    for i in images
                ),
            ]
        resp = await self._client.chat.completions.create(
            model=self._deployments[tier],
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user_content}],
            response_format=response_format,
            temperature=0,
        )
        content = resp.choices[0].message.content or "{}"
        try:
            return schema.model_validate_json(content)
        except ValueError:
            log.warning("LLM returned invalid %s: %s", schema.__name__, content[:500])
            return schema.model_validate(json.loads(content or "{}"))


class AzureOpenAIEmbedder:
    BATCH = 64

    def __init__(self, settings: Settings, credential: DefaultAzureCredential) -> None:
        self._client = _client(settings, credential)
        self._deployment = settings.azure_openai_embedding_deployment

    async def embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for i in range(0, len(texts), self.BATCH):
            resp = await self._client.embeddings.create(
                model=self._deployment, input=texts[i : i + self.BATCH]
            )
            out.extend(d.embedding for d in resp.data)
        return out


class AzureOpenAIImageGenerator:
    """gpt-image-1 on Azure OpenAI. Only used when a tenant opts in to illustrations."""

    def __init__(self, settings: Settings, credential: DefaultAzureCredential) -> None:
        self._client = _client(settings, credential, settings.azure_openai_image_api_version)
        self._deployment = settings.azure_openai_image_deployment

    async def generate(self, prompt: str) -> bytes:
        resp = await self._client.images.generate(
            model=self._deployment, prompt=prompt, size="1024x1024", quality="medium", n=1
        )
        b64 = resp.data[0].b64_json if resp.data else None
        if not b64:
            raise RuntimeError("Image generation returned no image")
        return base64.b64decode(b64)
