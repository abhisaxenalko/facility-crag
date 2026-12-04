import { useCallback, useEffect, useRef, useState } from 'react';
import { useApi } from '@/api/ApiContext';
import type { ResolutionAnswer } from '@/api/types';
import { speechScript } from './speechScript';

/** Plays the server-synthesised voice for an answer; one answer plays at a time. */
export function useSpeaker() {
  const api = useApi();
  const [playing, setPlaying] = useState<string>(); // key of the answer being read
  const [loading, setLoading] = useState<string>();
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const urlRef = useRef<string>();

  const stop = useCallback(() => {
    audioRef.current?.pause();
    audioRef.current = null;
    if (urlRef.current) URL.revokeObjectURL(urlRef.current);
    urlRef.current = undefined;
    window.speechSynthesis?.cancel();
    setPlaying(undefined);
  }, []);

  const speak = useCallback(
    async (key: string, sessionId: string, turnIndex: number, answer: ResolutionAnswer, lang?: string) => {
      stop();
      setLoading(key);
      try {
        const audio = await api.synthesize(sessionId, turnIndex);
        if (audio) {
          urlRef.current = URL.createObjectURL(audio);
          const el = new Audio(urlRef.current);
          audioRef.current = el;
          el.onended = stop;
          setPlaying(key);
          await el.play();
        } else if (window.speechSynthesis) {
          const u = new SpeechSynthesisUtterance(speechScript(answer));
          if (lang) u.lang = lang;
          u.onend = () => setPlaying(undefined);
          setPlaying(key);
          window.speechSynthesis.speak(u);
        }
      } catch {
        stop(); // autoplay blocked or synthesis failed: the answer is still on screen
      } finally {
        setLoading(undefined);
      }
    },
    [api, stop],
  );

  useEffect(() => stop, [stop]);
  return { speak, stop, playing, loading };
}
