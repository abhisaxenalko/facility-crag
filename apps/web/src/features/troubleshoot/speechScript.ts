import type { ResolutionAnswer } from '@/api/types';

const MAX_STEPS = 8;

/** Mirrors apps/api speech/script.py. Used only when there is no server voice (mock mode). */
export function speechScript(answer: ResolutionAnswer): string {
  const sentence = (t: string) => (/[.!?]$/.test(t.trim()) ? t.trim() : `${t.trim()}.`);
  const parts: string[] = [];
  if (answer.safetyWarnings.length) parts.push(`Safety first. ${answer.safetyWarnings.map(sentence).join(' ')}`);
  if (answer.requiresCertifiedTechnician) parts.push('This job needs a certified technician.');
  parts.push(sentence(answer.summary));
  for (const step of answer.steps.slice(0, MAX_STEPS)) {
    parts.push(`Step ${step.order}. ${sentence(step.instruction)}${step.caution ? ` Caution: ${sentence(step.caution)}` : ''}`);
  }
  if (answer.steps.length > MAX_STEPS) parts.push(`There are ${answer.steps.length - MAX_STEPS} more steps on screen.`);
  if (answer.escalateIf.length) parts.push(`Escalate if: ${answer.escalateIf.join('; ')}.`);
  return parts.join(' ');
}
