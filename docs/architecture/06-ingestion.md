# 06 · Ingestion pipeline (`facility_api/ingestion`)

Admins load **thousands of files in every common format**: PDFs (including scans), Word, Excel, PowerPoint, photos of nameplates and wiring diagrams, CSV exports and emails. Each file becomes tenant-scoped, searchable chunks.

| Status | Capability |
|---|---|
| ✅ | Batched SAS issuance, direct browser → Blob upload, completion endpoint |
| ✅ | Document status tracking `uploading → queued → parsing → indexing → ready / failed` |
| ✅ | Parser routing. Document Intelligence `prebuilt-layout` (Markdown output) for PDF, Office and images. Native parsing for text, CSV and JSON |
| ✅ | Heading- and table-aware chunker (tables never split mid-row, header repeated) |
| ✅ | Idempotent pipeline (deterministic chunk IDs, delete-then-upsert) |
| ✅ | Service Bus queue + worker with retry and dead-letter. In-process queue for local mode |
| ✅ | PDF pages rendered to PNG (pypdfium2) at `t-{tenant}/pages/{docId}/{n}.png`, shown next to citations in answers |
| 🔜 | Legacy Office and email conversion, GPT-4o vision captions for images, Defender malware scan gate, Event Grid trigger, SignalR status push, KEDA scaling rules |

---

## 1. End-to-end flow

```mermaid
flowchart LR
    subgraph Browser
        q["useUploadQueue<br/>6 parallel, 100/batch"]
    end
    subgraph API
        ub["POST upload-batches<br/>validate + create docs + SAS"]
        cp["POST documents/{id}/complete<br/>blob exists? → queued"]
    end
    subgraph Storage
        blob[("Blob<br/>t-{tenant}/raw/{docId}/{name}")]
        cos[("Cosmos documents<br/>status")]
    end
    sb[["Service Bus<br/>queue: ingest"]]
    subgraph Worker["Ingestion worker (Container App, KEDA scaled)"]
        p1["parse"] --> pr["render pages<br/>(PDF only)"] --> p2["chunk"] --> p3["embed"] --> p4["index"]
    end
    idx[("AI Search")]

    q -->|1 metadata| ub
    ub -->|2 doc records| cos
    ub -->|3 SAS URLs| q
    q -->|4 PUT bytes| blob
    q -->|5 complete| cp
    cp --> cos
    cp -->|6 message| sb
    sb -->|7 receive| p1
    blob -->|read| p1
    p3 -.->|embeddings| aoai[["Azure OpenAI"]]
    p1 -.->|layout| di[["Document Intelligence"]]
    pr -->|"pages/{docId}/{n}.png"| blob
    p4 --> idx
    p4 -->|ready / failed| cos
```

## 2. Upload handshake

```mermaid
sequenceDiagram
    autonumber
    participant B as Browser
    participant A as API
    participant C as Cosmos
    participant S as Blob Storage
    participant Q as Service Bus

    B->>A: POST /knowledge/upload-batches {files[≤100], assetTypes, siteIds}
    A->>A: role check, type/size/site validation
    A->>C: create KnowledgeDocument x N (status uploading)
    A->>S: get user delegation key (cached ~6 h)
    A-->>B: [{clientFileId, documentId, uploadUrl (SAS: create+write, 30 min, one blob)}]
    par up to 6 at a time
        B->>S: PUT uploadUrl (x-ms-blob-type BlockBlob)
        S-->>B: 201
        B->>A: POST /knowledge/documents/{id}/complete
        A->>S: blob exists?
        A->>C: status = queued
        A->>Q: send {tenantId, documentId} (messageId = tenant:doc)
        A-->>B: 202
    end
```

**Why direct-to-Blob?** API replicas never buffer gigabytes, uploads scale with storage throughput, and SAS URLs expire in 30 minutes and allow writing only one named blob.

## 3. Document lifecycle

```mermaid
stateDiagram-v2
    [*] --> uploading: upload-batches
    uploading --> queued: complete (blob verified)
    queued --> parsing: worker picks up
    parsing --> indexing: parsed
    indexing --> ready: chunks upserted
    parsing --> failed: unsupported or corrupt
    indexing --> failed: embed or index error
    failed --> queued: complete again (retry)
    ready --> queued: re-upload (🔜 versioning)
    ready --> [*]
```

`ready` may carry a **warning** in `error` (for example "Little text found in image" or "page images could not be rendered"), so admins can fix poor scans.

## 4. Parsing every file type

```mermaid
flowchart TD
    f["file name → extension"] --> t{"extension"}
    t -->|"txt, md, html, xml"| txt["decode UTF-8"]
    t -->|csv| csv["CSV → Markdown table"]
    t -->|json| js["pretty-printed code block"]
    t -->|"pdf, docx, pptx, xlsx"| di["Document Intelligence<br/>prebuilt-layout → Markdown<br/>text, tables, reading order, per page"]
    t -->|"jpg, png, tif, bmp, heic"| img["Document Intelligence OCR<br/>(🔜 + GPT-4o vision caption)"]
    t -->|"doc, xls, xlsm, ppt, rtf, msg, eml"| legacy["🔜 LibreOffice / email extractor<br/>→ convert → re-route<br/>(today: failed, 'requires conversion')"]
    t -->|other| un["failed: unsupported"]
    txt & csv & js & di & img --> pd["ParsedDocument<br/>pages[], kind, warnings"]
```

| Kind | Special handling |
|---|---|
| Spreadsheet | Tables stay tables. Rows chunked with the header repeated, so "E5 → compressor overload" keeps its column meaning |
| Presentation | Document Intelligence emits per-slide pages. 🔜 Include speaker notes |
| Image | OCR text. A warning if almost no text is found. 🔜 Vision caption for diagrams with no text |
| Scanned PDF | OCR by the layout model |

In local mode `LocalParser` parses text formats and extracts PDF text per page (pypdfium2). Other binary files are stored as a placeholder chunk with a warning, so the whole flow can still be exercised.

## 4a. Page images (PDF)

After parsing, the worker renders every page of a PDF (up to `RENDER_MAX_PAGES`, default 300, at `RENDER_DPI`, default 110) to PNG and writes it to `t-{tenant}/pages/{docId}/{n}.png`. Nothing extra is stored on the chunk: a citation already has `documentId` and `page`, so the API derives the blob path and signs a 10-minute read URL when it returns the answer.

| Choice | Why |
|---|---|
| Render at ingestion, not at answer time | One render per page, ever; answers only sign a URL |
| pypdfium2 (Apache/BSD) | PyMuPDF is AGPL, which matters for a commercial SaaS |
| Best effort | A rendering failure becomes a warning on the document, never a failed ingestion |
| Whole pages | 🔜 Crop to Document Intelligence `figures` bounding regions for diagram-level images |

The worker identity needs **Storage Blob Data Contributor** on the account to write these images (read access alone lets ingestion succeed but no pages appear).

> On the Document Intelligence **F0** tier only the first 2 pages of a PDF are analysed, so later pages get images but no searchable text. Use S0 for real documents.

## 5. Chunking algorithm

```mermaid
flowchart TD
    page["for each page"] --> blocks["split into blocks:<br/>paragraphs, and whole tables as one block"]
    blocks --> h{"block is a<br/>single heading line?"}
    h -->|yes| flush1["flush buffer<br/>update heading path (level-aware)"]
    h -->|no| kind{"table?"}
    kind -->|yes| st["split by rows ≤ 2,800 chars,<br/>repeat header rows"]
    kind -->|no| lng{"longer than 2,800 chars?"}
    lng -->|yes| sl["split at sentence end,<br/>320-char overlap"]
    lng -->|no| keep["keep"]
    st & sl & keep --> add{"buffer + piece<br/>> 2,800 chars?"}
    add -->|yes| flush2["flush → TextChunk(text, page, heading path)"]
    add -->|no| buf["append to buffer"]
    flush2 --> buf
```

- Target is about **700 tokens** (2,800 characters) with about **80 tokens of overlap** for long prose.
- Each chunk is embedded and indexed as `"{title} > {H1} > {H2}\n\n{text}"`. The heading path adds context to short chunks such as "Replace if outside tolerance".
- Chunk ID = `{documentId}-{n:05d}`.

## 6. Worker reliability

```mermaid
flowchart TD
    rcv["receive up to 10 messages<br/>(max wait 30 s)"] --> each["for each message"]
    each --> ing["ingest_document(tenantId, documentId)"]
    ing -->|ok| comp["complete_message"]
    ing -->|exception| dc{"delivery_count ≥ 5?"}
    dc -->|no| ab["abandon_message<br/>(redelivered later)"]
    dc -->|yes| dl["dead_letter_message<br/>reason: max deliveries"]
    comp --> rcv
    ab --> rcv
    dl --> rcv
```

| Property | How |
|---|---|
| **Idempotent** | Chunk IDs are deterministic. `delete_document` runs before `upsert`. A message replay produces the same index state |
| **Duplicate sends** | Service Bus duplicate detection on `messageId = tenantId:documentId` |
| **Unknown tenant or document** | Logged and skipped (message completed) |
| **Poison files** | Dead-lettered after 5 deliveries. Document left as `failed` with a reason |
| **Scale** | 🔜 KEDA `azure-servicebus` scaler on queue length (for example 1 replica per 20 messages, max 30). Each replica processes sequentially, so Document Intelligence and OpenAI throughput are bounded by replicas × 1 |
| **Fairness** | 🔜 Per-tenant concurrency caps (or one queue per plan tier) so one tenant's 50,000-file import doesn't starve others |

### Throughput guide (rough planning numbers)

| Step | Typical cost per 20-page PDF |
|---|---|
| Document Intelligence layout | 5–15 s |
| Embedding (about 30 chunks, batched 64) | < 1 s |
| Index upsert (500 per batch) | < 1 s |

10,000 manuals with 20 replicas comes to about 1–2 hours, mostly bounded by Document Intelligence transactions per second. Request a quota increase for bulk onboarding.
