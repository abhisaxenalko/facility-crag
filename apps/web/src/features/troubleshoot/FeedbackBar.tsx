import { useState } from 'react';
import { Button, Text, makeStyles, tokens } from '@fluentui/react-components';
import { ThumbDislikeRegular, ThumbLikeRegular } from '@fluentui/react-icons';
import { useMutation } from '@tanstack/react-query';
import { useApi } from '@/api/ApiContext';
import type { FeedbackOutcome, FeedbackRequest } from '@/api/types';

const useStyles = makeStyles({
  root: { display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: tokens.spacingHorizontalS },
});

export function FeedbackBar({ sessionId }: { sessionId: string }) {
  const s = useStyles();
  const api = useApi();
  const [sent, setSent] = useState(false);
  const mutation = useMutation({
    mutationFn: (req: FeedbackRequest) => api.sendFeedback(req),
    onSuccess: () => setSent(true),
  });

  if (sent) return <Text size={200}>Thanks, your feedback improves answers for your team.</Text>;

  const send = (extra: Partial<FeedbackRequest>) => mutation.mutate({ sessionId, ...extra });
  const outcome = (o: FeedbackOutcome) => () => send({ outcome: o });

  return (
    <div className={s.root}>
      <Text size={200}>Did this fix it?</Text>
      <Button size="small" onClick={outcome('fixed')}>Fixed</Button>
      <Button size="small" onClick={outcome('not_fixed')}>Not fixed</Button>
      <Button size="small" onClick={outcome('escalated')}>Escalated</Button>
      <Button size="small" appearance="subtle" icon={<ThumbLikeRegular />} aria-label="Helpful" onClick={() => send({ helpful: true })} />
      <Button size="small" appearance="subtle" icon={<ThumbDislikeRegular />} aria-label="Not helpful" onClick={() => send({ helpful: false })} />
    </div>
  );
}
