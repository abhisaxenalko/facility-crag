import { useCallback, useRef, useState } from 'react';
import { useApi } from '@/api/ApiContext';
import type { CragStage, ResolutionAnswer, TroubleshootRequest } from '@/api/types';

export interface StageEntry {
  stage: CragStage;
  detail?: string;
}

export interface Turn {
  id: string;
  request: TroubleshootRequest;
  stages: StageEntry[];
  answer?: ResolutionAnswer;
  error?: string;
  status: 'streaming' | 'done' | 'error' | 'cancelled';
}

export function useTroubleshoot() {
  const api = useApi();
  const [turns, setTurns] = useState<Turn[]>([]);
  const [sessionId, setSessionId] = useState<string>();
  const abortRef = useRef<AbortController | null>(null);

  const update = (id: string, fn: (t: Turn) => Turn) => setTurns((prev) => prev.map((t) => (t.id === id ? fn(t) : t)));

  const ask = useCallback(
    async (req: Omit<TroubleshootRequest, 'sessionId'>) => {
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;

      const id = crypto.randomUUID();
      setTurns((prev) => [...prev, { id, request: { ...req, sessionId }, stages: [], status: 'streaming' }]);

      try {
        for await (const evt of api.troubleshoot({ ...req, sessionId }, controller.signal)) {
          switch (evt.type) {
            case 'session':
              setSessionId(evt.sessionId);
              break;
            case 'stage':
              update(id, (t) => {
                // A repeated stage (e.g. "grading" then "grading: 5 of 8 relevant") updates the last entry.
                const last = t.stages.at(-1);
                const entry = { stage: evt.stage, detail: evt.detail ?? last?.detail };
                return last?.stage === evt.stage
                  ? { ...t, stages: [...t.stages.slice(0, -1), entry] }
                  : { ...t, stages: [...t.stages, { stage: evt.stage, detail: evt.detail }] };
              });
              break;
            case 'final':
              update(id, (t) => ({ ...t, answer: evt.answer, status: 'done' }));
              break;
            case 'error':
              update(id, (t) => ({ ...t, error: evt.message, status: 'error' }));
              break;
            case 'token':
              break; // structured answers arrive in `final`; tokens reserved for free-text follow-ups
          }
        }
      } catch (e) {
        if (e instanceof DOMException && e.name === 'AbortError') {
          update(id, (t) => ({ ...t, status: 'cancelled' }));
        } else {
          update(id, (t) => ({ ...t, error: e instanceof Error ? e.message : String(e), status: 'error' }));
        }
      }
    },
    [api, sessionId],
  );

  const cancel = useCallback(() => abortRef.current?.abort(), []);
  const reset = useCallback(() => {
    abortRef.current?.abort();
    setTurns([]);
    setSessionId(undefined);
  }, []);

  return { turns, sessionId, ask, cancel, reset, busy: turns.at(-1)?.status === 'streaming' };
}
