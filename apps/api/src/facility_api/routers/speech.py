"""Voice in and out. Audio passes through the API (not a browser SDK key) so there are no
secrets in the browser, authorization and limits live in one place, and Speech can sit behind
a private endpoint. Audio is never stored: it is transcribed in memory and discarded."""

import logging
from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, Response, UploadFile, status

from facility_api import assistant
from facility_api.schemas import SynthesizeRequest, TranscriptionResponse
from facility_api.security import ContainerDep, RateLimitedCtx
from facility_api.speech.base import SpeechError
from facility_api.speech.script import answer_ssml

log = logging.getLogger(__name__)
router = APIRouter(prefix="/speech", tags=["speech"])

AUDIO_TYPES = ("audio/webm", "audio/ogg", "audio/wav", "audio/x-wav", "audio/mpeg", "audio/mp4", "audio/aac")
BASE_PHRASES = [
    "LOTO",
    "lockout tagout",
    "evaporator coil",
    "condenser",
    "capacitor",
    "compressor",
    "R-32",
    "R-410A",
]


@router.post("/transcribe", response_model=TranscriptionResponse)
async def transcribe(
    ctx: RateLimitedCtx,
    c: ContainerDep,
    audio: Annotated[UploadFile, File()],
    locale: Annotated[str | None, Form(pattern=r"^[a-z]{2}-[A-Z]{2}$")] = None,
) -> TranscriptionResponse:
    content_type = (audio.content_type or "").split(";")[0]
    if content_type not in AUDIO_TYPES:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Unsupported audio format")
    data = await audio.read(c.settings.max_audio_bytes + 1)
    if len(data) > c.settings.max_audio_bytes:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "Recording is too long")
    if not data:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Empty recording")

    loc = locale or ctx.tenant.speech_locale
    phrases = [*ctx.tenant.speech_phrases, *(s.name for s in ctx.tenant.sites), *BASE_PHRASES]
    try:
        text = await c.speech.transcribe(data, audio.filename or "audio.webm", loc, phrases)
    except SpeechError as e:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Speech recognition is unavailable") from e
    log.info("Transcribed %d bytes to %d chars", len(data), len(text), extra={"tenant_id": ctx.tenant.id})
    # The transcript is shown to the user to confirm, then sent as a normal message, where
    # Prompt Shields and moderation run. Nothing is executed on the raw transcript.
    return TranscriptionResponse(text=text, locale=loc)


@router.post("/synthesize")
async def synthesize(body: SynthesizeRequest, ctx: RateLimitedCtx, c: ContainerDep) -> Response:
    conv = await assistant.owned_conversation(c, ctx, body.session_id)
    turn = next((t for t in conv.turns if t.index == body.turn_index), None) if conv else None
    if turn is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Answer not found")
    ssml = answer_ssml(turn.answer, ctx.tenant.speech_voice, ctx.tenant.speech_locale)
    try:
        audio = await c.speech.synthesize(ssml)
    except SpeechError as e:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Speech synthesis is unavailable") from e
    return Response(
        audio.data, media_type=audio.media_type, headers={"Cache-Control": "private, max-age=600"}
    )
