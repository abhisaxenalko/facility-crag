"""Azure AI Speech over REST with Entra ID tokens (no keys).

Entra auth needs the resource's custom subdomain endpoint
(https://<name>.cognitiveservices.azure.com), which is also what a private endpoint resolves.
The REST APIs are used instead of the Speech SDK: turn-based recognition needs no streaming
socket, and httpx keeps the container image small."""

import json
import logging

import httpx
from azure.core.credentials_async import AsyncTokenCredential

from facility_api.config import Settings

from .base import SpeechError, SynthesizedAudio

log = logging.getLogger(__name__)
COGNITIVE_SCOPE = "https://cognitiveservices.azure.com/.default"
OUTPUT_FORMAT = "audio-24khz-48kbitrate-mono-mp3"


class AzureSpeechService:
    def __init__(self, settings: Settings, credential: AsyncTokenCredential) -> None:
        self._endpoint = settings.speech_endpoint.rstrip("/")
        self._stt_version = settings.speech_stt_api_version
        self._cred = credential
        self._http = httpx.AsyncClient(timeout=httpx.Timeout(60, connect=10))

    async def _auth(self) -> dict[str, str]:
        token = await self._cred.get_token(COGNITIVE_SCOPE)
        return {"Authorization": f"Bearer {token.token}"}

    async def transcribe(self, audio: bytes, file_name: str, locale: str, phrases: list[str]) -> str:
        """Fast transcription API: synchronous, faster than real time, supports phrase lists."""
        definition: dict[str, object] = {"locales": [locale], "profanityFilterMode": "Masked"}
        if phrases:
            definition["phraseList"] = {"phrases": phrases[:500]}
        resp = await self._http.post(
            f"{self._endpoint}/speechtotext/transcriptions:transcribe",
            params={"api-version": self._stt_version},
            headers=await self._auth(),
            files={"audio": (file_name, audio), "definition": (None, json.dumps(definition))},
        )
        if resp.status_code >= 400:
            log.warning("Speech transcription failed: %s", resp.status_code)
            raise SpeechError(f"transcription failed ({resp.status_code})")
        phrases_out = resp.json().get("combinedPhrases") or []
        return " ".join(p.get("text", "") for p in phrases_out).strip()

    async def synthesize(self, ssml: str) -> SynthesizedAudio:
        resp = await self._http.post(
            f"{self._endpoint}/tts/cognitiveservices/v1",
            headers={
                **await self._auth(),
                "Content-Type": "application/ssml+xml",
                "X-Microsoft-OutputFormat": OUTPUT_FORMAT,
                "User-Agent": "facility-assist",
            },
            content=ssml.encode("utf-8"),
        )
        if resp.status_code >= 400:
            log.warning("Speech synthesis failed: %s", resp.status_code)
            raise SpeechError(f"synthesis failed ({resp.status_code})")
        return SynthesizedAudio(resp.content, "audio/mpeg")
