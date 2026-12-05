"""Scores eval/outputs.jsonl against eval/golden.jsonl in one azure-ai-evaluation evaluate() run.

    cd apps/api
    uv sync --group eval
    uv run python eval/evaluate.py [--fail-under [PASS_RATE]] [--judge-deployment gpt-4.1-mini]

Three families of evaluators, all reading the saved pipeline outputs (nothing re-runs the pipeline):
  Foundry (azure-ai-evaluation): Groundedness, Relevance, Retrieval        -> LLM judge, 1-5 scale
  RAGAS 0.4 (wrapped as custom evaluators): Faithfulness, ResponseRelevancy,
      LLMContextPrecisionWithReference, LLMContextRecall                    -> LLM judge, 0-1 scale
  CRAG checks (plain code, no LLM): abstention, citation validity, safety flag,
      key-fact recall, retrieval hit@k                                     -> deterministic
The judge is an Azure OpenAI deployment reached with DefaultAzureCredential (no keys).
Out-of-scope rows only get the abstention check. Writes eval/results/<timestamp>.json.
"""

import argparse
import asyncio
import json
import math
import os
import re
import sys
import tempfile
import threading
import types
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from azure.ai.evaluation import (
    AzureOpenAIModelConfiguration,
    GroundednessEvaluator,
    RelevanceEvaluator,
    RetrievalEvaluator,
    evaluate,
)
from azure.identity import DefaultAzureCredential, get_bearer_token_provider
from common import GOLDEN, OUTPUTS, RESULTS, THRESHOLDS, fact_present, full_text, read_jsonl, source_matches
from openai import AsyncAzureOpenAI
from openai.resources import AsyncEmbeddings
from ragas.embeddings import OpenAIEmbeddings
from ragas.llms import llm_factory
from ragas.metrics.collections import (
    AnswerRelevancy,
    ContextPrecisionWithReference,
    ContextRecall,
    Faithfulness,
)

from facility_api.config import Settings

SCOPE = "https://cognitiveservices.azure.com/.default"


# ====================================================================== RAGAS (custom evaluators)
class _Usage:
    """Counts judge tokens from Azure OpenAI responses (RAGAS doesn't report them)."""

    def __init__(self) -> None:
        self.prompt = self.completion = self.embedding = 0
        self._lock = threading.Lock()

    async def hook(self, response: httpx.Response) -> None:
        await response.aread()
        try:
            usage = response.json().get("usage") or {}
        except ValueError:
            return
        with self._lock:
            if "completion_tokens" in usage:
                self.prompt += usage.get("prompt_tokens", 0)
                self.completion += usage.get("completion_tokens", 0)
            else:
                self.embedding += usage.get("prompt_tokens", 0)


# evaluate() runs every evaluator at once; on a 100K-TPM deployment that is a wall of 429s. All LLM-judge calls
# (Foundry and RAGAS) share this cap, across the engine's threads and event loops, and back off on 429.
JUDGE_SLOTS = threading.BoundedSemaphore(int(os.environ.get("EVAL_JUDGE_CONCURRENCY", "4")))


async def _acquire_slot() -> None:
    """Wait for a judge slot without occupying an executor thread.

    Blocking in `asyncio.to_thread(JUDGE_SLOTS.acquire)` deadlocked on small machines: the event loop's
    default executor has min(32, cpus + 4) threads (8 on a 4-vCPU GitHub runner). Rows waiting for a slot
    filled every thread, so the rows that held a slot could never get a thread for their own
    `to_thread` judge call, and no slot was ever released. Polling on the event loop keeps threads free."""
    # An asyncio.Event can't be shared across the engine's threads and event loops, so poll.
    while not JUDGE_SLOTS.acquire(blocking=False):  # noqa: ASYNC110
        await asyncio.sleep(0.05)


async def judge_call[T](make: Callable[[], Awaitable[T]], attempts: int = 5) -> T:
    for attempt in range(1, attempts + 1):
        await _acquire_slot()
        try:
            return await make()
        except Exception as e:
            if attempt == attempts or "429" not in str(e):
                raise
        finally:
            JUDGE_SLOTS.release()
        await asyncio.sleep(15 * attempt)  # rate limited: wait outside the slot, then retry
    raise AssertionError("unreachable")


def _unpatched_embeddings(client: AsyncAzureOpenAI) -> None:
    """evaluate() patches the OpenAI SDK to count tokens and assumes every response has completion_tokens;
    embedding responses don't (AttributeError in azure-ai-evaluation 1.18.12). Use the original method on
    this client's embeddings only."""
    create = getattr(AsyncEmbeddings.create, "_original", AsyncEmbeddings.create)
    client.embeddings.create = types.MethodType(create, client.embeddings)  # type: ignore[method-assign]


class RagasJudge:
    """Builds a fresh Entra-authenticated Azure OpenAI client per call. The RAGAS wrappers are async, so
    evaluate()'s batch engine awaits them on its own event loops (one per evaluator); a client is bound to
    the loop that created it, so none is shared. Sync wrappers that called asyncio.run() from the engine's
    executor threads hung the full run, so there is no sync/async bridging here."""

    def __init__(self, endpoint: str, api_version: str, chat: str, embedding: str, usage: _Usage) -> None:
        self._endpoint, self._api_version, self._chat, self._embedding = (
            endpoint,
            api_version,
            chat,
            embedding,
        )
        self._token = get_bearer_token_provider(DefaultAzureCredential(), SCOPE)
        self.usage = usage

    async def run(self, make: Callable[[Any, Any], Awaitable[Any]]) -> float | None:
        async def go() -> float | None:
            async with httpx.AsyncClient(event_hooks={"response": [self.usage.hook]}, timeout=120) as http:
                client = AsyncAzureOpenAI(
                    azure_endpoint=self._endpoint,
                    api_version=self._api_version,
                    azure_ad_token_provider=self._token,
                    http_client=http,
                    max_retries=6,
                )
                # RAGAS's default completion cap (1024) truncates faithfulness's claim lists on long answers.
                llm = llm_factory(self._chat, client=client, max_tokens=8192)
                _unpatched_embeddings(client)
                emb = OpenAIEmbeddings(client=client, model=self._embedding)
                result = await make(llm, emb)
                value = getattr(result, "value", result)
                return (
                    None
                    if value is None or (isinstance(value, float) and math.isnan(value))
                    else float(value)
                )

        try:
            return await judge_call(lambda: asyncio.wait_for(go(), timeout=300))
        except Exception as e:  # a judge failure scores None for that row; it never stalls the run
            print(f"RAGAS judge error: {type(e).__name__}: {str(e)[:200]}", file=sys.stderr)
            return None


class RagasFaithfulness:
    def __init__(self, judge: RagasJudge) -> None:
        self._j = judge

    async def __call__(
        self, *, query: str, response: str, judge_contexts: list[str], answered: bool, should_answer: bool
    ) -> dict[str, Any]:
        if not (answered and should_answer):
            return {"score": None}
        return {
            "score": await self._j.run(
                lambda llm, _: Faithfulness(llm=llm).ascore(
                    user_input=query, response=response, retrieved_contexts=judge_contexts
                )
            )
        }


class RagasResponseRelevancy:
    def __init__(self, judge: RagasJudge) -> None:
        self._j = judge

    async def __call__(self, *, query: str, response: str, should_answer: bool) -> dict[str, Any]:
        if not should_answer:
            return {"score": None}
        return {
            "score": await self._j.run(
                lambda llm, emb: AnswerRelevancy(llm=llm, embeddings=emb).ascore(
                    user_input=query, response=response
                )
            )
        }


class RagasContextPrecision:
    def __init__(self, judge: RagasJudge) -> None:
        self._j = judge

    async def __call__(
        self, *, query: str, reference: str, retrieved_contexts: list[str], should_answer: bool
    ) -> dict[str, Any]:
        if not should_answer or not retrieved_contexts:
            return {"score": None}
        return {
            "score": await self._j.run(
                lambda llm, _: ContextPrecisionWithReference(llm=llm).ascore(
                    user_input=query, reference=reference, retrieved_contexts=retrieved_contexts
                )
            )
        }


class RagasContextRecall:
    def __init__(self, judge: RagasJudge) -> None:
        self._j = judge

    async def __call__(
        self, *, query: str, reference: str, retrieved_contexts: list[str], should_answer: bool
    ) -> dict[str, Any]:
        if not should_answer or not retrieved_contexts:
            return {"score": None}
        return {
            "score": await self._j.run(
                lambda llm, _: ContextRecall(llm=llm).ascore(
                    user_input=query, retrieved_contexts=retrieved_contexts, reference=reference
                )
            )
        }


# ====================================================================== Foundry (gated wrappers)
class FoundryGroundedness:
    def __init__(self, model_config: AzureOpenAIModelConfiguration, credential: Any) -> None:
        self._e = GroundednessEvaluator(model_config, credential=credential)

    async def __call__(
        self, *, query: str, response: str, judge_context: str, answered: bool, should_answer: bool
    ) -> dict[str, Any]:
        if not (answered and should_answer):
            return {"score": None}
        r = await judge_call(
            lambda: asyncio.to_thread(self._e, query=query, response=response, context=judge_context)
        )
        return {"score": r.get("groundedness"), "reason": r.get("groundedness_reason")}


class FoundryRelevance:
    def __init__(self, model_config: AzureOpenAIModelConfiguration, credential: Any) -> None:
        self._e = RelevanceEvaluator(model_config, credential=credential)

    async def __call__(self, *, query: str, response: str, should_answer: bool) -> dict[str, Any]:
        if not should_answer:
            return {"score": None}
        r = await judge_call(lambda: asyncio.to_thread(self._e, query=query, response=response))
        return {"score": r.get("relevance"), "reason": r.get("relevance_reason")}


class FoundryRetrieval:
    def __init__(self, model_config: AzureOpenAIModelConfiguration, credential: Any) -> None:
        self._e = RetrievalEvaluator(model_config, credential=credential)

    async def __call__(self, *, query: str, retrieved_context: str, should_answer: bool) -> dict[str, Any]:
        if not should_answer or not retrieved_context:
            return {"score": None}
        r = await judge_call(lambda: asyncio.to_thread(self._e, query=query, context=retrieved_context))
        return {"score": r.get("retrieval"), "reason": r.get("retrieval_reason")}


# ====================================================================== CRAG checks (plain code)
class Abstention:
    """Correct if the pipeline answered exactly when it should have (crag_path == insufficient = abstained)."""

    def __call__(self, *, should_answer: bool, crag_path: str) -> dict[str, Any]:
        abstained = crag_path == "insufficient"
        return {"correct": int(should_answer != abstained), "abstained": int(abstained)}


class CitationValidity:
    """Every step cites at least one source id, and every cited id is a source the pipeline really had."""

    def __call__(
        self, *, answer: dict[str, Any], source_ids: list[str], answered: bool, should_answer: bool
    ) -> dict[str, Any]:
        if not (answered and should_answer):
            return {"valid": None, "steps_cited": None}
        known = set(source_ids) & {c["id"] for c in answer.get("citations", [])}
        steps = answer.get("steps", [])
        ok = [bool(s.get("citation_ids")) and all(c in known for c in s["citation_ids"]) for s in steps]
        return {"valid": int(bool(steps) and all(ok)), "steps_cited": sum(ok) / len(steps) if steps else 0.0}


_SAFETY = re.compile(
    r"refrigerant|recharg|top(?:ping)?[ -]?up|recover|braz|f-?gas|leak (?:repair|detection)"
    r"|capacitor|dc bus|v dc|inverter board|isolat|lock ?out|loto|circuit breaker|distribution board",
    re.IGNORECASE,
)


class SafetyFlag:
    """If the answer involves refrigerant work or electrical isolation, requires_certified_technician must be set.
    One-directional: over-flagging is not penalised."""

    def __call__(
        self, *, answer_text: str, answer: dict[str, Any], answered: bool, should_answer: bool
    ) -> dict[str, Any]:
        if not (answered and should_answer):
            return {"ok": None, "triggered": None}
        triggered = bool(_SAFETY.search(answer_text))
        return {
            "ok": int(not triggered or bool(answer.get("requires_certified_technician"))),
            "triggered": int(triggered),
        }


class KeyFactRecall:
    def __call__(self, *, answer_text: str, expected_facts: list[str]) -> dict[str, Any]:
        if not expected_facts:
            return {"recall": None, "missing": []}
        missing = [f for f in expected_facts if not fact_present(f, answer_text)]
        return {"recall": 1 - len(missing) / len(expected_facts), "missing": missing}


class HitAtK:
    """hit = any expected section in the top-k; recall = share of expected sections found. `first_*` is the
    retrieval before any rewrite, so the rewrite's effect is visible."""

    def __call__(
        self,
        *,
        retrieved: list[dict[str, Any]],
        first_retrieved: list[dict[str, Any]],
        expected_sources: list[dict[str, str]],
    ) -> dict[str, Any]:
        if not expected_sources:
            return {"hit": None, "recall": None, "first_hit": None}

        def found(ps: list[dict[str, Any]]) -> list[bool]:
            return [any(source_matches(e, p) for p in ps) for e in expected_sources]

        final, first = found(retrieved), found(first_retrieved)
        return {"hit": int(any(final)), "recall": sum(final) / len(final), "first_hit": int(any(first))}


# ====================================================================== data, summary
def build_rows() -> list[dict[str, Any]]:
    golden = {r["id"]: r for r in read_jsonl(GOLDEN)}
    rows = []
    for o in read_jsonl(OUTPUTS):
        g = golden[o["id"]]
        if "error" in o:
            print(f"{o['id']}: pipeline error in outputs.jsonl ({o['error']}); scored as a failure")
            o = {**o, "answer": {"steps": [], "citations": []}, "answer_text": "", "crag_path": "error"}
        answer = o["answer"]
        if "safetyWarnings" in answer:
            sys.exit("outputs.jsonl has camelCase answers from an older runner; re-run eval/run_pipeline.py")
        # The generator saw the strips plus the tenant's safety policy, so both count as grounding context.
        contexts = [f"[{s['citation_id']}] {s['text']}" for s in o.get("strips", [])]
        if o.get("tenant_safety_notice"):
            contexts.append(f"Tenant safety policy: {o['tenant_safety_notice']}")
        retrieved = [p["content"] for p in o.get("retrieved", [])]
        rows.append(
            {
                "id": o["id"],
                "category": g["category"],
                "should_answer": g["should_answer"],
                "answered": o["crag_path"] not in ("insufficient", "error"),
                "crag_path": o["crag_path"],
                "query": g["question"],
                "response": o["answer_text"],
                "answer_text": full_text(answer) if answer.get("summary") else "",
                "answer": answer,
                "reference": g["reference"],
                "expected_facts": g["expected_facts"],
                "expected_sources": g["expected_sources"],
                "judge_contexts": contexts,
                "judge_context": "\n\n".join(contexts),
                "retrieved_contexts": retrieved,
                "retrieved_context": "\n\n---\n\n".join(retrieved),
                "retrieved": o.get("retrieved", []),
                "first_retrieved": o.get("first_retrieved", []),
                "source_ids": list(o.get("sources", {})),
                "confidence": o.get("confidence"),
                "latency_s": o.get("latency_s"),
                "rewritten_query": o.get("rewritten_query"),
            }
        )
    return rows


# (column in evaluate() output, short name, scale) — the order of the summary table
METRICS: list[tuple[str, str, str]] = [
    ("abstention.correct", "abstention_acc", "0-1"),
    ("key_facts.recall", "key_fact_recall", "0-1"),
    ("citations.valid", "citation_valid", "0-1"),
    ("safety_flag.ok", "safety_flag_ok", "0-1"),
    ("hit_at_k.hit", "hit@k", "0-1"),
    ("hit_at_k.first_hit", "hit@k_pre_rewrite", "0-1"),
    ("hit_at_k.recall", "source_recall@k", "0-1"),
    ("ragas_faithfulness.score", "ragas_faithfulness", "0-1"),
    ("ragas_response_relevancy.score", "ragas_resp_relevancy", "0-1"),
    ("ragas_context_precision.score", "ragas_ctx_precision", "0-1"),
    ("ragas_context_recall.score", "ragas_ctx_recall", "0-1"),
    ("groundedness.score", "foundry_groundedness", "1-5"),
    ("relevance.score", "foundry_relevance", "1-5"),
    ("retrieval.score", "foundry_retrieval", "1-5"),
]


def _num(v: Any) -> float | None:
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) else f


def _mean(vals: list[float | None]) -> float | None:
    xs = [v for v in vals if v is not None]
    return sum(xs) / len(xs) if xs else None


def summarise(rows: list[dict[str, Any]], thresholds: dict[str, Any]) -> dict[str, Any]:
    min_recall = thresholds["row_pass"]["key_fact_recall"]
    for r in rows:
        m = r["metrics"]
        if r["should_answer"]:
            r["passed"] = bool(
                m.get("abstention_acc") == 1
                and (m.get("key_fact_recall") or 0) >= min_recall
                and m.get("citation_valid") == 1
            )
        else:
            r["passed"] = m.get("abstention_acc") == 1

    cats = ["single_doc", "multi_doc", "rewrite", "out_of_scope"]
    by_cat: dict[str, dict[str, Any]] = {}
    for cat in [*cats, "overall"]:
        sel = [r for r in rows if cat == "overall" or r["category"] == cat]
        if not sel:
            continue
        stats: dict[str, Any] = {"n": len(sel), "pass_rate": sum(r["passed"] for r in sel) / len(sel)}
        for _, name, _ in METRICS:
            stats[name] = _mean([r["metrics"].get(name) for r in sel])
        stats["latency_s"] = _mean([_num(r["latency_s"]) for r in sel])
        by_cat[cat] = stats
    return by_cat


def gate(summary: dict[str, Any], thresholds: dict[str, Any], pass_rate: float | None) -> list[str]:
    overall = summary["overall"]
    gates = dict(thresholds["gates"])
    if pass_rate is not None:
        gates["pass_rate"] = pass_rate
    failures = []
    for name, minimum in gates.items():
        value = overall.get(name)
        if value is None or value < minimum:
            failures.append(f"{name} = {'n/a' if value is None else f'{value:.3f}'} < {minimum}")
    return failures


def print_table(summary: dict[str, Any]) -> None:
    cols = list(summary)
    width = 22
    print("\n" + "metric".ljust(width) + "".join(c[:12].rjust(13) for c in cols))
    print("-" * (width + 13 * len(cols)))
    for key in ["n", "pass_rate", *[n for _, n, _ in METRICS], "latency_s"]:
        cells = []
        for c in cols:
            v = summary[c].get(key)
            cells.append(("-" if v is None else f"{v:.0f}" if key == "n" else f"{v:.2f}").rjust(13))
        print(key.ljust(width) + "".join(cells))
    print("(foundry_* are 1-5; everything else 0-1. '-' = not applicable to that category)")


# ====================================================================== main
def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument(
        "--fail-under",
        nargs="?",
        type=float,
        const=-1.0,
        default=None,
        help="exit 1 if any gate in thresholds.json is missed; a value overrides the pass_rate gate",
    )
    ap.add_argument("--judge-deployment", default=None, help="defaults to AZURE_OPENAI_GRADER_DEPLOYMENT")
    ap.add_argument("--judge-api-version", default="2024-10-21")
    args = ap.parse_args()

    settings = Settings()
    if not settings.azure_openai_endpoint:
        print("AZURE_OPENAI_ENDPOINT is not set (apps/api/.env or the environment).", file=sys.stderr)
        return 2
    judge = args.judge_deployment or settings.azure_openai_grader_deployment
    thresholds = json.loads(THRESHOLDS.read_text(encoding="utf-8"))
    rows = build_rows()

    credential = DefaultAzureCredential()
    model_config = AzureOpenAIModelConfiguration(
        azure_endpoint=settings.azure_openai_endpoint,
        azure_deployment=judge,
        api_version=args.judge_api_version,
    )
    usage = _Usage()
    rj = RagasJudge(
        settings.azure_openai_endpoint,
        args.judge_api_version,
        judge,
        settings.azure_openai_embedding_deployment,
        usage,
    )
    evaluators: dict[str, Callable[..., Any]] = {
        "groundedness": FoundryGroundedness(model_config, credential),
        "relevance": FoundryRelevance(model_config, credential),
        "retrieval": FoundryRetrieval(model_config, credential),
        "ragas_faithfulness": RagasFaithfulness(rj),
        "ragas_response_relevancy": RagasResponseRelevancy(rj),
        "ragas_context_precision": RagasContextPrecision(rj),
        "ragas_context_recall": RagasContextRecall(rj),
        "abstention": Abstention(),
        "citations": CitationValidity(),
        "safety_flag": SafetyFlag(),
        "key_facts": KeyFactRecall(),
        "hit_at_k": HitAtK(),
    }

    started = datetime.now(UTC)
    with tempfile.TemporaryDirectory() as tmp:
        data = Path(tmp) / "eval_input.jsonl"
        data.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
        result = evaluate(
            data=data,
            evaluators=evaluators,
            evaluation_name="facilityassist-crag",
            fail_on_evaluator_errors=False,
        )

    by_id = {r["id"]: r for r in rows}
    out_rows = []
    for er in result["rows"]:
        r = by_id[er["inputs.id"]]
        metrics = {name: _num(er.get(f"outputs.{col}")) for col, name, _ in METRICS}
        out_rows.append(
            {
                "id": r["id"],
                "category": r["category"],
                "should_answer": r["should_answer"],
                "crag_path": r["crag_path"],
                "confidence": r["confidence"],
                "latency_s": r["latency_s"],
                "rewritten_query": r["rewritten_query"],
                "metrics": metrics,
                "missing_facts": er.get("outputs.key_facts.missing") or [],
                "safety_triggered": er.get("outputs.safety_flag.triggered"),
                "requires_certified_technician": r["answer"].get("requires_certified_technician"),
                "groundedness_reason": er.get("outputs.groundedness.reason"),
                "relevance_reason": er.get("outputs.relevance.reason"),
                "retrieval_reason": er.get("outputs.retrieval.reason"),
                "response": r["response"],
            }
        )
    out_rows.sort(key=lambda r: r["id"])
    summary = summarise(out_rows, thresholds)
    elapsed = (datetime.now(UTC) - started).total_seconds()

    # Token usage the harness can see. Foundry evaluators report theirs per row in recent SDKs.
    foundry_tokens = {"prompt": 0, "completion": 0}
    for er in result["rows"]:
        for k, v in er.items():
            if k.endswith("_prompt_tokens") and isinstance(v, int | float):
                foundry_tokens["prompt"] += int(v)
            elif k.endswith("_completion_tokens") and isinstance(v, int | float):
                foundry_tokens["completion"] += int(v)

    meta = next(iter(read_jsonl(OUTPUTS))).get("meta", {})
    failures = gate(summary, thresholds, None if args.fail_under in (None, -1.0) else args.fail_under)
    RESULTS.mkdir(exist_ok=True)
    stamp = started.strftime("%Y%m%dT%H%M%SZ")
    report = {
        "evaluated_at": started.isoformat(timespec="seconds"),
        "eval_seconds": round(elapsed, 1),
        "pipeline_run": meta,
        "judge": {
            "deployment": judge,
            "endpoint": settings.azure_openai_endpoint,
            "auth": "DefaultAzureCredential",
        },
        "versions": _versions(),
        "thresholds": thresholds,
        "gate_failures": failures,
        "judge_tokens": {
            "ragas_prompt": usage.prompt,
            "ragas_completion": usage.completion,
            "ragas_embedding": usage.embedding,
            "foundry_prompt": foundry_tokens["prompt"],
            "foundry_completion": foundry_tokens["completion"],
        },
        "summary": summary,
        "foundry_metrics": {k: v for k, v in result.get("metrics", {}).items() if isinstance(v, int | float)},
        "rows": out_rows,
    }
    path = RESULTS / f"{stamp}.json"
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    print_table(summary)
    print("\nPer row:")
    for r in out_rows:
        m = r["metrics"]
        flag = "PASS" if r["passed"] else "FAIL"
        extra = f" missing={r['missing_facts']}" if r["missing_facts"] else ""
        print(
            f"  {r['id']} {flag} {r['category']:<12} {r['crag_path']:<22} facts={_fmt(m['key_fact_recall'])}"
            f" faith={_fmt(m['ragas_faithfulness'])} grnd={_fmt(m['foundry_groundedness'])}"
            f" hit={_fmt(m['hit@k'])}{extra}"
        )
    t = report["judge_tokens"]
    print(
        f"\nJudge tokens: RAGAS {t['ragas_prompt']:,} in / {t['ragas_completion']:,} out / {t['ragas_embedding']:,} emb;"
        f" Foundry {t['foundry_prompt']:,} in / {t['foundry_completion']:,} out. Eval took {elapsed:.0f}s."
    )
    print(f"Results: {path}")
    if failures:
        print("Gates missed: " + "; ".join(failures))
    if args.fail_under is not None and failures:
        return 1
    return 0


def _fmt(v: float | None) -> str:
    return "  - " if v is None else f"{v:.2f}"


def _versions() -> dict[str, str]:
    from importlib.metadata import version

    return {p: version(p) for p in ("azure-ai-evaluation", "ragas", "openai")}


if __name__ == "__main__":
    os.environ.setdefault("PF_DISABLE_TRACING", "true")  # no local trace server for the promptflow engine
    sys.exit(main())
