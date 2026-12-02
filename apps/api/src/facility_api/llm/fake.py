"""Deterministic offline LLM for local development and tests.

It reads the tagged prompt sections built in crag/prompts.py, so the full CRAG graph runs
end to end without Azure OpenAI. It is not meant to produce good answers."""

import re
from html import unescape

from pydantic import BaseModel

from facility_api.crag.models import (
    GeneratedAnswer,
    GeneratedStep,
    GradeResult,
    GroundednessResult,
    RefineResult,
    RewriteResult,
    Strip,
)
from facility_api.retrieval.memory import tokens

from .base import M, ModelTier

_TAG = re.compile(r"<(question|passage|strip)([^>]*)>(.*?)</\1>", re.S)
_ATTR = re.compile(r'(\w+)="([^"]*)"')
_SENT = re.compile(r"(?<=[.!?])\s+")
_SAFETY = re.compile(r"\b(isolate|lock|loto|ppe|discharge|certified|hazard|caution|danger)\b", re.I)


def _sections(text: str) -> list[tuple[str, dict[str, str], str]]:
    return [(m[1], dict(_ATTR.findall(m[2])), unescape(m[3]).strip()) for m in _TAG.finditer(text)]


class FakeLLM:
    async def structured(self, *, system: str, user: str, schema: type[M], tier: ModelTier = "chat") -> M:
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
        else:
            raise NotImplementedError(f"FakeLLM has no rule for {schema.__name__}")
        return schema.model_validate(result.model_dump())


class FakeEmbedder:
    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [[float(len(t) % 7), float(len(t) % 11), 1.0] for t in texts]
