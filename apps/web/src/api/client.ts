import { env } from '@/config/env';
import { readSse } from './sse';
import { mockApi } from './mock';
import { putBlob } from './blobUpload';
import type {
  CreateUploadBatchRequest,
  FeedbackRequest,
  KnowledgeDocument,
  MeResponse,
  Paged,
  StreamEvent,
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
}

type TokenProvider = () => Promise<string>;

function createHttpApi(getToken: TokenProvider): Api {
  async function request(path: string, init: RequestInit = {}): Promise<Response> {
    const token = await getToken();
    const res = await fetch(`${env.apiBaseUrl}${path}`, {
      ...init,
      headers: {
        'Content-Type': 'application/json',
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
  };
}

export function createApi(getToken: TokenProvider): Api {
  return env.apiMode === 'mock' ? mockApi : createHttpApi(getToken);
}
