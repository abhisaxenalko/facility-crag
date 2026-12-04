from dataclasses import dataclass
from typing import Protocol


class SpeechError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class SynthesizedAudio:
    data: bytes
    media_type: str


class SpeechService(Protocol):
    async def transcribe(self, audio: bytes, file_name: str, locale: str, phrases: list[str]) -> str:
        """Speech to text. `phrases` boosts recognition of equipment models and fault codes."""
        ...

    async def synthesize(self, ssml: str) -> SynthesizedAudio:
        """Text to speech from SSML (voice and locale are in the SSML)."""
        ...
