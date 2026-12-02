import { useState } from 'react';
import {
  Body1,
  Card,
  Checkbox,
  Link,
  MessageBar,
  MessageBarBody,
  MessageBarTitle,
  Subtitle2,
  Text,
  Tooltip,
  makeStyles,
  tokens,
} from '@fluentui/react-components';
import type { Citation, ResolutionAnswer } from '@/api/types';
import { CragPathBadge } from './CragProgress';

const useStyles = makeStyles({
  root: { display: 'flex', flexDirection: 'column', gap: tokens.spacingVerticalM },
  steps: { display: 'flex', flexDirection: 'column', gap: tokens.spacingVerticalS, margin: 0, paddingLeft: 0, listStyle: 'none' },
  step: { display: 'flex', alignItems: 'flex-start', gap: tokens.spacingHorizontalS },
  stepDone: { textDecorationLine: 'line-through', color: tokens.colorNeutralForeground3 },
  caution: { display: 'block', color: tokens.colorPaletteDarkOrangeForeground1, marginTop: tokens.spacingVerticalXXS },
  cite: { marginLeft: tokens.spacingHorizontalXS, fontSize: tokens.fontSizeBase200, verticalAlign: 'super' },
  citations: { display: 'grid', gap: tokens.spacingVerticalS, gridTemplateColumns: 'repeat(auto-fill, minmax(260px, 1fr))' },
  muted: { color: tokens.colorNeutralForeground3 },
  ul: { margin: 0, paddingLeft: tokens.spacingHorizontalXL },
});

function CitationRef({ citation, index }: { citation: Citation; index: number }) {
  const s = useStyles();
  return (
    <Tooltip content={`${citation.title}${citation.page ? `, p.${citation.page}` : ''}`} relationship="description">
      <Link className={s.cite} href={`#cite-${citation.id}`}>[{index + 1}]</Link>
    </Tooltip>
  );
}

export function ResolutionView({ answer }: { answer: ResolutionAnswer }) {
  const s = useStyles();
  const [done, setDone] = useState<Set<number>>(new Set());
  const citeIndex = new Map(answer.citations.map((c, i) => [c.id, i] as const));

  const toggle = (order: number) =>
    setDone((prev) => {
      const next = new Set(prev);
      if (next.has(order)) next.delete(order);
      else next.add(order);
      return next;
    });

  return (
    <div className={s.root}>
      <CragPathBadge path={answer.cragPath} confidence={answer.confidence} />
      <Body1>{answer.summary}</Body1>

      {answer.safetyWarnings.length > 0 && (
        <MessageBar intent="error" layout="multiline">
          <MessageBarBody>
            <MessageBarTitle>Safety first</MessageBarTitle>
            <ul className={s.ul}>
              {answer.safetyWarnings.map((w) => <li key={w}>{w}</li>)}
            </ul>
          </MessageBarBody>
        </MessageBar>
      )}
      {answer.requiresCertifiedTechnician && (
        <MessageBar intent="warning">
          <MessageBarBody>This procedure requires a certified technician.</MessageBarBody>
        </MessageBar>
      )}

      {answer.toolsAndParts.length > 0 && (
        <section>
          <Subtitle2 as="h3">Tools and parts</Subtitle2>
          <Text block className={s.muted}>{answer.toolsAndParts.join(' · ')}</Text>
        </section>
      )}

      <section>
        <Subtitle2 as="h3">Steps ({done.size}/{answer.steps.length} done)</Subtitle2>
        <ol className={s.steps}>
          {answer.steps.map((step) => (
            <li key={step.order} className={s.step}>
              <Checkbox checked={done.has(step.order)} onChange={() => toggle(step.order)} aria-label={`Mark step ${step.order} done`} />
              <div>
                <Text className={done.has(step.order) ? s.stepDone : undefined}>
                  <strong>{step.order}.</strong> {step.instruction}
                </Text>
                {step.citationIds.map((cid) => {
                  const i = citeIndex.get(cid);
                  const c = i === undefined ? undefined : answer.citations[i];
                  return c && i !== undefined ? <CitationRef key={cid} citation={c} index={i} /> : null;
                })}
                {step.caution && <Text size={200} className={s.caution}>⚠ {step.caution}</Text>}
              </div>
            </li>
          ))}
        </ol>
      </section>

      <section>
        <Subtitle2 as="h3">Verify the fix</Subtitle2>
        <ul className={s.ul}>{answer.verification.map((v) => <li key={v}>{v}</li>)}</ul>
      </section>

      <section>
        <Subtitle2 as="h3">Escalate if</Subtitle2>
        <ul className={s.ul}>{answer.escalateIf.map((v) => <li key={v}>{v}</li>)}</ul>
      </section>

      <section>
        <Subtitle2 as="h3">Sources</Subtitle2>
        <div className={s.citations}>
          {answer.citations.map((c, i) => (
            <Card key={c.id} id={`cite-${c.id}`} size="small" appearance={c.source === 'external' ? 'outline' : 'filled-alternative'}>
              <Text weight="semibold">[{i + 1}] {c.title}{c.page ? `, p.${c.page}` : ''}</Text>
              <Text size={200} className={s.muted}>{c.source === 'external' ? 'External source' : 'Your knowledge base'}</Text>
              <Text size={200}>“{c.snippet}”</Text>
            </Card>
          ))}
        </div>
      </section>
    </div>
  );
}
