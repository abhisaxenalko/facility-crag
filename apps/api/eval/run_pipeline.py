"""Runs every golden question once through the real CRAG pipeline and saves what it saw and said.

    cd apps/api
    uv run python eval/run_pipeline.py [--tenant mytenant] [--limit N] [--ids q01,q07]

Uses the composition root (facility_api.deps) in APP_MODE=azure with DefaultAzureCredential, the
tenant record from Cosmos, Azure AI Search and Azure OpenAI: the same objects the API uses, without
HTTP, auth or the Content Safety prompt shield (those sit in the router, in front of the pipeline).
All scoring in evaluate.py reads eval/outputs.jsonl, so the pipeline runs once per question.
"""

import argparse
import asyncio
import logging
import subprocess
import sys
import time
from datetime import UTC, datetime
from typing import Any

from common import GOLDEN, OUTPUTS, judge_text, read_jsonl, write_jsonl

from facility_api.config import Settings
from facility_api.deps import build_container
from facility_api.retrieval.base import Passage
from facility_api.schemas import CragStage, TroubleshootRequest


def _passage(p: Passage) -> dict[str, Any]:
    return {
        "id": p.id,
        "title": p.title,
        "content": p.content,
        "score": p.score,
        "page": p.page,
        "source": p.source,
    }


def _git_sha() -> str | None:
    try:
        cmd = ["git", "rev-parse", "--short", "HEAD"]
        out = subprocess.run(cmd, capture_output=True, text=True, check=True)  # noqa: S603, S607
        return out.stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


async def run_one(c: Any, tenant: Any, row: dict[str, Any]) -> dict[str, Any]:
    stages: list[str] = []

    async def emit(stage: CragStage, detail: str | None) -> None:
        stages.append(stage if detail is None else f"{stage}: {detail}")

    trace: dict[str, Any] = {}
    req = TroubleshootRequest(
        question=row["question"], site_id=row.get("site"), asset_type=row.get("asset_type")
    )
    t0 = time.perf_counter()
    try:
        answer = await c.crag.run(tenant, req, emit, trace=trace)
    except Exception as e:  # record and carry on: one failure must not lose the other answers
        logging.exception("Pipeline failed for %s", row["id"])
        return {"id": row["id"], "question": row["question"], "error": f"{type(e).__name__}: {e}"}
    latency = time.perf_counter() - t0

    final = trace.get("final", {})
    retrievals = trace.get("retrievals", [])
    sources: dict[str, Passage] = final.get("sources") or {}
    rewrites = final.get("rewrites") or 0
    ans = answer.model_dump(mode="json", by_alias=False)  # snake_case, as the eval code reads it
    return {
        "id": row["id"],
        "question": row["question"],
        "answer": ans,
        "answer_text": judge_text(ans),
        "crag_path": answer.crag_path,
        "confidence": answer.confidence,
        "verdict": final.get("verdict"),
        "rewrites": rewrites,
        "rewritten_query": final.get("query") if rewrites else None,
        # Final retrieval = the passages the grader/generator actually worked from.
        "retrieved": [_passage(p) for p in retrievals[-1]["passages"]] if retrievals else [],
        "retrievals": [
            {"query": r["query"], "passage_ids": [p.id for p in r["passages"]]} for r in retrievals
        ],
        "first_retrieved": [_passage(p) for p in retrievals[0]["passages"]] if retrievals else [],
        "grades": [
            [{"passage_id": pid, "relevance": rel, "reason": why} for pid, rel, why in g]
            for g in trace.get("grades", [])
        ],
        "sources": {cid: {"passage_id": p.id, "title": p.title} for cid, p in sources.items()},
        "strips": [s.model_dump() for s in final.get("strips") or []],
        "tenant_safety_notice": tenant.safety_notice,
        "stages": stages,
        "latency_s": round(latency, 2),
    }


async def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tenant", default="mytenant")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--ids", default=None, help="comma-separated golden ids")
    args = ap.parse_args()

    settings = Settings()
    if settings.is_local:
        print(
            "APP_MODE is local (fakes). Set APP_MODE=azure in apps/api/.env or the environment.",
            file=sys.stderr,
        )
        return 2
    c = build_container(settings)
    tenant = await c.tenants.get(args.tenant)
    if tenant is None:
        print(f"Tenant {args.tenant!r} not found in Cosmos.", file=sys.stderr)
        return 2

    rows = list(read_jsonl(GOLDEN))
    if args.ids:
        wanted = set(args.ids.split(","))
        rows = [r for r in rows if r["id"] in wanted]
    rows = rows[: args.limit]

    meta = {
        "run_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "git_sha": _git_sha(),
        "tenant": tenant.id,
        "chat_deployment": settings.azure_openai_chat_deployment,
        "grader_deployment": settings.azure_openai_grader_deployment,
        "embedding_deployment": settings.azure_openai_embedding_deployment,
        "search_index": settings.azure_search_index,
        "semantic_ranker": settings.azure_search_semantic_ranker,
        "retrieve_top_k": settings.retrieve_top_k,
        "min_relevant_docs": settings.min_relevant_docs,
        "max_query_rewrites": settings.max_query_rewrites,
    }
    out: list[dict[str, Any]] = []
    try:
        # Sequential on purpose: latencies stay comparable and the free-tier quotas aren't hammered.
        for row in rows:
            rec = await run_one(c, tenant, row)
            rec["meta"] = meta
            out.append(rec)
            status = (
                rec.get("error")
                or f"{rec['crag_path']:<22} conf={rec['confidence']:.2f} {rec['latency_s']:>5.1f}s"
            )
            print(f"{row['id']}  {status}", flush=True)
    finally:
        write_jsonl(OUTPUTS, out)
        for client in getattr(c.store, "_clients", {}).values():
            await client.close()
        await c.credential.close()
    print(f"Wrote {len(out)} rows to {OUTPUTS}")
    return 1 if any("error" in r for r in out) else 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    sys.exit(asyncio.run(main()))
