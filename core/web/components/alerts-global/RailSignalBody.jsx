'use client';
// T-4237 (owner 19 Nov 2026: he enters on an alert without checking the chart and feels the alert came too late): the alert
// row's signal, mounted by ./RailSignal only once the row's details are opened. It reads the idea's case (the one prepared read the Ideas page uses,
// GET /api/ideas/desk/idea/{id}) and draws its served `trigger` in the compact form: the rule, the signal candle and the lag,
// the move since, the idea's own late word and the small chart. Nothing here places or changes an order.
import {useIdeaCase} from '@/components/desk/case/IdeaCase';
import TriggerSnippet from '@/components/chart/TriggerSnippet';
import styles from './AlertBox.module.css';

export default function RailSignal({eventId}) {
  const read = useIdeaCase(eventId, '');
  const trigger = read.data?.idea?.trigger;
  if (trigger) return <div data-testid="alert-signal"><TriggerSnippet trigger={trigger} compact /></div>;
  if (read.error) return <div className={styles.line} data-testid="alert-signal-error">The signal could not be read for this alert.</div>;
  return <div className={styles.line} data-testid="alert-signal-loading">{read.data ? 'No signal candle is stored for this alert.' : 'Reading the signal…'}</div>;
}
