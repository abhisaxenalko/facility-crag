# 01 · Front end (`apps/web`)

React 18 · TypeScript (strict) · Vite · Fluent UI v9 · MSAL React · TanStack Query · React Router.

| Status | Capability |
|---|---|
| ✅ | App shell, routing, role-gated navigation |
| ✅ | Mock and MSAL auth modes, mock and HTTP API modes |
| ✅ | Troubleshoot flow with live CRAG stage streaming (SSE over `fetch`) |
| ✅ | Multi-turn conversation: follow-ups in the same session, `?session=` in the URL, reload restores it |
| ✅ | Voice in (**Speak**: record, transcribe, check, send) and voice out (read aloud; automatic for spoken questions) |
| ✅ | Photo in (**Photo**: up to 3, camera on mobile, thumbnails, direct SAS upload), observation card showing what was read |
| ✅ | Image out: manual page thumbnails on citations with an enlarge dialog; labelled AI illustration when the tenant opts in |
| ✅ | Structured resolution view: safety, tools, step checklist, verification, escalation, citations |
| ✅ | Feedback ("fixed / not fixed / escalated", thumbs) |
| ✅ | Knowledge base: bulk file and folder upload queue for thousands of files, document status list |
| 🔜 | History list page, tenant admin screens, PWA/offline, App Insights telemetry, i18n, dark mode |

---

## 1. Provider stack

Each provider depends on the one above it. The order matters: the API client needs a token provider, and the tenant profile needs the API client.

```mermaid
flowchart TB
    A["FluentProvider<br/>theme + design tokens"] --> B["ErrorBoundary<br/>last-resort error UI"]
    B --> C["AuthProvider<br/>mock or MSAL → useAuth(): user, roles, getAccessToken()"]
    C --> D["QueryClientProvider<br/>TanStack Query cache"]
    D --> E["ApiProvider<br/>createApi(getAccessToken) → useApi()"]
    E --> F["TenantProvider<br/>GET /api/me → useTenant(): tenant, sites"]
    F --> G["RouterProvider<br/>AppLayout + pages"]
```

| File | Responsibility |
|---|---|
| `src/app/App.tsx` | Composes the providers above |
| `src/auth/AuthProvider.tsx` | `MockAuthProvider` (dev only, refused in production builds) or `RealAuthProvider` (MSAL redirect flow) |
| `src/api/ApiContext.tsx` | Builds the API once per token provider |
| `src/tenancy/TenantContext.tsx` | Loads the tenant profile. Shows "Organisation not onboarded" on a 403 |
| `src/app/router.tsx` | Routes. `/knowledge` and `/admin` are wrapped in `RequireRole` |

## 2. Runtime modes

```mermaid
flowchart LR
    env[".env.local"] --> am{"VITE_AUTH_MODE"}
    env --> pm{"VITE_API_MODE"}
    am -->|mock| ma["Fake user with all roles<br/>token = 'mock-token'"]
    am -->|msal| mm["Entra ID redirect sign-in<br/>authority = organizations"]
    pm -->|mock| mapi["In-browser mock API<br/>(simulated CRAG + uploads)"]
    pm -->|http| hapi["fetch → /api (Vite proxy → :8000)"]
```

| Combination | Use |
|---|---|
| mock + mock | UI work with no backend at all |
| mock + http | Full stack locally against the Python API in `APP_MODE=local` |
| msal + http | Integration and production |

## 3. Routing and role gating

```mermaid
flowchart LR
    root["/ (AppLayout)"] --> t["/ Troubleshoot<br/>all roles"]
    root --> h["/history<br/>all roles"]
    root --> k["/knowledge<br/>KnowledgeAdmin, TenantAdmin"]
    root --> a["/admin<br/>TenantAdmin"]
```

Role gating in the UI is a **convenience only**: it hides menu items. The API enforces every role check again (see [02](02-identity-and-tenancy.md)).

---

## 4. Troubleshoot flow

### 4.1 Screen sketch (whiteboard)

```
┌───────────────────────────────────────────────────────────────────────────┐
│ FacilityAssist   [Troubleshoot] History  Knowledge base  Admin   Contoso (AT) ⎋│
├───────────────────────────────────────────────────────────────────────────┤
│ Troubleshoot an issue                                                     │
│ ⓘ Follow Contoso EHS-01 lockout/tagout policy for all electrical work.     │
│ ┌───────────────────────────────────────────────────────────────────────┐ │
│ │ 🎤 "AC running but not cooling, display shows E4"   [photo thumbnail]  │ │
│ │ ✔ Reading 1 photo   Detected NORTHWIND NC-SP24 · E4                   │ │
│ │ ✔ Searching knowledge base                                            │ │
│ │ ✔ Checking relevance   3 of 6 passages relevant                       │ │
│ │ ✔ Refining knowledge   ✔ Writing steps   ◌ Verifying grounding        │ │
│ │ [ From your organisation's documents · 85% confidence ]               │ │
│ │ ⚠ SAFETY FIRST: lock out power at outdoor disconnect (LOTO) ...        │ │
│ │ Tools: multimeter · clamp meter · filter                              │ │
│ │ Steps (2/5 done)                                                      │ │
│ │  ☑ 1. Confirm COOL mode, setpoint 3°C below room ...  [1]             │ │
│ │  ☑ 2. Inspect filter and evaporator coil ...           [1][3]         │ │
│ │  ☐ 3. Test run capacitor (±6%) ⚠ discharge first       [2]            │ │
│ │ Verify the fix · Escalate if                                          │ │
│ │ Sources: [▣ page] [1] OEM guide.pdf p.1   [2] SOP-114.md   (click ▣)  │ │
│ │ 🔊 Read aloud     Did this fix it? (Fixed) (Not fixed) (Escalated) 👍 👎│ │
│ └───────────────────────────────────────────────────────────────────────┘ │
│ ┌ Site ▾ ┐ ┌ Asset type ▾ ┐ ┌ Make / model ┐                                │
│ │ Ask a follow-up, e.g. "What if that doesn't fix it?" ...............  │ │
│ │ [🎤 Speak] [📷 Photo]  (●) Read spoken answers aloud   [New issue] [Send]│ │
│ └───────────────────────────────────────────────────────────────────────┘ │
└───────────────────────────────────────────────────────────────────────────┘
```

### 4.2 How a question is handled

```mermaid
sequenceDiagram
    autonumber
    actor U as Technician
    participant P as TroubleshootPage
    participant H as useTroubleshoot
    participant C as Api client
    participant R as readSse
    participant S as API
    participant B as Blob (SAS)

    opt Speak
        U->>P: Speak, talk, Stop (≤ 60 s, useVoiceRecorder)
        P->>C: transcribe(audio)
        C->>S: POST /speech/transcribe
        S-->>P: transcript into the text box (inputMode = voice)
    end
    U->>P: Submit (Ctrl+Enter, Get steps or Send)
    P->>H: ask(question, siteId, assetType, assetModel, inputMode, photos)
    H->>H: abort previous stream, add Turn(status=uploading or streaming)
    opt photos
        H->>C: uploadChatPhotos(photos, sessionId)
        C->>S: POST /chat/uploads → write-only SAS per photo
        C->>B: PUT each photo
    end
    H->>C: troubleshoot({..., sessionId, attachments}, AbortSignal)
    C->>S: POST with Bearer token, Accept text/event-stream
    S-->>R: byte stream
    loop for each event block
        R-->>H: StreamEvent
        alt session
            H->>H: store sessionId, put it in the URL (?session=)
        else stage
            H->>H: append stage, or update last entry if same stage
        else final
            H->>H: turn.answer, turnIndex, status=done
        else image
            H->>H: turn.illustration (labelled AI-generated)
        else error
            H->>H: status=error (blocked=true for content_blocked)
        end
    end
    H-->>P: re-render turns
    P-->>U: progress list, then ResolutionView + FeedbackBar
    opt question was spoken and auto-speak is on, or Read aloud clicked
        P->>C: synthesize(sessionId, turnIndex)
        C->>S: POST /speech/synthesize
        S-->>P: audio/mpeg, played by useSpeaker
    end
```

**Why `fetch` and not `EventSource`:** `EventSource` cannot send a POST body or an `Authorization` header. `src/api/sse.ts` parses the `text/event-stream` format from a `ReadableStream` and reassembles events that are split across network chunks (unit tested).

### 4.3 Stream event contract

| Event | Payload | UI effect |
|---|---|---|
| `session` | `{ sessionId }` | Kept for follow-ups, feedback and the `?session=` URL |
| `stage` | `{ stage, detail? }` | Progress row. A repeated stage updates its row in place |
| `final` | `{ answer: ResolutionAnswer, turnIndex }` | Renders the resolution, "Understood as …", the observation card and page thumbnails. `turnIndex` addresses the answer for read aloud |
| `image` | `{ image: GeneratedImage }` | Illustration card with an "AI-generated, illustrative only" badge |
| `error` | `{ message, code? }` | Error bar (message includes the correlation ID); `content_blocked` shows a neutral notice |

Stages are `perceiving`, `condensing`, `retrieving`, `grading`, `refining`, `rewriting`, `external_search`, `generating`, `verifying` and `illustrating`. The order they appear in shows which corrective path was taken.

### 4.4 Turn state

```mermaid
stateDiagram-v2
    [*] --> uploading: ask() with photos
    [*] --> streaming: ask() without photos
    uploading --> streaming: photos uploaded
    uploading --> error: upload refused
    streaming --> done: final event
    streaming --> error: error event or network failure
    streaming --> cancelled: Stop / new question (AbortController)
    done --> [*]
    error --> [*]
    cancelled --> [*]
```

On first render, if the URL has `?session=<id>`, the hook calls `GET /api/conversations/{id}` and rebuilds the turns (answers, photo and page links re-signed). A session that isn't the user's returns 404, and the page starts a new conversation with a notice. **New issue** clears the turns and the URL.

### 4.5 Voice and photo hooks

| Hook / file | What it does |
|---|---|
| `useVoiceRecorder.ts` | Click to start, click to stop; `MediaRecorder` with webm/opus (or ogg, mp4) and echo cancellation; stops at 60 s; releases the mic as soon as it stops |
| `useSpeaker.ts` | Plays one answer at a time from `synthesize()`. In mock mode, with no server voice, falls back to the browser's `speechSynthesis` using `speechScript.ts` |
| `speechScript.ts` | Mirror of the API's spoken script (safety first, summary, up to 8 steps), used only for that fallback |
| `ResolutionView.tsx` | Observation card, "Understood as …", page thumbnails with an enlarge dialog, illustration card, read-aloud control |

`public/staticwebapp.config.json` allows `microphone=(self)` and `camera=(self)` in `Permissions-Policy` (same origin only); `geolocation` stays denied.

---

## 5. Knowledge base bulk upload

### 5.1 Screen sketch (whiteboard)

```
┌───────────────────────────────────────────────────────────────────────────┐
│ Knowledge base                                                            │
│ ┌ Tag asset types ▾ (multi) ┐  ┌ Restrict to sites ▾ (multi) ┐             │
│ ┌ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ┐ │
│   ⇪  Drag files or whole folders here                                    │
│ │  PDF, Word, Excel, PowerPoint, images, CSV, text, email · ≤500 MB     │ │
│        [Select files]  [Select folder]                                   │
│ └ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ┘ │
│ 102/258 uploaded · 49 MB      6 uploading · 150 queued · 0 failed · 42 rej │
│ ████████████████░░░░░░░░░░░░░░░░░░░░                                       │
│ [Cancel remaining] [Retry failed] [Clear finished]                        │
│  manuals/AHU-3.pdf      2.1 MB  ███████░░░                                │
│  setup.exe              10 B    Unsupported file type                     │
│ Documents (3,412)   🔍 search by file name                                │
│  File                       Size    Tags        Status          Uploaded  │
│  SOP-114 Split System.pdf   1.2 MB  hvac_split  ready · 38      20 Nov    │
│  Chiller PM checklist.xlsx  86 KB   chiller     indexing        22 Nov    │
│  AHU-3 wiring diagram.jpg   2.8 MB  ahu         failed (OCR)    25 Nov    │
└───────────────────────────────────────────────────────────────────────────┘
```

### 5.2 Upload queue algorithm (`useUploadQueue`)

Designed for thousands of files without freezing the tab:

| Concern | Approach |
|---|---|
| Validation | Extension allow-list, non-empty, ≤ 500 MB (`fileTypes.ts`). Rejected files never reach the API |
| Round trips | SAS URLs requested **100 files per call** (`createUploadBatch`) |
| Throughput | **6 concurrent** uploads straight to Blob Storage (XHR `PUT` with progress) |
| Resilience | Up to **3 attempts** with exponential backoff (1 s, 2 s); "Retry failed" re-queues |
| Rendering | Items live in a `ref` Map. A 250 ms ticker re-renders only when something is dirty. Only active and failed rows render (max 50) |
| Folders | `<input webkitdirectory>` and recursive drag-and-drop traversal (`readEntries` paging). The relative path is kept as the file name |

```mermaid
flowchart TD
    add["addFiles(files, tags)"] --> v{"validateFile"}
    v -->|invalid| rej["status = rejected"]
    v -->|ok| pend["status = pending"]
    pend --> pump(("pump()"))
    pump --> need{"pending items<br/>without target?"}
    need -->|yes| batch["POST /knowledge/upload-batches<br/>(≤100 files)"]
    batch --> tgt["attach UploadTarget<br/>(documentId, SAS url)"]
    tgt --> pump
    need -->|no| slot{"running < 6 and<br/>ready items?"}
    slot -->|yes| up["uploadToBlob (XHR PUT)<br/>progress → item.progress"]
    up --> ok{"success?"}
    ok -->|yes| complete["POST /documents/{id}/complete"] --> done["status = done"]
    ok -->|no, attempts < 3| wait["backoff 2^n s"] --> pend
    ok -->|no, attempts = 3| fail["status = failed"]
    done --> pump
    fail --> pump
```

### 5.3 Upload item state

```mermaid
stateDiagram-v2
    [*] --> rejected: fails validation
    [*] --> pending: valid
    pending --> uploading: target ready and free slot
    uploading --> done: PUT ok and complete ok
    uploading --> pending: error, attempts left
    uploading --> failed: error, no attempts left
    uploading --> cancelled: Cancel remaining
    pending --> cancelled: Cancel remaining
    failed --> pending: Retry failed
    cancelled --> pending: Retry failed
```

After `done`, server-side ingestion status (`queued → parsing → indexing → ready | failed`) is shown in the document list, which polls every 3 s. See [06](06-ingestion.md).

---

## 6. Key files

| Path | What it does |
|---|---|
| `src/config/env.ts` | Typed env parsing. Fails fast if MSAL mode lacks a client ID |
| `src/auth/msalConfig.ts` | MSAL config: `organizations` authority, session-storage cache, no PII logging |
| `src/api/types.ts` | DTOs, which mirror `apps/api/src/facility_api/schemas.py` |
| `src/api/client.ts` | HTTP client: bearer token, `x-correlation-id`, `ApiError` |
| `src/api/sse.ts` | SSE parser for `fetch` streams |
| `src/api/blobUpload.ts` | XHR `PUT` to SAS URL with progress and abort |
| `src/api/mock.ts` | In-browser mock of the whole API, including photos, speech and conversations |
| `src/features/troubleshoot/*` | Page, conversation hook, voice and speaker hooks, progress, resolution view, feedback |
| `src/features/knowledge/*` | Page, upload queue, file-type rules |

## 7. Extending

- **New stream stage:** add it to `CragStage` in `types.ts` and give it a label in `CragProgress.tsx` (and add it to `schemas.py` on the API).
- **New file type:** add it to `SUPPORTED_EXTENSIONS` (web) **and** `SUPPORTED_EXTS` (API parsers).
- **Telemetry (🔜):** wrap `ErrorBoundary.componentDidCatch` and `ApiError` with the App Insights JS SDK, tagging `tenantId` and `correlationId`.
