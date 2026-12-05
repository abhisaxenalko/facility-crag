# FacilityAssist: a multimodal, conversational RAG assistant for facility technicians

**Problem.** A technician stands in front of an air conditioner that isn't cooling. Their hands are dirty, the fault code is on a small display, and the right procedure is somewhere in a 120-page OEM manual or a site SOP. A generic chatbot will make up a plausible procedure, which is dangerous around 230 V and pressurised refrigerant.

**What this is.** A knowledge (RAG) assistant that answers **only from the customer's own documents**. It can be used by **typing, speaking or taking a photo**. It answers with **text, a spoken summary and images** (the actual manual page behind each step, plus an optional labelled illustration). It remembers the conversation, so "what if that doesn't fix it?" works. It runs on **Azure**, is multi-tenant, and is built the way an enterprise would need to run it.

> Assignment option: **Knowledge / RAG assistant**.

## What it does

| In | Out |
|---|---|
| **Text**: "AC in room 4B is running but not cooling" | **Text**: safety warnings first, tools, numbered steps with citations, how to verify the fix, when to escalate, confidence |
| **Voice**: tap the mic and speak. Azure AI Speech transcribes it, boosted with the tenant's model numbers and fault codes. The user checks the transcript before sending | **Voice**: the verified answer read aloud with a neural voice. Automatic when the question was spoken |
| **Photo**: unit, nameplate or error display. Vision extracts the make, model, fault codes and visible issues, and these drive retrieval | **Images**: the rendered manual page next to each citation, and an AI illustration when the tenant opts in (always labelled, never for certified-only work) |
| **Follow-ups**: "what if that doesn't fix it?" | The follow-up is rewritten with context. The UI shows "Understood as …" so a wrong rewrite is visible |

## Architecture

```mermaid
flowchart LR
    U(["Technician<br/>text · voice · photo"]) --> SPA["React SPA<br/>Fluent UI · MSAL"]
    SPA -- "bearer token, SSE" --> API["FastAPI + LangGraph<br/>Container Apps, Managed Identity"]
    SPA -- "write-only SAS (photos)" --> BLOB[("Blob Storage<br/>per-tenant container")]
    API --> SPEECH[["Azure AI Speech<br/>STT + neural TTS"]]
    API --> CS[["Azure AI Content Safety<br/>Prompt Shields · text · image"]]
    API --> AOAI[["Azure OpenAI<br/>gpt-4.1 (vision) · 4.1-mini · embeddings · gpt-image-1"]]
    API --> SEARCH[["Azure AI Search<br/>hybrid + semantic, tenant filter"]]
    API --> COSMOS[("Cosmos DB<br/>tenants · conversations · feedback")]
    API --> BLOB
    WORKER["Ingestion worker"] --> DI[["Document Intelligence"]]
    WORKER --> SEARCH
    WORKER -- "rendered PDF pages" --> BLOB
    API -. "spans, no content" .-> AI[["App Insights"]]
```

One turn goes through a LangGraph state machine:

```
[perceive]† → condense → retrieve → grade ─┬─ correct ─────────────→ refine → generate → verify → [illustrate]‡
                                           ├─ ambiguous → external* → refine
                                           └─ incorrect → rewrite → retrieve (once) → external* | "insufficient, escalate"
† photos attached   * tenant enables external fallback   ‡ tenant opts in, grounded, not certified-only work
```

The design doc for this layer, with sequence diagrams, is [docs/architecture/13-multimodal-and-conversation.md](docs/architecture/13-multimodal-and-conversation.md). The rest of the system has one doc per layer in [docs/architecture](docs/architecture/README.md).

## Key decisions and trade-offs

1. **Corrective RAG, not plain RAG.** Every retrieved passage is graded. Weak retrieval triggers a query rewrite, then an optional external fallback, then an honest "insufficient, escalate". A final groundedness check drops any step the sources don't support. *Trade-off:* about 2–3 extra small-model calls per turn (latency and cost), in exchange for not inventing procedures. The grader runs on gpt-4.1-mini.

2. **Voice is turn-based, through the API, on Azure AI Speech.** Audio goes to the API, which calls Speech with its managed identity. *Why:* no key or token in the browser, one place for auth, limits and audit, and Speech can sit behind a private endpoint. Azure AI Speech beats gpt-4o-transcribe here because of **phrase lists**: "NC-SP24" and "E4" are exactly the words generic STT gets wrong. *Trade-off:* a few hundred ms more latency, and no barge-in. Realtime speech-to-speech (gpt-realtime) would skip the retrieve → grade → verify chain that makes answers safe, so it's listed under "next" rather than built.

3. **The transcript is confirmed, not auto-sent.** Model numbers and fault codes are high-stakes tokens; one extra tap is cheap.

4. **Only verified answers are spoken.** Text-to-speech takes `{sessionId, turnIndex}`, not free text. The script is built deterministically from the verified answer (safety first, at most 8 steps). The TTS endpoint can't voice arbitrary content, and nothing ungrounded is read out.

5. **A photo becomes a structured observation, not just context.** A `perceive` node returns `{equipment, make, model, errorCodes, visibleIssues}`. That fills in missing asset fields and enriches the search query, and the UI shows "From your photo: …" so the user can catch a misread. After that the graph is text-only and testable offline. *Deliberate limit:* retrieval filters only on an asset type the user **chose**, never one the model **inferred**, because a wrong inference would silently hide the right manual.

6. **Grounded image output first; generated images second and fenced.** The most useful image for a technician is the real manual page, so PDFs are rendered once at ingestion and each citation carries a 10-minute read-SAS URL to its page. gpt-image-1 illustrations are opt-in per tenant, never produced for certified-only (refrigerant, high-voltage) work, moderated, and always labelled "AI-generated, illustrative only".

7. **Memory is small and owned.** One Cosmos document per session (partition `/tenantId`, 30-day TTL), holding question and answer-summary pairs. There is no LangGraph checkpointer, because graph state is not needed between turns. A `condense` step rewrites follow-ups using the cheaper model, and only when there is history.

8. **Ports and adapters everywhere.** Every Azure dependency (LLM, search, speech, safety, blob, Cosmos, image generation) sits behind a Protocol with an Azure version and a fake. `APP_MODE=local` runs the entire product, including photos, voice, memory and page images, with no Azure account, and it is what the 42 API tests run against.

## How enterprise concerns are handled

| Concern | How |
|---|---|
| **Identity** | Entra ID multi-tenant sign-in. The API validates the JWT and resolves the tenant from `tid`. App roles drive RBAC. **No API keys anywhere**: Managed Identity plus `Cognitive Services User` and data-plane roles, and `disableLocalAuth` on AI resources |
| **Tenant isolation** | Search: a mandatory `tenantId` filter (or a siloed index per tenant). Blob: a container per tenant. Cosmos: partitioned by tenant. Isolation tests run in CI |
| **User isolation** | A conversation belongs to its user. Someone else's session returns 404, not 403, so ids can't be probed. A photo can only be referenced under `chat/{yourUserId}/{session}/`, which stops IDOR (tested) |
| **Safety** | Content Safety Prompt Shields and harm checks on every message (typed or spoken), image moderation on uploads and generated images, plus the Azure OpenAI content filter. Fails **closed** if unavailable (configurable). Prompts wrap all untrusted text in tags as data |
| **Privacy** | Audio is never stored. Photos are re-encoded, which strips EXIF/GPS. Chat media and conversations expire after 30 days (blob lifecycle rules and Cosmos TTL). Telemetry carries tenant id, sizes and verdict categories, never prompt, transcript or image content |
| **Abuse and cost** | Size caps (5 MB photos, 10 MB / 60 s audio, 3 photos, 4,000 characters). Per-user token bucket. Vision limited to two calls per turn with images downscaled. Production: APIM `rate-limit-by-key` and `quota-by-key` per tenant plan |
| **Uploads** | The browser writes straight to Blob with a single-blob, write-only, 10-minute SAS. Bytes never pass through the API |
| **Observability** | OpenTelemetry span per graph node, tagged with the tenant. Correlation id on every request and shown in error messages |
| **Networking (target)** | Front Door + WAF, then APIM, then Container Apps in a VNet. Private endpoints for OpenAI, Search, Speech, Content Safety, Cosmos and Storage (see [08](docs/architecture/08-infrastructure-and-operations.md)) |
| **IaC** | New resources are in [`infra/bicep/multimodal.bicep`](infra/bicep/multimodal.bicep). The base deployment is scripted step by step in [09](docs/architecture/09-deploy-to-azure.md) |
| **Licensing** | PDF rendering uses pypdfium2 (Apache/BSD), not PyMuPDF (AGPL) |

## Run it locally (no Azure needed)

```powershell
cd apps/api
uv sync
$env:APP_MODE="local"; uv run facility-api
```

```powershell
cd apps/web
npm install
$env:VITE_AUTH_MODE="mock"; $env:VITE_API_MODE="http"; npm run dev
```

Open http://localhost:5173. In local mode the LLM, vision, speech and safety services are deterministic fakes, so you can follow the whole flow offline. The fake vision model always "sees" a Northwind NC-SP24 showing E4, and the fake voice plays a chime instead of speech.

To see page images, upload `samples/knowledge-base/northwind-nc-sp-split-ac-service-guide.pdf` on the Knowledge base page, then ask *"What suction pressure should a Northwind NC-SP12 have in cooling?"* (if the .md copy is also uploaded, it tends to win E4/E9 questions). You can regenerate the PDF with `uv run python scripts/make_sample_pdf.py ../../samples/knowledge-base/northwind-nc-sp-split-ac-service-guide.md`.

For **UI-only** work, set `VITE_API_MODE=mock`: the browser simulates everything, including photo, voice (browser speech engine) and illustrations.

**On Azure:** follow [09](docs/architecture/09-deploy-to-azure.md), or the low-cost variant in [10](docs/architecture/10-free-tier-azure.md). Both include the multimodal steps: Speech and Content Safety (step 4b), the `conversations` container, and the roles (the worker needs Blob write access for page images). `infra/bicep/multimodal.bicep` does the same as code. Content Safety fails closed, so set `CONTENT_SAFETY_ENDPOINT` or every question is refused.

## Tests

```powershell
cd apps/api; uv run pytest; uv run ruff check; uv run mypy src
```

```powershell
cd apps/web; npm test; npm run build
```

The API tests cover the CRAG paths, tenant isolation, condense with history, perceive filling the asset model, a vision failure falling back to text, conversation ownership, photo IDOR and non-image rejection, EXIF stripping, the jailbreak block (which must not be stored), rate limiting, speech routes, the spoken-script rules, the illustration gate, and PDF page rendering and signing.

## Evaluation

`apps/api/eval/` scores the real pipeline on Azure against a 15-question golden set built from the sample documents. It covers single-document, multi-document, badly worded and out-of-scope questions. Everything is scored in one `azure-ai-evaluation` `evaluate()` run:

- Foundry Groundedness, Relevance and Retrieval
- RAGAS Faithfulness, ResponseRelevancy, Context Precision and Context Recall, wrapped as custom evaluators
- plain-code CRAG checks: abstention, citation validity, the certified-technician flag, key-fact recall and hit@k

The judge is gpt-4.1-mini, reached through Entra ID.

```powershell
cd apps/api; uv sync --group eval; uv run python eval/run_pipeline.py; uv run python eval/evaluate.py
```

First two real runs (15 questions, December 2026): **0.80 pass rate** (12 of 15) both times, RAGAS Faithfulness 0.84 then 0.76 (LLM judges vary between runs), key-fact recall 0.87 / 0.82, citation validity 1.00, hit@8 1.00, abstention 14 of 15, about 12 s per question and about $0.35 per run. The same three failures came up both times, and they're real:
- q14, a model outside the guide, was answered instead of refused (an `ambiguous` verdict built on a single *partial* passage).
- q07 lost the P1 / 1-hour rule in the refine step.
- q08 never retrieved the escalation-contacts section.

The flow, the design choices and what the runs taught us are in [14 · Evaluation](docs/architecture/14-evaluation.md). Every metric's definition, the cost and the hand-check are in the [eval README](apps/api/eval/README.md). `.github/workflows/eval.yml` runs the harness with `--fail-under` on changes to the pipeline, its prompts or the LLM layer. It reports quality and doesn't block deploys.

## What's real vs. stubbed

- **Real code paths:** every Azure adapter (OpenAI with vision, gpt-image-1, AI Speech REST, Content Safety REST, Search, Cosmos, Blob SAS, Document Intelligence), the full graph, and the UI.
- **Verified on live Azure** (deployed app, signed-in user, December 2026). The multi-service Azure AI Services resource serves OpenAI, Speech and Content Safety from one endpoint, with Entra ID auth only.

  | Flow | Result |
  |---|---|
  | Text question | Grounded answer with citations, about 13 s end to end on gpt-4.1-mini |
  | Follow-up | Condensed into a standalone question; memory stored in Cosmos |
  | Photo of a nameplate and fault display | Vision read the make, model and fault code (NC-SP24, E4) and drove retrieval |
  | Voice in | Fast transcription with a phrase list, about 4 s; fault codes transcribed correctly |
  | Voice out | Neural TTS (MP3), about 8–9 s for a full answer |
  | Jailbreak | Blocked by Prompt Shields before retrieval and not stored |
  | Session reload | Conversation restored, including the photo observation |
  | PDF page images | Worker rendered every page of the sample PDF to Blob; the cited page shows as a thumbnail (read SAS, 10 min) and opens full size |
- **Not exercised live:** gpt-image-1 illustrations (off by default; the model needs separate access approval).
- **Known limits of this free-tier deployment:** Document Intelligence F0 indexes only the first 2 pages of a PDF (all pages still get images). The sample PDF repeats the sample .md manual, so for E4/E9 questions the .md often wins retrieval and no thumbnail shows; ask *"What suction pressure should a Northwind NC-SP12 have in cooling?"* or remove the .md copy.
- **Not built:** APIM, Front Door, private endpoints and the rest of the hardened network. The design is in [08](docs/architecture/08-infrastructure-and-operations.md).

## What I'd do next

1. **Grow the evaluation.** The CRAG harness exists (see [Evaluation](#evaluation)). Next: a golden set per tenant, a judge from a different model family, and word error rate on domain vocabulary (model numbers, fault codes) for STT, with and without phrase lists.
2. **Figure-level images.** Crop Document Intelligence `figures` (wiring diagrams, exploded views) instead of whole pages, and index figure captions so "show me the drain pan" retrieves the figure.
3. **Realtime voice for hands-busy work.** gpt-realtime over WebRTC with the CRAG graph exposed as a tool, so the model can only answer by calling it and speech stays grounded. Barge-in to say "next step".
4. **Platform hardening.** APIM per-tenant quotas, Front Door WAF, private endpoints, and Content Safety *document* shields on retrieved passages (indirect prompt injection through uploaded manuals).
5. **Field features.** PWA with offline cached procedures, multilingual answers (Speech and the model already support Hindi and other languages), and a "create work order" handoff to the CMMS (ServiceNow or Maximo).
6. **Token streaming** for the summary, so the first words arrive sooner. Today the structured answer arrives whole after verification, which was deliberate: unverified steps are never shown.

## Repository map

- `apps/api`: FastAPI + LangGraph API and ingestion worker ([README](apps/api/README.md))
- `apps/web`: React + Fluent UI + MSAL single-page app
- `docs/architecture`: one document per layer; [13](docs/architecture/13-multimodal-and-conversation.md) is the multimodal and conversation layer, [14](docs/architecture/14-evaluation.md) is evaluation
- `infra`: search index schema, tenant onboarding, Bicep for the multimodal resources
- `samples/knowledge-base`: fictional manuals and test questions
