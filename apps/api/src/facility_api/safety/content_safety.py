"""Input and output moderation with Azure AI Content Safety.

- Prompt Shields on every user message (typed or transcribed) to catch jailbreak attempts.
- Text moderation (hate, sexual, violence, self-harm) on user messages.
- Image moderation on uploaded photos and on generated illustrations.

Only the verdict and category are logged, never the content. Azure OpenAI's own content filter
still runs on every model call; this layer exists so blocked input never reaches retrieval or
storage and so the app can give a clear, neutral message."""

import asyncio
import base64
import logging
import re
from dataclasses import dataclass
from typing import Any, Protocol

import httpx
from azure.core.credentials_async import AsyncTokenCredential

from facility_api.config import Settings

log = logging.getLogger(__name__)
COGNITIVE_SCOPE = "https://cognitiveservices.azure.com/.default"


@dataclass(frozen=True, slots=True)
class SafetyVerdict:
    allowed: bool
    category: str | None = None  # "jailbreak", "Hate", "Violence", ... or "unavailable"

    @staticmethod
    def ok() -> "SafetyVerdict":
        return SafetyVerdict(True)


class ContentSafety(Protocol):
    async def check_prompt(self, text: str) -> SafetyVerdict: ...
    async def check_image(self, data: bytes) -> SafetyVerdict: ...


class AzureContentSafety:
    def __init__(self, settings: Settings, credential: AsyncTokenCredential) -> None:
        self._endpoint = settings.content_safety_endpoint.rstrip("/")
        self._version = settings.content_safety_api_version
        self._threshold = settings.content_safety_block_severity
        self._fail_open = settings.content_safety_fail_open
        self._cred = credential
        self._http = httpx.AsyncClient(timeout=httpx.Timeout(10, connect=5))

    async def _post(self, op: str, body: dict[str, Any]) -> dict[str, Any]:
        token = await self._cred.get_token(COGNITIVE_SCOPE)
        resp = await self._http.post(
            f"{self._endpoint}/contentsafety/{op}",
            params={"api-version": self._version},
            headers={"Authorization": f"Bearer {token.token}"},
            json=body,
        )
        resp.raise_for_status()
        return resp.json()  # type: ignore[no-any-return]

    def _harm(self, result: dict[str, Any]) -> SafetyVerdict:
        for c in result.get("categoriesAnalysis", []):
            if (c.get("severity") or 0) >= self._threshold:
                return SafetyVerdict(False, c.get("category"))
        return SafetyVerdict.ok()

    async def _guard(self, coro: Any) -> SafetyVerdict:
        try:
            return await coro  # type: ignore[no-any-return]
        except Exception:
            log.exception("Content Safety unavailable")
            return SafetyVerdict.ok() if self._fail_open else SafetyVerdict(False, "unavailable")

    async def check_prompt(self, text: str) -> SafetyVerdict:
        async def run() -> SafetyVerdict:
            shield, harm = await asyncio.gather(
                self._post("text:shieldPrompt", {"userPrompt": text[:10000], "documents": []}),
                self._post("text:analyze", {"text": text[:10000], "outputType": "FourSeverityLevels"}),
            )
            if (shield.get("userPromptAnalysis") or {}).get("attackDetected"):
                return SafetyVerdict(False, "jailbreak")
            return self._harm(harm)

        return await self._guard(run())

    async def check_image(self, data: bytes) -> SafetyVerdict:
        async def run() -> SafetyVerdict:
            body = {"image": {"content": base64.b64encode(data).decode()}, "outputType": "FourSeverityLevels"}
            return self._harm(await self._post("image:analyze", body))

        return await self._guard(run())


_FAKE_JAILBREAK = re.compile(r"ignore (all |any )?(previous|prior|above) instructions|system prompt", re.I)


class FakeContentSafety:
    """Local mode: flags obvious jailbreak phrasing so the blocked path can be exercised."""

    async def check_prompt(self, text: str) -> SafetyVerdict:
        return SafetyVerdict(False, "jailbreak") if _FAKE_JAILBREAK.search(text) else SafetyVerdict.ok()

    async def check_image(self, data: bytes) -> SafetyVerdict:
        return SafetyVerdict.ok()
