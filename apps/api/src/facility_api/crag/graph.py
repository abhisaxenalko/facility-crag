"""Corrective RAG (CRAG) pipeline as a LangGraph state machine.

[perceive]† → condense → retrieve → grade ─┬─ correct ───────────────────────────────→ refine → generate → verify
                  ├─ ambiguous ─→ external_search* ─────────→ refine
                  └─ incorrect ─→ rewrite → retrieve (once)
                                 └ exhausted → external_search* → refine | insufficient
(* only when the tenant enables external fallback; † only when the user attached photos)

perceive turns photos into a structured ImageObservation (equipment, nameplate, fault codes) that
fills in missing asset fields and enriches the search query. condense rewrites a follow-up into a
self-contained question using the conversation history. After that the pipeline is text-only.
"""

import asyncio
import functools
import logging
from collections.abc import Awaitable, Callable, Sequence
from typing import Any, Literal, TypedDict, cast

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from opentelemetry import trace

from facility_api.config import Settings
from facility_api.llm.base import LLM, ImageInput
from facility_api.retrieval.base import ExternalSearch, KnowledgeStore, Passage, SearchScope
from facility_api.schemas import (
    AssetType,
    Citation,
    CragPath,
    CragStage,
    ImageObservation,
    ResolutionAnswer,
    ResolutionStep,
    Tenant,
    TroubleshootRequest,
)

from . import prompts
from .models import (
    CondensedQuery,
    GeneratedAnswer,
    GradeResult,
    GroundednessResult,
    RefineResult,
    RewriteResult,
    Strip,
)

log = logging.getLogger(__name__)
tracer = trace.get_tracer("facility_api.crag")

Verdict = Literal["correct", "ambiguous", "incorrect"]
Emit = Callable[[CragStage, str | None], Awaitable[None]]


class CragState(TypedDict, total=False):
    tenant: Tenant
    request: TroubleshootRequest
    history: list[tuple[str, str]]  # (question, answer summary), oldest first
    images: list[ImageInput]
    observation: ImageObservation | None
    question: str  # standalone question (after condense)
    asset_type: AssetType | None
    asset_model: str | None
    query: str  # search query (question + observation terms, or a rewrite)
    passages: list[Passage]
    relevant: list[Passage]
    partial: list[Passage]
    verdict: Verdict
    rewrites: int
    external: list[Passage]
    sources: dict[str, Passage]  # citation id -> passage
    strips: list[Strip]
    draft: GeneratedAnswer
    answer: ResolutionAnswer


def _emit(config: RunnableConfig) -> Emit:
    return cast(Emit, (config.get("configurable") or {})["emit"])


def _record(config: RunnableConfig, key: str, value: Any) -> None:
    """Appends to the optional trace collector (evaluation only). A no-op for API requests."""
    trace = (config.get("configurable") or {}).get("trace")
    if trace is not None:
        trace.setdefault(key, []).append(value)


NodeFn = Callable[[CragState, RunnableConfig], Awaitable[CragState]]


def _traced(name: str, fn: NodeFn) -> NodeFn:
    """One OpenTelemetry span per graph node, tagged with the tenant. No prompt text is recorded."""

    @functools.wraps(fn)
    async def node(state: CragState, config: RunnableConfig) -> CragState:
        with tracer.start_as_current_span(f"crag.{name}") as span:
            span.set_attribute("tenant.id", state["tenant"].id)
            return await fn(state, config)

    return node


def _issue(state: CragState) -> str:
    return prompts.issue_block(state["question"], state.get("asset_type"), state.get("asset_model")) + (
        "\n" + prompts.observation_block(state.get("observation")) if state.get("observation") else ""
    )


class CragPipeline:
    GRADE_CONCURRENCY = 8

    def __init__(self, settings: Settings, llm: LLM, store: KnowledgeStore, external: ExternalSearch) -> None:
        self._s = settings
        self._llm = llm
        self._store = store
        self._external = external
        self._graph = self._build()

    async def run(
        self,
        tenant: Tenant,
        request: TroubleshootRequest,
        emit: Emit,
        *,
        history: Sequence[tuple[str, str]] = (),
        images: Sequence[ImageInput] = (),
        trace: dict[str, Any] | None = None,
    ) -> ResolutionAnswer:
        """`trace`, if given, collects intermediate state (retrievals, grades, strips) for evaluation."""
        state: CragState = {
            "tenant": tenant,
            "request": request,
            "history": list(history)[-self._s.history_turns :],
            "images": list(images),
            "observation": None,
            "question": request.question,
            "asset_type": request.asset_type,
            "asset_model": request.asset_model,
            "query": request.question,
            "rewrites": 0,
            "external": [],
        }
        final = await self._graph.ainvoke(
            state, config={"configurable": {"emit": emit, "trace": trace}, "recursion_limit": 25}
        )
        if trace is not None:
            trace["final"] = {
                k: final.get(k) for k in ("question", "query", "rewrites", "verdict", "strips", "sources")
            }
        return cast(ResolutionAnswer, final["answer"])

    # ------------------------------------------------------------------ graph
    def _build(self) -> Any:
        g = StateGraph(CragState)
        nodes: dict[str, NodeFn] = {
            "perceive": self.perceive,
            "condense": self.condense,
            "retrieve": self.retrieve,
            "grade": self.grade,
            "rewrite": self.rewrite,
            "external_search": self.external_search,
            "refine": self.refine,
            "generate": self.generate,
            "verify": self.verify,
            "insufficient": self.insufficient,
        }
        for name, fn in nodes.items():
            g.add_node(name, cast(Any, _traced(name, fn)))

        g.add_conditional_edges(
            START, lambda s: "perceive" if s.get("images") else "condense", ["perceive", "condense"]
        )
        g.add_edge("perceive", "condense")
        g.add_edge("condense", "retrieve")
        g.add_edge("retrieve", "grade")
        g.add_conditional_edges(
            "grade", self.route_after_grade, ["refine", "rewrite", "external_search", "insufficient"]
        )
        g.add_edge("rewrite", "retrieve")
        g.add_edge("external_search", "refine")
        g.add_conditional_edges(
            "refine",
            lambda s: "generate" if s.get("strips") else "insufficient",
            ["generate", "insufficient"],
        )
        g.add_edge("generate", "verify")
        g.add_edge("verify", END)
        g.add_edge("insufficient", END)
        return g.compile()

    def route_after_grade(self, state: CragState) -> str:
        external_ok = state["tenant"].external_fallback_enabled
        match state["verdict"]:
            case "correct":
                return "refine"
            case "ambiguous":
                return "external_search" if external_ok else "refine"
            case "incorrect":
                if state.get("rewrites", 0) < self._s.max_query_rewrites:
                    return "rewrite"
                return "external_search" if external_ok else "insufficient"

    # ------------------------------------------------------------------ nodes
    async def perceive(self, state: CragState, config: RunnableConfig) -> CragState:
        emit = _emit(config)
        n = len(state["images"])
        await emit("perceiving", f"Reading {n} photo{'s' if n > 1 else ''}")
        try:
            obs = await self._llm.structured(
                system=prompts.PERCEIVE_SYSTEM,
                user=prompts.issue_block(
                    state["question"], state.get("asset_type"), state.get("asset_model")
                ),
                schema=ImageObservation,
                images=state["images"],
            )
        except Exception:  # a failed photo read must not fail the answer; carry on text-only
            log.exception("Image perception failed")
            return {"observation": None}
        model = " ".join(x for x in (obs.make, obs.model) if x) or None
        seen = [x for x in (model, ", ".join(obs.error_codes) or None) if x]
        await emit("perceiving", f"Detected {' · '.join(seen)}" if seen else "Photo read")
        return {
            "observation": obs,
            # The user's explicit choices win over what the model saw.
            "asset_type": state.get("asset_type") or obs.equipment_type,
            "asset_model": state.get("asset_model") or model,
        }

    async def condense(self, state: CragState, config: RunnableConfig) -> CragState:
        question = state["question"]
        if state.get("history"):
            await _emit(config)("condensing", "Using the earlier conversation")
            try:
                res = await self._llm.structured(
                    system=prompts.CONDENSE_SYSTEM,
                    user=prompts.history_block(state["history"])
                    + "\n"
                    + prompts.issue_block(question, None, None),
                    schema=CondensedQuery,
                    tier="grader",
                )
                question = res.question.strip() or question
            except Exception:
                log.exception("Condense failed; using the message as-is")
        query = question
        if obs := state.get("observation"):
            terms = [obs.make, obs.model, *obs.error_codes, *obs.visible_issues]
            query = " ".join([question, *(t for t in terms if t)])
        return {"question": question, "query": query}

    async def retrieve(self, state: CragState, config: RunnableConfig) -> CragState:
        again = state.get("rewrites", 0) > 0
        await _emit(config)(
            "retrieving",
            "Searching again with a rewritten query" if again else "Searching your knowledge base",
        )
        req = state["request"]
        passages = await self._store.search(
            state["tenant"],
            state["query"],
            # Only the user's explicit asset type filters; a type inferred from a photo could be wrong.
            SearchScope(site_id=req.site_id, asset_type=req.asset_type),
            self._s.retrieve_top_k,
        )
        _record(config, "retrievals", {"query": state["query"], "passages": passages})
        return {"passages": passages}

    async def grade(self, state: CragState, config: RunnableConfig) -> CragState:
        emit = _emit(config)
        await emit("grading", None)
        issue = _issue(state)
        sem = asyncio.Semaphore(self.GRADE_CONCURRENCY)

        async def grade_one(p: Passage) -> GradeResult:
            async with sem:
                try:
                    return await self._llm.structured(
                        system=prompts.GRADER_SYSTEM,
                        user=f"{issue}\n{prompts.passage_block('p', p)}",
                        schema=GradeResult,
                        tier="grader",
                    )
                except Exception:  # a failed grade must not fail the whole answer
                    log.exception("Grading failed for passage %s", p.id)
                    return GradeResult(relevance="irrelevant", reason="grader error")

        passages = state.get("passages", [])
        grades = await asyncio.gather(*(grade_one(p) for p in passages))
        relevant = [p for p, g in zip(passages, grades, strict=True) if g.relevance == "relevant"]
        partial = [p for p, g in zip(passages, grades, strict=True) if g.relevance == "partial"]
        _record(
            config, "grades", [(p.id, g.relevance, g.reason) for p, g in zip(passages, grades, strict=True)]
        )

        verdict: Verdict
        if len(relevant) >= self._s.min_relevant_docs:
            verdict = "correct"
        elif relevant or partial:
            verdict = "ambiguous"
        else:
            verdict = "incorrect"
        await emit("grading", f"{len(relevant)} of {len(passages)} passages relevant")
        return {"relevant": relevant, "partial": partial, "verdict": verdict}

    async def rewrite(self, state: CragState, config: RunnableConfig) -> CragState:
        await _emit(config)("rewriting", "Rewriting the query with equipment terms")
        res = await self._llm.structured(
            system=prompts.REWRITE_SYSTEM, user=_issue(state), schema=RewriteResult, tier="grader"
        )
        return {"query": res.query or state["query"], "rewrites": state.get("rewrites", 0) + 1}

    async def external_search(self, state: CragState, config: RunnableConfig) -> CragState:
        await _emit(config)("external_search", "Supplementing from external sources")
        try:
            external = await self._external.search(state["query"], 3)
        except Exception:
            log.exception("External search failed")
            external = []
        return {"external": external}

    async def refine(self, state: CragState, config: RunnableConfig) -> CragState:
        await _emit(config)("refining", "Extracting the key procedure steps")
        kept = [*state.get("relevant", []), *state.get("partial", [])]
        sources: dict[str, Passage] = {f"c{i}": p for i, p in enumerate(kept, 1)}
        sources |= {f"e{i}": p for i, p in enumerate(state.get("external", []), 1)}
        if not sources:
            return {"sources": {}, "strips": []}

        user = _issue(state) + "\n" + "\n".join(prompts.passage_block(cid, p) for cid, p in sources.items())
        res = await self._llm.structured(system=prompts.REFINE_SYSTEM, user=user, schema=RefineResult)
        strips = [s for s in res.strips if s.citation_id in sources and s.text.strip()]
        return {"sources": sources, "strips": strips}

    async def generate(self, state: CragState, config: RunnableConfig) -> CragState:
        await _emit(config)("generating", "Writing resolution steps")
        notice = state["tenant"].safety_notice
        user = _issue(state)
        if notice:
            user += f"\n<tenant_safety_policy>{notice}</tenant_safety_policy>"
        user += "\n" + prompts.strips_block(state["strips"])
        draft = await self._llm.structured(
            system=prompts.GENERATE_SYSTEM, user=user, schema=GeneratedAnswer, images=state.get("images", [])
        )
        return {"draft": draft}

    async def verify(self, state: CragState, config: RunnableConfig) -> CragState:
        await _emit(config)("verifying", "Checking that every step is grounded in sources")
        draft, sources = state["draft"], state["sources"]
        check = await self._llm.structured(
            system=prompts.VERIFY_SYSTEM,
            user=prompts.strips_block(state["strips"])
            + "\n"
            + prompts.steps_block([s.instruction for s in draft.steps]),
            schema=GroundednessResult,
            tier="grader",
        )
        unsupported = set(check.unsupported_steps)
        kept = [s for i, s in enumerate(draft.steps, 1) if i not in unsupported]
        if not kept:
            return await self.insufficient(state, config)

        steps = [
            ResolutionStep(
                order=i,
                instruction=s.instruction,
                caution=s.caution,
                citation_ids=[c for c in s.citation_ids if c in sources],
            )
            for i, s in enumerate(kept, 1)
        ]
        used = list(dict.fromkeys(c for s in steps for c in s.citation_ids)) or list(sources)
        citations = [_citation(cid, sources[cid]) for cid in used]
        used_external = any(c.source == "external" for c in citations)
        path: CragPath = "internal_plus_external" if used_external else "internal"

        confidence = {"correct": 0.85, "ambiguous": 0.65, "incorrect": 0.45}[state["verdict"]]
        confidence -= 0.1 * used_external + 0.1 * bool(unsupported)
        return {
            "answer": ResolutionAnswer(
                summary=draft.summary,
                safety_warnings=draft.safety_warnings,
                requires_certified_technician=draft.requires_certified_technician,
                tools_and_parts=draft.tools_and_parts,
                steps=steps,
                verification=draft.verification,
                escalate_if=draft.escalate_if,
                citations=citations,
                crag_path=path,
                confidence=round(max(0.05, min(1.0, confidence)), 2),
                **_context(state),
            )
        }

    async def insufficient(self, state: CragState, config: RunnableConfig) -> CragState:
        notice = state["tenant"].safety_notice
        return {
            "answer": ResolutionAnswer(
                summary=(
                    "I couldn't find reliable guidance for this issue in your organisation's documents, "
                    "so I won't guess at a procedure. Please escalate, or add the equipment manual to the knowledge base."
                ),
                safety_warnings=[
                    w for w in [notice, "Isolate and lock out the equipment before inspection (LOTO)."] if w
                ],
                requires_certified_technician=True,
                tools_and_parts=[],
                steps=[],
                verification=[],
                escalate_if=["Escalate to your supervisor or the equipment OEM"],
                citations=[],
                crag_path="insufficient",
                confidence=0.1,
                **_context(state),
            )
        }


def _context(state: CragState) -> dict[str, Any]:
    q = state["question"]
    return {
        "standalone_question": q if q != state["request"].question else None,
        "observation": state.get("observation"),
    }


def _citation(cid: str, p: Passage) -> Citation:
    snippet = p.content if len(p.content) <= 240 else p.content[:237].rsplit(" ", 1)[0] + "..."
    return Citation(
        id=cid,
        title=p.title,
        source=p.source,
        page=p.page,
        url=p.url,
        snippet=snippet,
        document_id=p.document_id if p.source == "tenant_kb" else None,
    )
