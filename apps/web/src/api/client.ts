import { env } from '@/config/env';
import { readSse } from './sse';
import { mockApi } from './mock';
import { putBlob } from './blobUpload';
import type {
  Attachment,
  ChatUploadResponse,
  Conversation,
  CreateUploadBatchRequest,
  FeedbackRequest,
  KnowledgeDocument,
  MeResponse,
  Paged,
  StreamEvent,
  TranscriptionResponse,
  TroubleshootRequest,
  UploadTarget,
} from './types';

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    public correlationId?: string,
  ) {
    super(message);
  }
}

export interface Api {
  getMe(): Promise<MeResponse>;
  troubleshoot(req: TroubleshootRequest, signal?: AbortSignal): AsyncGenerator<StreamEvent>;
  sendFeedback(req: FeedbackRequest): Promise<void>;
  /** Asks the API for per-file SAS URLs. Files then go straight to Blob Storage, not through the API. */
  createUploadBatch(req: CreateUploadBatchRequest): Promise<UploadTarget[]>;
  uploadToBlob(target: UploadTarget, file: File, onProgress: (fraction: number) => void, signal?: AbortSignal): Promise<void>;
  /** Tells the API the blob is complete so ingestion (parse → chunk → embed → index) starts. */
  completeUpload(documentId: string): Promise<void>;
  listDocuments(params: { search?: string; continuationToken?: string }): Promise<Paged<KnowledgeDocument>>;

  // ---------- multimodal chat ----------
  /** Uploads photos straight to Blob Storage (write-only SAS) and returns their attachment paths. */
  uploadChatPhotos(files: File[], sessionId?: string): Promise<{ sessionId: string; attachments: Attachment[] }>;
  /** Speech to text. The transcript is shown for the user to confirm before it is sent. */
  transcribe(audio: Blob): Promise<TranscriptionResponse>;
  /** Spoken version of an answer the server generated. null = no server voice (mock mode). */
  synthesize(sessionId: string, turnIndex: number): Promise<Blob | null>;
  getConversation(sessionId: string): Promise<Conversation>;
}

type TokenProvider = () => Promise<string>;

function createHttpApi(getToken: TokenProvider): Api {
  async function request(path: string, init: RequestInit = {}): Promise<Response> {
    const token = await getToken();
    const isForm = init.body instanceof FormData; // the browser sets the multipart boundary
    const res = await fetch(`${env.apiBaseUrl}${path}`, {
      ...init,
      headers: {
        ...(isForm ? {} : { 'Content-Type': 'application/json' }),
        Authorization: `Bearer ${token}`,
        'x-correlation-id': crypto.randomUUID(),
        ...init.headers,
      },
    });
    if (!res.ok) {
      throw new ApiError(res.status, (await res.text()) || res.statusText, res.headers.get('x-correlation-id') ?? undefined);
    }
    return res;
  }

  return {
    async getMe() {
      return (await request('/me')).json();
    },
    async *troubleshoot(req, signal) {
      const res = await request('/troubleshoot', {
        method: 'POST',
        body: JSON.stringify(req),
        headers: { Accept: 'text/event-stream' },
        signal,
      });
      if (!res.body) throw new ApiError(500, 'Empty stream');
      yield* readSse(res.body, signal);
    },
    async sendFeedback(req) {
      await request('/feedback', { method: 'POST', body: JSON.stringify(req) });
    },
    async createUploadBatch(req) {
      return (await request('/knowledge/upload-batches', { method: 'POST', body: JSON.stringify(req) })).json();
    },
    uploadToBlob: (target, file, onProgress, signal) => putBlob(target.uploadUrl, file, onProgress, signal),
    async completeUpload(documentId) {
      await request(`/knowledge/documents/${encodeURIComponent(documentId)}/complete`, { method: 'POST' });
    },
    async listDocuments({ search, continuationToken }) {
      const q = new URLSearchParams();
      if (search) q.set('search', search);
      if (continuationToken) q.set('continuationToken', continuationToken);
      return (await request(`/knowledge/documents?${q}`)).json();
    },
    async uploadChatPhotos(files, sessionId) {
      const body = {
        sessionId,
        files: files.map((f) => ({ fileName: f.name, contentType: f.type, sizeBytes: f.size })),
      };
      const res: ChatUploadResponse = await (await request('/chat/uploads', { method: 'POST', body: JSON.stringify(body) })).json();
      const pairs = res.targets.map((t, i) => ({ target: t, file: files[i]! }));
      await Promise.all(pairs.map(({ target, file }) => putBlob(target.uploadUrl, file, () => {})));
      return {
        sessionId: res.sessionId,
        attachments: pairs.map(({ target, file }) => ({ blobPath: target.blobPath, contentType: file.type as Attachment['contentType'] })),
      };
    },
    async transcribe(audio) {
      const form = new FormData();
      const ext = audio.type.includes('ogg') ? 'ogg' : audio.type.includes('mp4') ? 'mp4' : 'webm';
      form.append('audio', audio, `recording.${ext}`);
      return (await request('/speech/transcribe', { method: 'POST', body: form })).json();
    },
    async synthesize(sessionId, turnIndex) {
      const res = await request('/speech/synthesize', { method: 'POST', body: JSON.stringify({ sessionId, turnIndex }) });
      return res.blob();
    },
    async getConversation(sessionId) {
      return (await request(`/conversations/${encodeURIComponent(sessionId)}`)).json();
    },
  };
}

export function createApi(getToken: TokenProvider): Api {
  return env.apiMode === 'mock' ? mockApi : createHttpApi(getToken);
}
