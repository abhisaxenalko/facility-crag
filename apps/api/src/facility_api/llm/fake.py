"""Deterministic offline LLM for local development and tests.

It reads the tagged prompt sections built in crag/prompts.py, so the full CRAG graph runs
end to end without Azure OpenAI. It is not meant to produce good answers."""

import io
import re
from collections.abc import Sequence
from html import unescape

from pydantic import BaseModel

from facility_api.crag.models import (
    CondensedQuery,
    GeneratedAnswer,
    GeneratedStep,
    GradeResult,
    GroundednessResult,
    RefineResult,
    RewriteResult,
    Strip,
)
from facility_api.retrieval.memory import tokens
from facility_api.schemas import ImageObservation

from .base import ImageInput, M, ModelTier

_TAG = re.compile(r"<(question|passage|strip|history_question)([^>]*)>(.*?)</\1>", re.S)

# What the fake vision model "sees" in any photo: a split AC nameplate showing a coil-freeze fault.
FAKE_OBSERVATION = ImageObservation(
    equipment_type="hvac_split",
    make="Northwind",
    model="NC-SP24",
    error_codes=["E4"],
    visible_issues=["ice on the evaporator coil"],
    nameplate_text="NORTHWIND NC-SP24 230V 1~ 50Hz R-32",
    description="Indoor unit of a split air conditioner with frost on the evaporator coil.",
)
_ATTR = re.compile(r'(\w+)="([^"]*)"')
_SENT = re.compile(r"(?<=[.!?])\s+")
_SAFETY = re.compile(r"\b(isolate|lock|loto|ppe|discharge|certified|hazard|caution|danger)\b", re.I)


def _sections(text: str) -> list[tuple[str, dict[str, str], str]]:
    return [(m[1], dict(_ATTR.findall(m[2])), unescape(m[3]).strip()) for m in _TAG.finditer(text)]


class FakeLLM:
    async def structured(
        self,
        *,
        system: str,
        user: str,
        schema: type[M],
        tier: ModelTier = "chat",
        images: Sequence[ImageInput] = (),
    ) -> M:
        secs = _sections(user)
        question = next((body for tag, _, body in secs if tag == "question"), "")
        q = set(tokens(question))
        result: BaseModel

        if schema is GradeResult:
            passage = next((body for tag, _, body in secs if tag == "passage"), "")
            overlap = len(q & set(tokens(passage)))
            rel = "relevant" if overlap >= 3 else "partial" if overlap >= 1 else "irrelevant"
            result = GradeResult(relevance=rel, reason=f"{overlap} overlapping terms")
        elif schema is RewriteResult:
            result = RewriteResult(query=f"{question} troubleshooting fault diagnosis")
        elif schema is RefineResult:
            strips: list[Strip] = []
            for tag, attrs, body in secs:
                if tag != "passage":
                    continue
                for s in _SENT.split(body):
                    if q & set(tokens(s)) or _SAFETY.search(s):
                        strips.append(Strip(citation_id=attrs.get("id", ""), text=s))
            result = RefineResult(strips=strips)
        elif schema is GeneratedAnswer:
            strips_ = [(a.get("source", ""), b) for t, a, b in secs if t == "strip"]
            safety = [b for _, b in strips_ if _SAFETY.search(b)]
            steps = [
                GeneratedStep(instruction=b, citation_ids=[cid])
                for cid, b in strips_
                if not _SAFETY.search(b)
            ]
            result = GeneratedAnswer(
                summary=f"Suggested procedure for: {question}"
                if steps
                else "Not enough information in sources.",
                safety_warnings=safety or ["Isolate and lock out the equipment before inspection (LOTO)."],
                requires_certified_technician=any("certified" in s.lower() for s in safety),
                tools_and_parts=["Multimeter", "PPE per site policy"],
                steps=steps[:8],
                verification=["Equipment returns to normal operation with no fault codes"],
                escalate_if=[
                    "Fault persists after these steps",
                    "Any burning smell, leak or tripping breaker",
                ],
            )
        elif schema is GroundednessResult:
            result = GroundednessResult(grounded=True)
        elif schema is CondensedQuery:
            prior = [body for tag, _, body in secs if tag == "history_question"]
            result = CondensedQuery(question=f"{question} (follow-up to: {prior[-1]})" if prior else question)
        elif schema is ImageObservation:
            if not images:
                raise ValueError("ImageObservation requested without images")
            result = FAKE_OBSERVATION
        else:
            raise NotImplementedError(f"FakeLLM has no rule for {schema.__name__}")
        return schema.model_validate(result.model_dump())


class FakeEmbedder:
    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [[float(len(t) % 7), float(len(t) % 11), 1.0] for t in texts]


class FakeImageGenerator:
    """Returns a labelled placeholder PNG so the illustration flow runs offline."""

    async def generate(self, prompt: str) -> bytes:
        from PIL import Image, ImageDraw

        img = Image.new("RGB", (512, 512), (240, 244, 248))
        draw = ImageDraw.Draw(img)
        draw.rectangle((24, 24, 488, 488), outline=(90, 110, 140), width=4)
        draw.text((48, 240), "Illustration placeholder (local mode)", fill=(40, 50, 70))
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()
