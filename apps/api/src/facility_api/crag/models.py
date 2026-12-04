"""Structured outputs requested from the LLM at each CRAG step."""

from typing import Literal

from pydantic import BaseModel, Field


class GradeResult(BaseModel):
    relevance: Literal["relevant", "partial", "irrelevant"]
    reason: str = ""


class RewriteResult(BaseModel):
    query: str


class Strip(BaseModel):
    citation_id: str
    text: str


class RefineResult(BaseModel):
    strips: list[Strip] = Field(
        description="Only sentences that help resolve the issue, each tagged with its source id"
    )


class GeneratedStep(BaseModel):
    instruction: str
    caution: str | None = None
    citation_ids: list[str] = []


class GeneratedAnswer(BaseModel):
    summary: str
    safety_warnings: list[str]
    requires_certified_technician: bool
    tools_and_parts: list[str]
    steps: list[GeneratedStep]
    verification: list[str]
    escalate_if: list[str]


class GroundednessResult(BaseModel):
    grounded: bool
    unsupported_steps: list[int] = Field(
        default_factory=list, description="1-based step numbers not supported by sources"
    )


class CondensedQuery(BaseModel):
    question: str = Field(description="The follow-up rewritten as a self-contained question")
