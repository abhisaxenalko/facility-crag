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
  imageGenerationEnabled?: boolean;
  speechLocale?: string;
  speechVoice?: string;
}

export interface MeResponse {
  tenant: TenantProfile;
  sites: Site[];
}

export type AssetType = 'hvac_split' | 'hvac_vrf' | 'chiller' | 'ahu' | 'boiler' | 'electrical' | 'plumbing' | 'lift' | 'other';

export type InputMode = 'text' | 'voice';
export type ImageMediaType = 'image/jpeg' | 'image/png' | 'image/webp';

/** A photo uploaded with a chat upload URL; the API checks the path belongs to the caller. */
export interface Attachment {
  blobPath: string;
  contentType: ImageMediaType;
}

export interface TroubleshootRequest {
  sessionId?: string;
  question: string;
  siteId?: string;
  assetType?: AssetType;
  assetModel?: string;
  attachments?: Attachment[];
  inputMode?: InputMode;
}

/** What the vision model saw in the user's photo. */
export interface ImageObservation {
  equipmentType?: AssetType | null;
  make?: string | null;
  model?: string | null;
  errorCodes: string[];
  visibleIssues: string[];
  nameplateText?: string | null;
  description: string;
}

/** Stages of the Corrective RAG pipeline, streamed so technicians see progress. */
export type CragStage =
  | 'perceiving'
  | 'condensing'
  | 'retrieving'
  | 'grading'
  | 'refining'
  | 'rewriting'
  | 'external_search'
  | 'generating'
  | 'verifying'
  | 'illustrating';

/** Which corrective branch produced the answer. */
export type CragPath = 'internal' | 'internal_plus_external' | 'insufficient';

export interface Citation {
  id: string;
  title: string;
  source: 'tenant_kb' | 'external';
  page?: number;
  url?: string;
  snippet: string;
  documentId?: string | null;
  /** Short-lived read URL for the rendered source page (PDF sources only). */
  pageImageUrl?: string | null;
}

/** An AI-generated illustration. Always shown with its "illustrative only" caption. */
export interface GeneratedImage {
  url: string;
  caption: string;
  generated: boolean;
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
  /** The follow-up rewritten with conversation context, when it differs from what was asked. */
  standaloneQuestion?: string | null;
  observation?: ImageObservation | null;
}

export type StreamEvent =
  | { type: 'session'; sessionId: string }
  | { type: 'stage'; stage: CragStage; detail?: string }
  | { type: 'token'; text: string }
  | { type: 'final'; answer: ResolutionAnswer; turnIndex: number }
  | { type: 'image'; image: GeneratedImage }
  | { type: 'error'; message: string; code?: 'content_blocked' };

export interface ConversationTurn {
  index: number;
  question: string;
  inputMode: InputMode;
  attachments: Attachment[];
  answer: ResolutionAnswer;
  illustration?: GeneratedImage | null;
  at: string;
}

export interface Conversation {
  id: string;
  title: string;
  createdAt: string;
  updatedAt: string;
  turns: ConversationTurn[];
}

export interface ChatUploadResponse {
  sessionId: string;
  targets: { blobPath: string; uploadUrl: string }[];
}

export interface TranscriptionResponse {
  text: string;
  locale: string;
}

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
