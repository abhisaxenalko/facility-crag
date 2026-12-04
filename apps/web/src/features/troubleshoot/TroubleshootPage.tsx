import { type ChangeEvent, type FormEvent, useEffect, useRef, useState } from 'react';
import {
  Button,
  Card,
  Dropdown,
  Field,
  Input,
  MessageBar,
  MessageBarBody,
  Option,
  Spinner,
  Switch,
  Text,
  Textarea,
  Title3,
  Tooltip,
  makeStyles,
  tokens,
} from '@fluentui/react-components';
import {
  ArrowResetRegular,
  CameraAddRegular,
  DismissCircleFilled,
  MicRegular,
  RecordStopRegular,
  SendRegular,
  Speaker2Regular,
  SpeakerOffRegular,
  StopRegular,
} from '@fluentui/react-icons';
import { useApi } from '@/api/ApiContext';
import { useTenant } from '@/tenancy/TenantContext';
import type { AssetType, InputMode } from '@/api/types';
import { useTroubleshoot } from './useTroubleshoot';
import { useVoiceRecorder } from './useVoiceRecorder';
import { useSpeaker } from './useSpeaker';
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
  question: { fontStyle: 'italic', color: tokens.colorNeutralForeground2 },
  turns: { display: 'flex', flexDirection: 'column', gap: tokens.spacingVerticalL },
  composerRow: { display: 'flex', alignItems: 'center', gap: tokens.spacingHorizontalS, flexWrap: 'wrap', marginTop: tokens.spacingVerticalS },
  spacer: { flexGrow: 1 },
  photos: { display: 'flex', gap: tokens.spacingHorizontalS, flexWrap: 'wrap', marginTop: tokens.spacingVerticalS },
  photo: { position: 'relative', width: '72px', height: '72px' },
  photoImg: { width: '72px', height: '72px', objectFit: 'cover', borderRadius: tokens.borderRadiusMedium, border: `1px solid ${tokens.colorNeutralStroke2}` },
  photoRemove: { position: 'absolute', top: '-8px', right: '-8px', minWidth: 'auto' },
  sentPhotos: { display: 'flex', gap: tokens.spacingHorizontalXS },
  sentPhoto: { width: '56px', height: '56px', objectFit: 'cover', borderRadius: tokens.borderRadiusSmall },
  hiddenInput: { display: 'none' },
});

const MAX_PHOTOS = 3;
const MAX_PHOTO_BYTES = 5 * 1024 * 1024;
const PHOTO_TYPES = ['image/jpeg', 'image/png', 'image/webp'];

export function TroubleshootPage() {
  const s = useStyles();
  const { sites, tenant } = useTenant();
  const api = useApi();
  const speaker = useSpeaker();
  const [autoSpeak, setAutoSpeak] = useState(true);
  const autoSpeakRef = useRef(autoSpeak);
  autoSpeakRef.current = autoSpeak;
  const { turns, sessionId, ask, cancel, reset, busy, loadError } = useTroubleshoot((t) => {
    // Answer out loud when the question was spoken: the technician's hands are probably busy.
    if (t.inputMode === 'voice' && autoSpeakRef.current) void speaker.speak(t.key, t.sessionId, t.turnIndex, t.answer, tenant.speechLocale);
  });
  const [question, setQuestion] = useState('');
  const [inputMode, setInputMode] = useState<InputMode>('text');
  const [photos, setPhotos] = useState<{ file: File; url: string }[]>([]);
  const [composerError, setComposerError] = useState<string>();
  const [transcribing, setTranscribing] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);
  const recorder = useVoiceRecorder(async (audio) => {
    setTranscribing(true);
    setComposerError(undefined);
    try {
      const { text } = await api.transcribe(audio);
      if (!text) setComposerError("Didn't catch that. Try again closer to the microphone.");
      else {
        // Shown for the technician to check (model numbers matter) before sending.
        setQuestion((q) => (q.trim() ? `${q.trim()} ${text}` : text));
        setInputMode('voice');
      }
    } catch {
      setComposerError('Speech recognition is unavailable right now. Please type your question.');
    } finally {
      setTranscribing(false);
    }
  });
  const [siteId, setSiteId] = useState<string>();
  const [assetType, setAssetType] = useState<AssetType>();
  const [assetModel, setAssetModel] = useState('');
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    endRef.current?.scrollIntoView?.({ behavior: 'smooth' });
  }, [turns]);

  const addPhotos = (e: ChangeEvent<HTMLInputElement>) => {
    const picked = Array.from(e.target.files ?? []);
    e.target.value = '';
    const bad = picked.find((f) => !PHOTO_TYPES.includes(f.type) || f.size > MAX_PHOTO_BYTES);
    if (bad) {
      setComposerError(`${bad.name}: use a JPEG, PNG or WebP photo under 5 MB.`);
      return;
    }
    setComposerError(undefined);
    setPhotos((prev) => [...prev, ...picked.map((file) => ({ file, url: URL.createObjectURL(file) }))].slice(0, MAX_PHOTOS));
  };

  const removePhoto = (url: string) => {
    URL.revokeObjectURL(url);
    setPhotos((prev) => prev.filter((p) => p.url !== url));
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    let q = question.trim();
    if ((!q && !photos.length) || busy) return;
    if (!q) q = 'What is wrong with this equipment and how do I fix it?';
    speaker.stop();
    void ask({ question: q, siteId, assetType, assetModel: assetModel || undefined, inputMode, photos: photos.map((p) => p.file) });
    setQuestion('');
    setPhotos([]); // previews now belong to the turn
    setInputMode('text');
  };

  const speakControl = (key: string, turnIndex: number | undefined, answer: Parameters<typeof speaker.speak>[3]) => {
    if (!sessionId || turnIndex === undefined) return undefined;
    if (speaker.loading === key) return <Spinner size="tiny" label="Preparing audio" />;
    return speaker.playing === key ? (
      <Button size="small" icon={<SpeakerOffRegular />} onClick={speaker.stop}>Stop reading</Button>
    ) : (
      <Button size="small" icon={<Speaker2Regular />} onClick={() => void speaker.speak(key, sessionId, turnIndex, answer, tenant.speechLocale)}>
        Read aloud
      </Button>
    );
  };
  const recording = recorder.state === 'recording';

  return (
    <div className={s.root}>
      <Title3 as="h1">Troubleshoot an issue</Title3>
      {tenant.safetyNotice && (
        <MessageBar intent="info"><MessageBarBody>{tenant.safetyNotice}</MessageBarBody></MessageBar>
      )}
      {loadError && (
        <MessageBar intent="warning"><MessageBarBody>{loadError}</MessageBarBody></MessageBar>
      )}

      <div className={s.turns}>
        {turns.map((t) => (
          <Card key={t.id}>
            <Text className={s.question}>
              {t.request.inputMode === 'voice' && <MicRegular aria-label="Spoken" />} “{t.request.question}”
            </Text>
            {t.photoPreviews.length > 0 && (
              <div className={s.sentPhotos}>
                {t.photoPreviews.map((u) => <img key={u} src={u} alt="Photo you sent" className={s.sentPhoto} />)}
              </div>
            )}
            {t.status === 'uploading' && <Spinner size="tiny" label="Uploading photos" labelPosition="after" />}
            <CragProgress stages={t.stages} running={t.status === 'streaming'} />
            {t.answer && (
              <ResolutionView answer={t.answer} illustration={t.illustration} speakControl={speakControl(t.id, t.turnIndex, t.answer)} />
            )}
            {t.status === 'error' && (
              <MessageBar intent={t.blocked ? 'warning' : 'error'}><MessageBarBody>{t.error}</MessageBarBody></MessageBar>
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
              onChange={(_, d) => {
                setQuestion(d.value);
                if (!d.value) setInputMode('text');
              }}
              placeholder={
                turns.length
                  ? 'Ask a follow-up, e.g. "What if that doesn\'t fix it?"'
                  : 'Type, speak or add a photo, e.g. AC in conference room 4B is running but not cooling, indoor unit shows E5'
              }
              resize="vertical"
              rows={3}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) submit(e);
              }}
            />
          </Field>
          {photos.length > 0 && (
            <div className={s.photos}>
              {photos.map((p) => (
                <div key={p.url} className={s.photo}>
                  <img src={p.url} alt={p.file.name} className={s.photoImg} />
                  <Button
                    className={s.photoRemove}
                    appearance="transparent"
                    size="small"
                    icon={<DismissCircleFilled />}
                    aria-label={`Remove ${p.file.name}`}
                    onClick={() => removePhoto(p.url)}
                  />
                </div>
              ))}
            </div>
          )}
          {(composerError || recorder.error) && (
            <MessageBar intent="warning" style={{ marginTop: tokens.spacingVerticalS }}>
              <MessageBarBody>{composerError ?? recorder.error}</MessageBarBody>
            </MessageBar>
          )}
          <div className={s.composerRow}>
            {recorder.state !== 'unsupported' && (
              <Tooltip content={recording ? 'Stop and transcribe' : 'Speak your question'} relationship="label">
                <Button
                  icon={transcribing ? <Spinner size="tiny" /> : recording ? <RecordStopRegular /> : <MicRegular />}
                  appearance={recording ? 'primary' : 'secondary'}
                  disabled={busy || transcribing}
                  onClick={() => (recording ? recorder.stop() : void recorder.start())}
                >
                  {transcribing ? 'Transcribing…' : recording ? `Stop (${recorder.maxSeconds - recorder.seconds}s)` : 'Speak'}
                </Button>
              </Tooltip>
            )}
            <input
              ref={fileRef}
              className={s.hiddenInput}
              type="file"
              accept={PHOTO_TYPES.join(',')}
              capture="environment"
              multiple
              onChange={addPhotos}
              aria-label="Add photos"
            />
            <Tooltip content="Photo of the unit, nameplate or error display" relationship="description">
              <Button icon={<CameraAddRegular />} disabled={busy || photos.length >= MAX_PHOTOS} onClick={() => fileRef.current?.click()}>
                Photo
              </Button>
            </Tooltip>
            <Switch checked={autoSpeak} onChange={(_, d) => setAutoSpeak(d.checked)} label="Read spoken answers aloud" />
            <span className={s.spacer} />
            {turns.length > 0 && <Button icon={<ArrowResetRegular />} onClick={reset} disabled={busy}>New issue</Button>}
            {busy ? (
              <Button icon={<StopRegular />} onClick={cancel}>Stop</Button>
            ) : (
              <Button appearance="primary" icon={<SendRegular />} type="submit" disabled={!question.trim() && !photos.length}>
                {turns.length ? 'Send' : 'Get steps'}
              </Button>
            )}
          </div>
        </form>
      </Card>
    </div>
  );
}
