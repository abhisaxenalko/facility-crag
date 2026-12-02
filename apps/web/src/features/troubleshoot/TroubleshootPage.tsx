import { type FormEvent, useEffect, useRef, useState } from 'react';
import {
  Button,
  Card,
  Dropdown,
  Field,
  Input,
  MessageBar,
  MessageBarBody,
  Option,
  Text,
  Textarea,
  Title3,
  makeStyles,
  tokens,
} from '@fluentui/react-components';
import { ArrowResetRegular, SendRegular, StopRegular } from '@fluentui/react-icons';
import { useTenant } from '@/tenancy/TenantContext';
import type { AssetType } from '@/api/types';
import { useTroubleshoot } from './useTroubleshoot';
import { CragProgress } from './CragProgress';
import { ResolutionView } from './ResolutionView';
import { FeedbackBar } from './FeedbackBar';

const assetTypes: { value: AssetType; label: string }[] = [
  { value: 'hvac_split', label: 'HVAC: split AC' },
  { value: 'hvac_vrf', label: 'HVAC: VRF/VRV' },
  { value: 'chiller', label: 'Chiller' },
  { value: 'ahu', label: 'Air handling unit' },
  { value: 'boiler', label: 'Boiler' },
  { value: 'electrical', label: 'Electrical' },
  { value: 'plumbing', label: 'Plumbing' },
  { value: 'lift', label: 'Lift / elevator' },
  { value: 'other', label: 'Other' },
];

const useStyles = makeStyles({
  root: { display: 'flex', flexDirection: 'column', gap: tokens.spacingVerticalL, maxWidth: '960px', margin: '0 auto' },
  context: { display: 'grid', gap: tokens.spacingHorizontalM, gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))' },
  actions: { display: 'flex', gap: tokens.spacingHorizontalS, justifyContent: 'flex-end' },
  question: { fontStyle: 'italic', color: tokens.colorNeutralForeground2 },
  turns: { display: 'flex', flexDirection: 'column', gap: tokens.spacingVerticalL },
});

export function TroubleshootPage() {
  const s = useStyles();
  const { sites, tenant } = useTenant();
  const { turns, sessionId, ask, cancel, reset, busy } = useTroubleshoot();
  const [question, setQuestion] = useState('');
  const [siteId, setSiteId] = useState<string>();
  const [assetType, setAssetType] = useState<AssetType>();
  const [assetModel, setAssetModel] = useState('');
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    endRef.current?.scrollIntoView?.({ behavior: 'smooth' });
  }, [turns]);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const q = question.trim();
    if (!q || busy) return;
    void ask({ question: q, siteId, assetType, assetModel: assetModel || undefined });
    setQuestion('');
  };

  return (
    <div className={s.root}>
      <Title3 as="h1">Troubleshoot an issue</Title3>
      {tenant.safetyNotice && (
        <MessageBar intent="info"><MessageBarBody>{tenant.safetyNotice}</MessageBarBody></MessageBar>
      )}

      <div className={s.turns}>
        {turns.map((t) => (
          <Card key={t.id}>
            <Text className={s.question}>“{t.request.question}”</Text>
            <CragProgress stages={t.stages} running={t.status === 'streaming'} />
            {t.answer && <ResolutionView answer={t.answer} />}
            {t.status === 'error' && (
              <MessageBar intent="error"><MessageBarBody>{t.error}</MessageBarBody></MessageBar>
            )}
            {t.status === 'cancelled' && <Text size={200}>Cancelled.</Text>}
            {t.answer && sessionId && <FeedbackBar sessionId={sessionId} />}
          </Card>
        ))}
        <div ref={endRef} />
      </div>

      <Card>
        <form onSubmit={submit} aria-label="Describe the issue">
          <div className={s.context}>
            <Field label="Site">
              <Dropdown placeholder="Any site" onOptionSelect={(_, d) => setSiteId(d.optionValue)}>
                {sites.map((site) => <Option key={site.id} value={site.id}>{site.name}</Option>)}
              </Dropdown>
            </Field>
            <Field label="Asset type">
              <Dropdown placeholder="Select asset type" onOptionSelect={(_, d) => setAssetType(d.optionValue as AssetType)}>
                {assetTypes.map((a) => <Option key={a.value} value={a.value}>{a.label}</Option>)}
              </Dropdown>
            </Field>
            <Field label="Make / model (optional)">
              <Input value={assetModel} onChange={(_, d) => setAssetModel(d.value)} placeholder="e.g. Daikin FTKF50" />
            </Field>
          </div>
          <Field label="What's wrong?" style={{ marginTop: tokens.spacingVerticalM }}>
            <Textarea
              value={question}
              onChange={(_, d) => setQuestion(d.value)}
              placeholder="e.g. AC in conference room 4B is running but not cooling, indoor unit shows E5"
              resize="vertical"
              rows={3}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) submit(e);
              }}
            />
          </Field>
          <div className={s.actions} style={{ marginTop: tokens.spacingVerticalM }}>
            {turns.length > 0 && <Button icon={<ArrowResetRegular />} onClick={reset} disabled={busy}>New issue</Button>}
            {busy ? (
              <Button icon={<StopRegular />} onClick={cancel}>Stop</Button>
            ) : (
              <Button appearance="primary" icon={<SendRegular />} type="submit" disabled={!question.trim()}>Get steps</Button>
            )}
          </div>
        </form>
      </Card>
    </div>
  );
}
