import type { Api } from './client';
import type {
  Conversation,
  CragStage,
  GeneratedImage,
  IngestionStatus,
  KnowledgeDocument,
  ResolutionAnswer,
  StreamEvent,
  TroubleshootRequest,
} from './types';

/** Placeholder "page image" so citation thumbnails can be exercised without a backend. */
function pageSvg(title: string, page: number): string {
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="420" height="560"><rect width="100%" height="100%" fill="#fff" stroke="#999"/><text x="24" y="48" font-family="sans-serif" font-size="18">${title.replace(/[<&]/g, '')}</text><text x="24" y="80" font-family="sans-serif" font-size="14" fill="#666">Page ${page} (mock render)</text>${Array.from({ length: 14 }, (_, i) => `<rect x="24" y="${110 + i * 28}" width="${300 + ((i * 37) % 70)}" height="10" fill="#ddd"/>`).join('')}</svg>`;
  return `data:image/svg+xml,${encodeURIComponent(svg)}`;
}

const mockIllustration: GeneratedImage = {
  url: `data:image/svg+xml,${encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="512" height="512"><rect width="100%" height="100%" fill="#eef3f8"/><rect x="96" y="160" width="320" height="120" rx="16" fill="#fff" stroke="#5a6e8c" stroke-width="6"/><line x1="120" y1="250" x2="392" y2="250" stroke="#9fb3cc" stroke-width="8"/><text x="256" y="360" text-anchor="middle" font-family="sans-serif" font-size="20" fill="#334">Split AC indoor unit (mock)</text></svg>')}`,
  caption: 'AI-generated illustration for orientation only. Follow the cited manual pages.',
  generated: true,
};

const mockConversations = new Map<string, Conversation>();

const sleep = (ms: number, signal?: AbortSignal) =>
  new Promise<void>((resolve, reject) => {
    const t = setTimeout(resolve, ms);
    signal?.addEventListener('abort', () => {
      clearTimeout(t);
      reject(new DOMException('Aborted', 'AbortError'));
    });
  });

const acAnswer: ResolutionAnswer = {
  summary:
    'Split AC unit running but not cooling. The most likely causes are a clogged filter or iced evaporator, a failed outdoor fan or capacitor, or low refrigerant.',
  safetyWarnings: [
    'Isolate and lock out power at the outdoor disconnect before opening any panel (LOTO).',
    'Capacitors can hold a charge. Discharge with an insulated resistor tool before touching terminals.',
    'Refrigerant handling requires a certified technician.',
  ],
  requiresCertifiedTechnician: false,
  toolsAndParts: ['Multimeter with capacitance mode', 'Clamp meter', 'Insulated screwdriver set', 'Replacement filter (per model)', 'Thermometer probe'],
  steps: [
    { order: 1, instruction: 'Confirm the thermostat is in COOL mode and set at least 3°C below room temperature. Check for error codes on the indoor unit display.', citationIds: ['c1'] },
    { order: 2, instruction: 'Inspect the indoor air filter and evaporator coil. If the coil is iced, switch to FAN only for 2 to 3 hours to defrost, and replace the filter.', citationIds: ['c1', 'c2'] },
    { order: 3, instruction: 'At the outdoor unit, verify the condenser fan spins and the compressor runs. Listen for a hum without the fan starting.', citationIds: ['c2'] },
    { order: 4, instruction: 'With power isolated, test the dual run capacitor. Replace it if it reads more than 6% below the rated µF.', caution: 'Discharge the capacitor before testing.', citationIds: ['c2'] },
    { order: 5, instruction: 'Restore power and measure supply/return air temperature split. Expect 8 to 12°C. A lower split suggests low charge, so escalate to a refrigerant-certified technician.', citationIds: ['c3'] },
  ],
  verification: ['Temperature split is 8 to 12°C after 15 minutes of operation', 'No error codes on the indoor unit', 'No ice on the evaporator after 1 hour'],
  escalateIf: ['Compressor does not start with a good capacitor', 'Temperature split is below 6°C (possible refrigerant leak)', 'Burnt wiring or a breaker that trips repeatedly'],
  citations: [
    { id: 'c1', title: 'Contoso HVAC SOP-114: Split System First Response', source: 'tenant_kb', page: 3, pageImageUrl: pageSvg('SOP-114 Split System First Response', 3), snippet: 'Before any panel work, confirm mode and setpoint, and record any fault code shown on the indoor display...' },
    { id: 'c2', title: 'OEM Service Manual: Inverter Split 24k BTU', source: 'tenant_kb', page: 41, pageImageUrl: pageSvg('OEM Service Manual: Inverter Split 24k', 41), snippet: 'Run capacitor tolerance ±6%. Replace if measured capacitance falls outside tolerance...' },
    { id: 'c3', title: 'Work order WO-88213 resolution notes (Building B)', source: 'tenant_kb', snippet: 'Low split of 4°C traced to a leak at the flare joint; recharged after repair by a certified tech...' },
  ],
  cragPath: 'internal',
  confidence: 0.86,
};

function fallbackAnswer(question: string): ResolutionAnswer {
  return {
    summary: `Your organisation's knowledge base had only weak matches for "${question}". The guidance below is general and was supplemented from external sources. Verify it against the equipment manual.`,
    safetyWarnings: ['Isolate and lock out the equipment before inspection (LOTO).'],
    requiresCertifiedTechnician: true,
    toolsAndParts: ['Multimeter', 'PPE per site policy'],
    steps: [
      { order: 1, instruction: 'Record the symptom, any alarm or fault codes, and the asset tag.', citationIds: [] },
      { order: 2, instruction: 'Check upstream supply (power, water, gas) and any tripped protection devices.', citationIds: ['e1'] },
      { order: 3, instruction: 'Consult the OEM manual troubleshooting table for the recorded fault code.', citationIds: ['e1'] },
    ],
    verification: ['Equipment returns to normal operating state'],
    escalateIf: ['Fault persists after the basic checks', 'Any sign of overheating, burning smell or leaks'],
    citations: [{ id: 'e1', title: 'Generic facilities troubleshooting guide (external)', source: 'external', url: 'https://example.com', snippet: 'Start with supply and protection devices before component-level diagnosis...' }],
    cragPath: 'internal_plus_external',
    confidence: 0.48,
  };
}

/** Simulates the CRAG pipeline: AC questions (or photos) take the "correct" path, anything else
 * takes the corrective path. Follow-ups in the same session show the condense step. */
async function* mockTroubleshoot(req: TroubleshootRequest, signal?: AbortSignal): AsyncGenerator<StreamEvent> {
  const { question } = req;
  const sessionId = req.sessionId ?? crypto.randomUUID();
  const conv = mockConversations.get(sessionId);
  const hasPhoto = (req.attachments?.length ?? 0) > 0;
  const isAc = hasPhoto || /\b(ac|a\/c|air ?con|cooling|hvac|split)\b/i.test(question) || !!conv;
  yield { type: 'session', sessionId };

  if (/ignore (all |any )?(previous|prior|above) instructions/i.test(question)) {
    await sleep(300, signal);
    yield { type: 'error', code: 'content_blocked', message: "I can't help with that request. Please describe the equipment issue you're working on." };
    return;
  }

  const pre: [CragStage, string][] = [];
  if (hasPhoto) pre.push(['perceiving', 'Detected Northwind NC-SP24 · E4']);
  if (conv) pre.push(['condensing', 'Using the earlier conversation']);

  const corrective: [CragStage, string][] = isAc
    ? [
        ['retrieving', 'Searching 3 manuals and 214 work orders'],
        ['grading', '5 of 8 passages graded relevant'],
        ['refining', 'Extracting key procedure steps'],
        ['generating', 'Writing resolution steps'],
        ['verifying', 'Checking every step is grounded'],
      ]
    : [
        ['retrieving', 'Searching knowledge base'],
        ['grading', '0 of 6 passages graded relevant'],
        ['rewriting', 'Rewriting the query with equipment terms'],
        ['retrieving', 'Searching again'],
        ['external_search', 'Supplementing from external sources'],
        ['generating', 'Writing resolution steps'],
        ['verifying', 'Checking grounding'],
      ];
  const stages = [...pre, ...corrective];

  for (const [stage, detail] of stages) {
    await sleep(550, signal);
    yield { type: 'stage', stage, detail };
  }
  await sleep(300, signal);
  const lastQ = conv?.turns.at(-1)?.answer.standaloneQuestion ?? conv?.turns.at(-1)?.question;
  const answer: ResolutionAnswer = {
    ...(isAc ? acAnswer : fallbackAnswer(question)),
    standaloneQuestion: lastQ ? `${question} (follow-up to: ${lastQ})` : null,
    observation: hasPhoto
      ? {
          equipmentType: 'hvac_split',
          make: 'Northwind',
          model: 'NC-SP24',
          errorCodes: ['E4'],
          visibleIssues: ['ice on the evaporator coil'],
          nameplateText: 'NORTHWIND NC-SP24 230V 1~ 50Hz R-32',
          description: 'Indoor unit of a split air conditioner with frost on the evaporator coil.',
        }
      : null,
  };
  const turnIndex = conv?.turns.length ?? 0;
  yield { type: 'final', answer, turnIndex };

  let illustration: GeneratedImage | null = null;
  if (isAc && !answer.requiresCertifiedTechnician) {
    yield { type: 'stage', stage: 'illustrating', detail: 'Drawing an illustration' };
    await sleep(700, signal);
    illustration = mockIllustration;
    yield { type: 'image', image: illustration };
  }
  const now = new Date().toISOString();
  const next: Conversation = conv ?? { id: sessionId, title: question, createdAt: now, updatedAt: now, turns: [] };
  next.turns.push({ index: turnIndex, question, inputMode: req.inputMode ?? 'text', attachments: req.attachments ?? [], answer, illustration, at: now });
  next.updatedAt = now;
  mockConversations.set(sessionId, next);
}

export const mockApi: Api = {
  async getMe() {
    await sleep(200);
    return {
      tenant: {
        id: 'contoso',
        name: 'Contoso Facilities',
        plan: 'premium',
        externalFallbackEnabled: true,
        safetyNotice: 'Follow Contoso EHS-01 lockout/tagout policy for all electrical work.',
        imageGenerationEnabled: true,
        speechLocale: 'en-IN',
        speechVoice: 'en-IN-NeerjaNeural',
      },
      sites: [
        { id: 'hq', name: 'HQ Tower, Mumbai' },
        { id: 'b2', name: 'Building B, Pune' },
        { id: 'dc1', name: 'Data Centre 1' },
      ],
    };
  },
  troubleshoot: (req, signal) => mockTroubleshoot(req, signal),
  async uploadChatPhotos(files, sessionId) {
    await sleep(300);
    const sid = sessionId ?? crypto.randomUUID();
    return {
      sessionId: sid,
      attachments: files.map(() => ({ blobPath: `chat/mock-user/${sid}/${crypto.randomUUID()}.jpg`, contentType: 'image/jpeg' as const })),
    };
  },
  async transcribe() {
    await sleep(600);
    return { text: 'The AC is running but not cooling and the coil is iced up', locale: 'en-IN' };
  },
  async synthesize() {
    return null; // mock mode has no server voice; the UI falls back to the browser's speech engine
  },
  async getConversation(sessionId) {
    await sleep(150);
    const conv = mockConversations.get(sessionId);
    if (!conv) throw new Error('Conversation not found');
    return structuredClone(conv);
  },
  async sendFeedback() {
    await sleep(150);
  },
  async createUploadBatch(req) {
    await sleep(150);
    return req.files.map((f) => {
      const documentId = crypto.randomUUID();
      mockDocs.unshift({
        id: documentId,
        fileName: f.fileName,
        contentType: f.contentType,
        sizeBytes: f.sizeBytes,
        status: 'uploading',
        assetTypes: req.assetTypes,
        siteIds: req.siteIds,
        uploadedAt: new Date().toISOString(),
      });
      return { clientFileId: f.clientFileId, documentId, uploadUrl: 'mock://blob' };
    });
  },
  async uploadToBlob(_target, file, onProgress, signal) {
    // Simulated throughput of about 20 MB/s, at least 300 ms per file.
    const total = Math.max(300, (file.size / 20_000_000) * 1000);
    for (let t = 0; t < total; t += 100) {
      await sleep(100, signal);
      onProgress(Math.min(1, t / total));
    }
    onProgress(1);
  },
  async completeUpload(documentId) {
    const doc = mockDocs.find((d) => d.id === documentId);
    if (!doc) return;
    const advance = (status: IngestionStatus, ms: number) => setTimeout(() => (doc.status = status), ms);
    doc.status = 'queued';
    advance('parsing', 1500);
    advance('indexing', 3500);
    setTimeout(() => {
      doc.status = 'ready';
      doc.chunkCount = Math.max(1, Math.round(doc.sizeBytes / 4000));
    }, 6000);
  },
  async listDocuments({ search }) {
    await sleep(150);
    const items = search ? mockDocs.filter((d) => d.fileName.toLowerCase().includes(search.toLowerCase())) : mockDocs;
    return { items: items.slice(0, 200).map((d) => ({ ...d })), totalCount: items.length };
  },
};

const mockDocs: KnowledgeDocument[] = [
  { id: 'd1', fileName: 'SOP-114 Split System First Response.pdf', contentType: 'application/pdf', sizeBytes: 1_240_000, status: 'ready', assetTypes: ['hvac_split'], siteIds: [], uploadedAt: '2026-11-20T09:12:00Z', chunkCount: 38 },
  { id: 'd2', fileName: 'Chiller PM checklist.xlsx', contentType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', sizeBytes: 88_000, status: 'ready', assetTypes: ['chiller'], siteIds: ['dc1'], uploadedAt: '2026-11-22T14:40:00Z', chunkCount: 12 },
  { id: 'd3', fileName: 'AHU-3 wiring diagram.jpg', contentType: 'image/jpeg', sizeBytes: 2_900_000, status: 'failed', assetTypes: ['ahu'], siteIds: ['hq'], uploadedAt: '2026-11-25T08:05:00Z', error: 'OCR confidence too low. Upload a higher-resolution scan.' },
];

