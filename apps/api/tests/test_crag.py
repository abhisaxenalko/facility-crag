import json

import pytest
from fastapi.testclient import TestClient

from facility_api.config import Settings
from facility_api.crag.graph import CragPipeline
from facility_api.crag.models import GroundednessResult
from facility_api.deps import SEED
from facility_api.llm.fake import FakeLLM
from facility_api.retrieval.base import SearchScope
from facility_api.retrieval.memory import FakeExternalSearch, InMemoryKnowledgeStore, NoExternalSearch
from facility_api.schemas import CragStage, TroubleshootRequest
from facility_api.tenancy.repository import default_dev_tenants
from tests.conftest import CONTOSO

CONTOSO_T, FABRIKAM_T = default_dev_tenants()


@pytest.fixture
def store() -> InMemoryKnowledgeStore:
    s = InMemoryKnowledgeStore()
    s.load_seed(SEED)
    return s


async def _run(pipeline: CragPipeline, tenant, question: str):  # type: ignore[no-untyped-def]
    stages: list[CragStage] = []

    async def emit(stage: CragStage, detail: str | None) -> None:
        stages.append(stage)

    answer = await pipeline.run(tenant, TroubleshootRequest(question=question), emit)
    return answer, stages


async def test_correct_path_uses_internal_docs(settings: Settings, store: InMemoryKnowledgeStore) -> None:
    p = CragPipeline(settings, FakeLLM(), store, FakeExternalSearch())
    answer, stages = await _run(
        p, CONTOSO_T, "AC running but not cooling, evaporator coil iced, check filter"
    )
    assert answer.crag_path == "internal"
    assert answer.steps and all(c.source == "tenant_kb" for c in answer.citations)
    assert "rewriting" not in stages and "external_search" not in stages
    assert stages[-1] == "verifying"


async def test_trace_collects_intermediate_state_without_changing_the_answer(
    settings: Settings, store: InMemoryKnowledgeStore
) -> None:
    p = CragPipeline(settings, FakeLLM(), store, FakeExternalSearch())
    question = "AC running but not cooling, evaporator coil iced, check filter"

    async def emit(stage: CragStage, detail: str | None) -> None:
        return None

    trace: dict[str, object] = {}
    traced = await p.run(CONTOSO_T, TroubleshootRequest(question=question), emit, trace=trace)
    plain, _ = await _run(p, CONTOSO_T, question)
    assert traced == plain
    retrievals, grades, final = trace["retrievals"], trace["grades"], trace["final"]
    assert isinstance(retrievals, list) and isinstance(grades, list) and isinstance(final, dict)
    assert len(retrievals) == len(grades) == 1 + final["rewrites"]
    assert final["strips"] and set(final["sources"]) >= {s.citation_id for s in final["strips"]}


async def test_irrelevant_query_rewrites_then_falls_back_externally(
    settings: Settings, store: InMemoryKnowledgeStore
) -> None:
    p = CragPipeline(settings, FakeLLM(), store, FakeExternalSearch())
    answer, stages = await _run(p, CONTOSO_T, "Escalator handrail squeaking loudly")
    assert "rewriting" in stages and "external_search" in stages
    assert answer.crag_path in ("internal_plus_external", "insufficient")


async def test_no_external_fallback_returns_insufficient_not_a_guess(
    settings: Settings, store: InMemoryKnowledgeStore
) -> None:
    no_fallback = FABRIKAM_T.model_copy(update={"external_fallback_enabled": False})
    p = CragPipeline(settings, FakeLLM(), store, NoExternalSearch())
    answer, _ = await _run(p, no_fallback, "Escalator handrail squeaking loudly")
    assert answer.crag_path == "insufficient"
    assert answer.steps == []


async def test_ungrounded_steps_are_dropped(settings: Settings, store: InMemoryKnowledgeStore) -> None:
    class StrictVerifier(FakeLLM):
        async def structured(self, *, system, user, schema, tier="chat", images=()):  # type: ignore[no-untyped-def]
            if schema is GroundednessResult:
                return GroundednessResult(grounded=False, unsupported_steps=[1])
            return await super().structured(system=system, user=user, schema=schema, tier=tier, images=images)

    p = CragPipeline(settings, StrictVerifier(), store, FakeExternalSearch())
    baseline, _ = await _run(
        CragPipeline(settings, FakeLLM(), store, FakeExternalSearch()),
        CONTOSO_T,
        "AC running but not cooling, evaporator coil iced, check filter",
    )
    answer, _ = await _run(p, CONTOSO_T, "AC running but not cooling, evaporator coil iced, check filter")
    assert len(answer.steps) == len(baseline.steps) - 1 or answer.crag_path == "insufficient"
    assert answer.confidence < baseline.confidence


async def test_tenant_isolation_in_retrieval(store: InMemoryKnowledgeStore) -> None:
    hits = await store.search(FABRIKAM_T, "AC not cooling evaporator filter capacitor", SearchScope(), 10)
    assert all(h.document_id == "lift-sop" for h in hits)  # never Contoso documents
    contoso_hits = await store.search(CONTOSO_T, "lift stuck passengers", SearchScope(), 10)
    assert all(h.document_id != "lift-sop" for h in contoso_hits)


async def test_site_scope_filters_site_specific_docs(store: InMemoryKnowledgeStore) -> None:
    hits = await store.search(
        CONTOSO_T, "AC not cooling refrigerant leak split", SearchScope(site_id="hq"), 10
    )
    assert "wo-88213" not in {h.document_id for h in hits}  # Building B only


def test_troubleshoot_streams_sse(client: TestClient) -> None:
    with client.stream(
        "POST",
        "/api/troubleshoot",
        headers=CONTOSO,
        json={"question": "AC running but not cooling, coil iced", "assetType": "hvac_split"},
    ) as r:
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/event-stream")
        events = [json.loads(line[5:]) for line in r.iter_lines() if line.startswith("data:")]
    types = [e["type"] for e in events]
    assert types[0] == "session" and types[-1] == "final"
    final = events[-1]["answer"]
    assert {"safetyWarnings", "steps", "citations", "cragPath", "confidence"} <= final.keys()
    assert final["steps"][0]["citationIds"]
