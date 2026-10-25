'use client';
// T-1392: the Backtest page's Test-a-day card is a summary and a link. The one runner (a recorded day through the live
// idea lanes in a sandbox, at speed) is started and read on Desk › Review › Test a day; this card shows the newest run
// (GET /api/orchestrator/test-day/runs, labelled SIMULATED) in one line. Nothing here approves, sizes or orders a trade.
import {StatusChip} from '@/components/ui';
import {useTestDayRuns} from '@/hooks/useBacktest';
import {testDayCardView} from './model';
import styles from './Backtest.module.css';

export default function TestDayCard() {
  const query = useTestDayRuns();
  const view = testDayCardView(query.data ?? null, query.isError ? query.error?.message || 'unavailable' : null);
  return <section className={styles.region} aria-label="Test a day" data-testid="test-day-card" data-state={view.state || undefined}>
    <p className={styles.summary}><StatusChip state="REPLAY" title={view.label} /></p>
    <div className={styles.body}>
      <p className={styles.note} role="status">{query.isPending ? 'Loading the Test-a-day runs…' : view.line}</p>
      <p className={styles.note}>Run a recorded day and read its report on <a href={view.link}>Desk › Review › Test a day</a>.</p>
    </div>
  </section>;
}
