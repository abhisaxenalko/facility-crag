/** DTOs shared with the CRAG API. Keep in sync with apps/api schemas (Phase 2). */

export interface Site {
  id: string;
  name: string;
}

export interface TenantProfile {
  id: string;
  name: string;
  plan: 'standard' | 'premium';
  externalFallbackEnabled: boolean;
  safetyNotice?: string;
}

export interface MeResponse {
  tenant: TenantProfile;
  sites: Site[];
}

export type AssetType = 'hvac_split' | 'hvac_vrf' | 'chiller' | 'ahu' | 'boiler' | 'electrical' | 'plumbing' | 'lift' | 'other';

export interface TroubleshootRequest {
  sessionId?: string;
  question: string;
  siteId?: string;
  assetType?: AssetType;
  assetModel?: string;
}

/** Stages of the Corrective RAG pipeline, streamed so technicians see progress. */
export type CragStage =
  | 'retrieving'
  | 'grading'
  | 'refining'
  | 'rewriting'
  | 'external_search'
  | 'generating'
  | 'verifying';

/** Which corrective branch produced the answer. */
export type CragPath = 'internal' | 'internal_plus_external' | 'insufficient';

export interface Citation {
  id: string;
  title: string;
  source: 'tenant_kb' | 'external';
  page?: number;
  url?: string;
  snippet: string;
}

export interface ResolutionStep {
  order: number;
  instruction: string;
  caution?: string;
  citationIds: string[];
}

export interface ResolutionAnswer {
  summary: string;
  safetyWarnings: string[];
  requiresCertifiedTechnician: boolean;
  toolsAndParts: string[];
  steps: ResolutionStep[];
  verification: string[];
  escalateIf: string[];
  citations: Citation[];
  cragPath: CragPath;
  confidence: number; // 0..1
}

export type StreamEvent =
  | { type: 'session'; sessionId: string }
  | { type: 'stage'; stage: CragStage; detail?: string }
  | { type: 'token'; text: string }
  | { type: 'final'; answer: ResolutionAnswer }
  | { type: 'error'; message: string };

export type FeedbackOutcome = 'fixed' | 'not_fixed' | 'escalated';

export interface FeedbackRequest {
  sessionId: string;
  helpful?: boolean;
  outcome?: FeedbackOutcome;
  comment?: string;
}

// ---------- Knowledge base ingestion ----------

export type IngestionStatus = 'uploading' | 'queued' | 'parsing' | 'indexing' | 'ready' | 'failed';

export interface KnowledgeDocument {
  id: string;
  fileName: string;
  contentType: string;
  sizeBytes: number;
  status: IngestionStatus;
  assetTypes: AssetType[];
  siteIds: string[];
  uploadedAt: string;
  error?: string;
  chunkCount?: number;
}

export interface UploadTarget {
  clientFileId: string;
  documentId: string;
  /** Short-lived, write-only user-delegation SAS URL for the tenant's blob container. */
  uploadUrl: string;
}

export interface CreateUploadBatchRequest {
  files: { clientFileId: string; fileName: string; contentType: string; sizeBytes: number }[];
  assetTypes: AssetType[];
  siteIds: string[];
}

export interface Paged<T> {
  items: T[];
  continuationToken?: string;
  totalCount?: number | null; // the API sends null when it does not count
}
