import type { Api } from './client';
import type { CragStage, IngestionStatus, KnowledgeDocument, ResolutionAnswer, StreamEvent } from './types';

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
    { id: 'c1', title: 'Contoso HVAC SOP-114: Split System First Response', source: 'tenant_kb', page: 3, snippet: 'Before any panel work, confirm mode and setpoint, and record any fault code shown on the indoor display...' },
    { id: 'c2', title: 'OEM Service Manual: Inverter Split 24k BTU', source: 'tenant_kb', page: 41, snippet: 'Run capacitor tolerance ±6%. Replace if measured capacitance falls outside tolerance...' },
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

/** Simulates the CRAG pipeline: AC questions take the "correct" path, anything else takes the corrective path. */
async function* mockTroubleshoot(question: string, signal?: AbortSignal): AsyncGenerator<StreamEvent> {
  const isAc = /\b(ac|a\/c|air ?con|cooling|hvac|split)\b/i.test(question);
  yield { type: 'session', sessionId: crypto.randomUUID() };

  const stages: [CragStage, string][] = isAc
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

  for (const [stage, detail] of stages) {
    await sleep(550, signal);
    yield { type: 'stage', stage, detail };
  }
  await sleep(300, signal);
  yield { type: 'final', answer: isAc ? acAnswer : fallbackAnswer(question) };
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
      },
      sites: [
        { id: 'hq', name: 'HQ Tower, Mumbai' },
        { id: 'b2', name: 'Building B, Pune' },
        { id: 'dc1', name: 'Data Centre 1' },
      ],
    };
  },
  troubleshoot: (req, signal) => mockTroubleshoot(req.question, signal),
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

