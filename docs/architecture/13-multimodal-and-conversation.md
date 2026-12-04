# 13. Multimodal and conversational turns

FacilityAssist takes **text, voice and photos** in and gives **text, voice and images** back, over a multi-turn conversation. This document covers how each modality flows, the controls around it, and why it is built this way.

| Capability | Status | Where |
|---|---|---|
| Multi-turn memory (condense follow-ups) | ✅ | `crag/graph.py` `condense`, `storage/conversations.py` |
| Photo input (equipment, nameplates, displays) | ✅ | `routers/chat.py`, `assistant.load_photos`, `crag/graph.py` `perceive` |
| Voice input (speech to text with phrase list) | ✅ | `routers/speech.py` `/speech/transcribe`, `speech/azure_speech.py` |
| Voice output (neural TTS of the verified answer) | ✅ | `routers/speech.py` `/speech/synthesize`, `speech/script.py` |
| Image output: source page next to each citation | ✅ | `ingestion/pipeline.py` `render_pages`, `assistant.with_image_urls` |
| Image output: AI illustration (tenant opt-in) | ✅ | `assistant.illustrate`, `llm/azure_openai.py` `AzureOpenAIImageGenerator` |
| Content Safety (Prompt Shields, text, image) | ✅ | `safety/content_safety.py` |
| Per-user rate limit | ✅ (in-process) | `ratelimit.py`; APIM per tenant 🔜 |
| Realtime speech-to-speech | 🔜 | see "What's next" in the README |
| Figure-level crops instead of whole pages | 🔜 | Document Intelligence `figures` bounding regions |

## 1. The turn, end to end

```mermaid
sequenceDiagram
    autonumber
    actor T as Technician
    participant SPA as React SPA
    participant API as FastAPI
    participant BL as Blob (t-tenant)
    participant SP as AI Speech
    participant CS as Content Safety
    participant G as LangGraph CRAG
    participant DB as Cosmos (conversations)

    opt Voice
        T->>SPA: hold mic, speak
        SPA->>API: POST /speech/transcribe (webm/opus, ≤60 s)
        API->>SP: fast transcription + phrase list (tenant models, sites)
        SP-->>API: text
        API-->>SPA: transcript (user checks it, model numbers matter)
    end
    opt Photo
        SPA->>API: POST /chat/uploads
        API-->>SPA: write-only SAS for chat/{user}/{session}/{id}
        SPA->>BL: PUT photo (bytes never pass through the API)
    end
    SPA->>API: POST /troubleshoot {question, attachments, sessionId, inputMode}
    API->>DB: load conversation (404 if it belongs to someone else)
    API->>BL: read photo (path must be under the caller's prefix)
    API->>API: decode + re-encode (drops EXIF/GPS, caps size)
    API->>CS: image moderation
    API-->>SPA: SSE session
    API->>CS: Prompt Shields + text moderation
    API->>G: perceive → condense → retrieve → grade → … → verify
    G-->>SPA: SSE stage events
    API-->>SPA: SSE final (answer + signed page-image URLs + turnIndex)
    opt Tenant opted in, answer grounded, not certified-only work
        API->>API: gpt-image-1 → Content Safety → Blob
        API-->>SPA: SSE image (labelled AI-generated)
    end
    API->>DB: append turn (TTL 30 days)
    opt Read aloud (automatic when the question was spoken)
        SPA->>API: POST /speech/synthesize {sessionId, turnIndex}
        API->>DB: load that stored answer
        API->>SP: SSML (safety first → summary → steps)
        SP-->>SPA: audio/mpeg
    end
```

## 2. Graph changes

```mermaid
flowchart LR
    S((start)) -->|photos| P[perceive]
    S -->|no photos| C[condense]
    P --> C
    C --> R[retrieve] --> Gr[grade] --> More["… existing CRAG nodes …"] --> V[verify]
```

- **perceive** runs only when photos are attached. gpt-4.1 vision returns an `ImageObservation` (equipment type, make, model, displayed fault codes, visible issues, nameplate text). It fills in `assetType` / `assetModel` when the user left them blank (the user's own choice always wins), and its terms are appended to the search query. The photo goes to **generate** as well, so steps can refer to what is visible. If vision fails, the turn continues text-only.
- **condense** runs only when there is history. It rewrites "what if that doesn't fix it?" into a standalone question using the last 6 turns (question + answer summary). It uses the cheaper grader model. The rewritten question is returned as `standaloneQuestion` and shown to the user ("Understood as …"), so a wrong rewrite is visible.
- After these two nodes the pipeline is the same text-only CRAG as before. **Retrieval filters only on the user's explicit asset type, not on one inferred from a photo**, because a wrong inference would silently hide the right documents.

## 3. Why these choices

| Decision | Chosen | Instead of | Why |
|---|---|---|---|
| Voice transport | Audio through the API to Azure AI Speech | Speech SDK in the browser with a key or token | No secret in the browser, one place for authz, limits and audit; Speech can sit behind a private endpoint. Costs a few hundred ms, which is fine for turn-based use |
| STT engine | Azure AI Speech fast transcription | gpt-4o-transcribe | **Phrase lists** for model numbers and fault codes ("NC-SP24", "E4"), regional data residency, Entra auth, profanity masking |
| Voice turn style | Turn-based | gpt-realtime speech-to-speech | The answer must go through retrieval, grading and grounding verification. Realtime would bypass or duplicate that, and adds WebRTC and ephemeral-key surface area |
| What gets spoken | A fixed script built from the verified answer (`speech/script.py`) | Asking the LLM to "say it" | Nothing ungrounded is spoken; safety warnings always come first; no extra model call |
| What can be spoken | Only stored answers, addressed by `{sessionId, turnIndex}` | A `text` parameter | The TTS endpoint can't be used to voice arbitrary content |
| Photo handling | Structured observation first, then text CRAG | Dumping the image into every prompt | Keeps the graph testable, makes what the model saw visible to the user, cuts vision tokens to two calls |
| Photo ownership | Path prefix `chat/{userId}/{sessionId}/` checked on every use | A lookup table | A string check can't drift out of sync; it blocks one user referencing another's photo (tested) |
| Photo sanitising | Decode and re-encode as JPEG | Trusting the upload | Proves it is an image, removes EXIF (GPS location of a client site), applies rotation, caps size and therefore cost |
| Image output | The real manual page, rendered at ingestion | Only generated images | A plausible but wrong diagram is dangerous in maintenance work. The source page is the ground truth |
| Generated images | Opt-in per tenant, never for certified-only work, moderated, labelled | Always on | They help orientation ("where is the drain pan?") but must never be mistaken for a procedure |
| PDF rendering library | pypdfium2 (Apache/BSD) | PyMuPDF (AGPL) | Licence matters for a commercial multi-tenant SaaS |
| Memory store | Cosmos, one document per session, partition `/tenantId`, TTL | LangGraph checkpointer | We only need question/answer pairs, not graph state; one point read per turn; TTL gives retention for free |
| Content Safety outage | Fail closed (configurable) | Fail open | Prompt Shields is the jailbreak control; failing open silently removes it |

## 4. Data and retention

| Data | Where | Retention |
|---|---|---|
| Audio | Memory only, during the request | Never stored |
| Transcript | Sent back to the browser; stored only if the user sends it as a question | With the conversation |
| Chat photos (sanitised) | `t-{tenant}/chat/{user}/{session}/` | Blob lifecycle rule, 30 days |
| Illustrations | `t-{tenant}/generated/{user}/{session}/` | Blob lifecycle rule, 30 days |
| Rendered pages | `t-{tenant}/pages/{docId}/{n}.png` | Lifetime of the document |
| Conversations | Cosmos `conversations`, partition `/tenantId` | Item TTL, 30 days |
| Telemetry | App Insights: spans per graph node with `tenant.id`, sizes and verdict categories | No prompt, transcript or image content is logged |

## 5. Configuration

New settings are in `apps/api/.env.example` under "Multimodal" and "Conversations and limits". New Azure resources (Speech, Content Safety, the gpt-image-1 deployment, the Cosmos `conversations` container, blob lifecycle rules and RBAC) are in [`infra/bicep/multimodal.bicep`](../../infra/bicep/multimodal.bicep).

Per-tenant settings on the tenant record: `imageGenerationEnabled`, `speechLocale`, `speechVoice`, `speechPhrases`.
