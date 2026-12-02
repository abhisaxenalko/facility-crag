import { useCallback, useEffect, useRef, useState } from 'react';
import { useApi } from '@/api/ApiContext';
import type { AssetType, UploadTarget } from '@/api/types';
import { validateFile } from './fileTypes';

export type UploadItemStatus = 'pending' | 'uploading' | 'done' | 'failed' | 'rejected' | 'cancelled';

export interface UploadItem {
  id: string;
  file: File;
  /** Relative path when a folder was selected, otherwise the file name. */
  path: string;
  status: UploadItemStatus;
  progress: number;
  attempts: number;
  error?: string;
  target?: UploadTarget;
}

export interface UploadOptions {
  assetTypes: AssetType[];
  siteIds: string[];
}

const CONCURRENCY = 6;
const SAS_BATCH_SIZE = 100;
const MAX_ATTEMPTS = 3;
const RENDER_INTERVAL_MS = 250;

/**
 * Client-side queue for bulk uploads (thousands of files):
 * - asks the API for SAS URLs in batches of 100, so there are few round trips
 * - uploads directly to Blob Storage with bounded concurrency
 * - retries with exponential backoff
 * - keeps items in a ref and re-renders at most every 250 ms, so the UI stays responsive
 */
export function useUploadQueue() {
  const api = useApi();
  const items = useRef<Map<string, UploadItem>>(new Map());
  const controllers = useRef<Map<string, AbortController>>(new Map());
  const options = useRef<UploadOptions>({ assetTypes: [], siteIds: [] });
  const running = useRef(0);
  const fetchingTargets = useRef(false);
  const dirty = useRef(false);
  const [, setTick] = useState(0);

  useEffect(() => {
    const t = setInterval(() => {
      if (dirty.current) {
        dirty.current = false;
        setTick((n) => n + 1);
      }
    }, RENDER_INTERVAL_MS);
    return () => clearInterval(t);
  }, []);

  const patch = (id: string, p: Partial<UploadItem>) => {
    const it = items.current.get(id);
    if (it) items.current.set(id, { ...it, ...p });
    dirty.current = true;
  };

  const pump = useCallback(async () => {
    // 1. Fetch SAS targets for the next batch of pending items that don't have one yet.
    if (!fetchingTargets.current) {
      const needTargets = [...items.current.values()].filter((i) => i.status === 'pending' && !i.target).slice(0, SAS_BATCH_SIZE);
      if (needTargets.length > 0) {
        fetchingTargets.current = true;
        try {
          const targets = await api.createUploadBatch({
            ...options.current,
            files: needTargets.map((i) => ({
              clientFileId: i.id,
              fileName: i.path,
              contentType: i.file.type || 'application/octet-stream',
              sizeBytes: i.file.size,
            })),
          });
          for (const t of targets) patch(t.clientFileId, { target: t });
        } catch (e) {
          for (const i of needTargets) patch(i.id, { status: 'failed', error: e instanceof Error ? e.message : 'Could not start upload' });
        } finally {
          fetchingTargets.current = false;
        }
      }
    }

    // 2. Start uploads up to the concurrency limit.
    const ready = [...items.current.values()].filter((i) => i.status === 'pending' && i.target);
    while (running.current < CONCURRENCY && ready.length > 0) {
      const item = ready.shift()!;
      running.current++;
      void uploadOne(item).finally(() => {
        running.current--;
        void pump();
      });
    }

    // 3. If items still need targets, keep pumping.
    if ([...items.current.values()].some((i) => i.status === 'pending' && !i.target) && !fetchingTargets.current) {
      void pump();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [api]);

  const uploadOne = async (item: UploadItem) => {
    const controller = new AbortController();
    controllers.current.set(item.id, controller);
    patch(item.id, { status: 'uploading', attempts: item.attempts + 1, progress: 0 });
    try {
      await api.uploadToBlob(item.target!, item.file, (p) => patch(item.id, { progress: p }), controller.signal);
      await api.completeUpload(item.target!.documentId);
      patch(item.id, { status: 'done', progress: 1 });
    } catch (e) {
      if (e instanceof DOMException && e.name === 'AbortError') {
        patch(item.id, { status: 'cancelled' });
      } else if (item.attempts + 1 < MAX_ATTEMPTS) {
        await new Promise((r) => setTimeout(r, 1000 * 2 ** item.attempts));
        patch(item.id, { status: 'pending', attempts: item.attempts + 1 });
      } else {
        patch(item.id, { status: 'failed', error: e instanceof Error ? e.message : 'Upload failed' });
      }
    } finally {
      controllers.current.delete(item.id);
    }
  };

  const addFiles = useCallback(
    (files: File[], opts: UploadOptions) => {
      options.current = opts;
      for (const file of files) {
        const id = crypto.randomUUID();
        const rejected = validateFile(file);
        items.current.set(id, {
          id,
          file,
          path: (file as File & { webkitRelativePath?: string }).webkitRelativePath || file.name,
          status: rejected ? 'rejected' : 'pending',
          progress: 0,
          attempts: 0,
          error: rejected ?? undefined,
        });
      }
      dirty.current = true;
      void pump();
    },
    [pump],
  );

  const cancelAll = useCallback(() => {
    for (const it of items.current.values()) if (it.status === 'pending') patch(it.id, { status: 'cancelled' });
    for (const c of controllers.current.values()) c.abort();
  }, []);

  const retryFailed = useCallback(() => {
    for (const it of items.current.values()) {
      if (it.status === 'failed' || it.status === 'cancelled') patch(it.id, { status: 'pending', attempts: 0, error: undefined });
    }
    void pump();
  }, [pump]);

  const clearFinished = useCallback(() => {
    for (const it of [...items.current.values()]) {
      if (it.status === 'done' || it.status === 'rejected') items.current.delete(it.id);
    }
    dirty.current = true;
  }, []);

  const all = [...items.current.values()];
  const count = (s: UploadItemStatus) => all.filter((i) => i.status === s).length;
  const totalBytes = all.reduce((n, i) => n + (i.status === 'rejected' ? 0 : i.file.size), 0);
  const sentBytes = all.reduce((n, i) => n + (i.status === 'rejected' ? 0 : i.file.size * i.progress), 0);

  return {
    items: all,
    stats: {
      total: all.length,
      pending: count('pending'),
      uploading: count('uploading'),
      done: count('done'),
      failed: count('failed'),
      rejected: count('rejected'),
      cancelled: count('cancelled'),
      overallProgress: totalBytes ? sentBytes / totalBytes : 0,
      totalBytes,
    },
    addFiles,
    cancelAll,
    retryFailed,
    clearFinished,
  };
}
