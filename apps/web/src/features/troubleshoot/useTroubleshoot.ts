import { useCallback, useEffect, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useApi } from '@/api/ApiContext';
import type { CragStage, GeneratedImage, InputMode, ResolutionAnswer, TroubleshootRequest } from '@/api/types';

export interface StageEntry {
  stage: CragStage;
  detail?: string;
}

export interface Turn {
  id: string;
  request: TroubleshootRequest;
  /** Local object URLs of the photos sent with this turn (not persisted). */
  photoPreviews: string[];
  stages: StageEntry[];
  answer?: ResolutionAnswer;
  turnIndex?: number;
  illustration?: GeneratedImage;
  error?: string;
  blocked?: boolean;
  status: 'uploading' | 'streaming' | 'done' | 'error' | 'cancelled';
}

export interface AnsweredTurn {
  key: string;
  sessionId: string;
  turnIndex: number;
  answer: ResolutionAnswer;
  inputMode: InputMode;
}

export interface AskInput extends Omit<TroubleshootRequest, 'sessionId' | 'attachments'> {
  photos?: File[];
  inputMode?: InputMode;
}

/** One troubleshooting conversation. The session id lives in the URL (?session=) so a refresh or a
 * shared link reloads the conversation, and follow-ups keep their context on the server. */
export function useTroubleshoot(onAnswer?: (turn: AnsweredTurn) => void) {
  const api = useApi();
  const [params, setParams] = useSearchParams();
  const [turns, setTurns] = useState<Turn[]>([]);
  const [sessionId, setSessionIdState] = useState<string | undefined>(params.get('session') ?? undefined);
  const [loadError, setLoadError] = useState<string>();
  const abortRef = useRef<AbortController | null>(null);
  const onAnswerRef = useRef(onAnswer);
  onAnswerRef.current = onAnswer;

  const setSessionId = useCallback(
    (id: string | undefined) => {
      setSessionIdState(id);
      setParams((p) => {
        const next = new URLSearchParams(p);
        if (id) next.set('session', id);
        else next.delete('session');
        return next;
      }, { replace: true });
    },
    [setParams],
  );

  // Reload an existing conversation once, on first render.
  const initialSession = useRef(sessionId);
  useEffect(() => {
    const id = initialSession.current;
    if (!id) return;
    api
      .getConversation(id)
      .then((conv) =>
        setTurns(
          conv.turns.map((t) => ({
            id: `${conv.id}-${t.index}`,
            request: { question: t.question, inputMode: t.inputMode, attachments: t.attachments },
            photoPreviews: [],
            stages: [],
            answer: t.answer,
            turnIndex: t.index,
            illustration: t.illustration ?? undefined,
            status: 'done' as const,
          })),
        ),
      )
      .catch(() => {
        setLoadError('That conversation could not be loaded. Starting a new one.');
        setSessionId(undefined);
      });
  }, [api, setSessionId]);

  const update = (id: string, fn: (t: Turn) => Turn) => setTurns((prev) => prev.map((t) => (t.id === id ? fn(t) : t)));

  const ask = useCallback(
    async ({ photos = [], ...req }: AskInput) => {
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;

      const id = crypto.randomUUID();
      const previews = photos.map((f) => URL.createObjectURL(f));
      setTurns((prev) => [
        ...prev,
        { id, request: { ...req, sessionId }, photoPreviews: previews, stages: [], status: photos.length ? 'uploading' : 'streaming' },
      ]);

      let sid = sessionId;
      try {
        let attachments: TroubleshootRequest['attachments'];
        if (photos.length) {
          const up = await api.uploadChatPhotos(photos, sid);
          sid = up.sessionId;
          attachments = up.attachments;
          setSessionId(sid);
          update(id, (t) => ({ ...t, status: 'streaming' }));
        }
        for await (const evt of api.troubleshoot({ ...req, sessionId: sid, attachments }, controller.signal)) {
          switch (evt.type) {
            case 'session':
              sid = evt.sessionId;
              if (evt.sessionId !== sessionId) setSessionId(evt.sessionId);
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
              update(id, (t) => ({ ...t, answer: evt.answer, turnIndex: evt.turnIndex, status: 'done' }));
              if (sid) {
                onAnswerRef.current?.({ key: id, sessionId: sid, turnIndex: evt.turnIndex, answer: evt.answer, inputMode: req.inputMode ?? 'text' });
              }
              break;
            case 'image':
              update(id, (t) => ({ ...t, illustration: evt.image }));
              break;
            case 'error':
              update(id, (t) => ({ ...t, error: evt.message, blocked: evt.code === 'content_blocked', status: 'error' }));
              break;
            case 'token':
              break; // structured answers arrive in `final`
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
    [api, sessionId, setSessionId],
  );

  const cancel = useCallback(() => abortRef.current?.abort(), []);
  const reset = useCallback(() => {
    abortRef.current?.abort();
    setTurns((prev) => {
      prev.forEach((t) => t.photoPreviews.forEach((u) => URL.revokeObjectURL(u)));
      return [];
    });
    setSessionId(undefined);
  }, [setSessionId]);

  const last = turns.at(-1)?.status;
  return { turns, sessionId, ask, cancel, reset, loadError, busy: last === 'streaming' || last === 'uploading' };
}
