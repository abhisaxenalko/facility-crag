import { Badge, Spinner, Text, makeStyles, tokens } from '@fluentui/react-components';
import { CheckmarkCircle16Filled } from '@fluentui/react-icons';
import type { CragPath, CragStage } from '@/api/types';
import type { StageEntry } from './useTroubleshoot';

const labels: Record<CragStage, string> = {
  perceiving: 'Reading your photo',
  condensing: 'Using the conversation so far',
  retrieving: 'Searching knowledge base',
  grading: 'Checking relevance',
  refining: 'Refining knowledge',
  rewriting: 'Rewriting query',
  external_search: 'Searching external sources',
  generating: 'Writing steps',
  verifying: 'Verifying grounding',
  illustrating: 'Drawing an illustration',
};

const useStyles = makeStyles({
  list: { display: 'flex', flexDirection: 'column', gap: tokens.spacingVerticalXS, margin: 0, padding: 0, listStyle: 'none' },
  row: { display: 'flex', alignItems: 'center', gap: tokens.spacingHorizontalS },
  done: { color: tokens.colorPaletteGreenForeground1 },
  detail: { color: tokens.colorNeutralForeground3 },
});

export function CragProgress({ stages, running }: { stages: StageEntry[]; running: boolean }) {
  const s = useStyles();
  return (
    <ol className={s.list} aria-label="Answer progress" aria-live="polite">
      {stages.map((st, i) => {
        const active = running && i === stages.length - 1;
        return (
          <li key={i} className={s.row}>
            {active ? <Spinner size="extra-tiny" /> : <CheckmarkCircle16Filled className={s.done} />}
            <Text weight={active ? 'semibold' : 'regular'}>{labels[st.stage]}</Text>
            {st.detail && <Text size={200} className={s.detail}>{st.detail}</Text>}
          </li>
        );
      })}
    </ol>
  );
}

const pathInfo: Record<CragPath, { label: string; color: 'success' | 'warning' | 'danger' }> = {
  internal: { label: "From your organisation's documents", color: 'success' },
  internal_plus_external: { label: 'Supplemented with external sources', color: 'warning' },
  insufficient: { label: 'Insufficient information, escalate', color: 'danger' },
};

export function CragPathBadge({ path, confidence }: { path: CragPath; confidence: number }) {
  const info = pathInfo[path];
  return (
    <Badge appearance="tint" color={info.color} size="large">
      {info.label} · {Math.round(confidence * 100)}% confidence
    </Badge>
  );
}
