import json
import logging
from typing import Any

from azure.identity.aio import DefaultAzureCredential, get_bearer_token_provider
from openai import AsyncAzureOpenAI

from facility_api.config import Settings

from .base import M, ModelTier

log = logging.getLogger(__name__)
COGNITIVE_SCOPE = "https://cognitiveservices.azure.com/.default"


def _client(settings: Settings, credential: DefaultAzureCredential) -> AsyncAzureOpenAI:
    return AsyncAzureOpenAI(
        azure_endpoint=settings.azure_openai_endpoint,
        api_version=settings.azure_openai_api_version,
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

    async def structured(self, *, system: str, user: str, schema: type[M], tier: ModelTier = "chat") -> M:
        response_format: Any = {
            "type": "json_schema",
            "json_schema": {"name": schema.__name__, "schema": schema.model_json_schema(), "strict": False},
        }
        resp = await self._client.chat.completions.create(
            model=self._deployments[tier],
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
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
