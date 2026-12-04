"""Offline speech for local mode and tests."""

import io
import math
import struct
import wave

from .base import SynthesizedAudio

FAKE_TRANSCRIPT = "The AC is running but not cooling and the coil is iced up"


class FakeSpeechService:
    async def transcribe(self, audio: bytes, file_name: str, locale: str, phrases: list[str]) -> str:
        return FAKE_TRANSCRIPT if audio else ""

    async def synthesize(self, ssml: str) -> SynthesizedAudio:
        """A short two-tone chime: proves the audio path works end to end without Azure."""
        rate = 16000
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            frames = b"".join(
                struct.pack(
                    "<h", int(6000 * math.sin(2 * math.pi * (660 if i < rate // 4 else 880) * i / rate))
                )
                for i in range(rate // 2)
            )
            w.writeframes(frames)
        return SynthesizedAudio(buf.getvalue(), "audio/wav")
