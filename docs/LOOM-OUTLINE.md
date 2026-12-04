# Loom outline (about 6 minutes)

1. **Problem (45 s).** A technician at a broken AC: dirty hands, a fault code on a small display, a 120-page manual. Generic chatbots invent procedures, which is dangerous around electricity and refrigerant. Goal: answers only from the organisation's own documents, by text, voice or photo.
2. **Demo (2 min 30 s).**
   - Speak "the AC is running but not cooling". Show the transcript to confirm, then send.
   - The stages stream (retrieve, grade, refine, generate, verify), then the answer: safety first, steps with citations, and the **manual page thumbnail**. It is read aloud automatically because the question was spoken.
   - Follow-up: "what if defrosting doesn't fix it?". Show the **condensing** stage and "Understood as …".
   - New issue with a **photo** of the nameplate or display. Show the **perceiving** stage, the "From your photo" card, and the model and fault code driving retrieval.
   - A tenant with illustrations on: the labelled AI illustration. Then a jailbreak attempt is blocked.
3. **Architecture (1 min 30 s).** The README diagram and the graph. Ports and adapters, so the whole product runs offline. Why voice goes through the API, why speech is turn-based, why page images come before generated images.
4. **Enterprise (1 min).** Managed identity with no keys, tenant and user isolation (show the IDOR test), Content Safety failing closed, EXIF stripping, TTLs, rate limits leading to APIM, and the Bicep.
5. **Next (30 s).** An evaluation harness first, then figure crops, realtime voice with CRAG as a tool, and private networking.
