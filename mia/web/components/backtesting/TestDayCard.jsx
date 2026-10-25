'use client';
// T-1392 / T-1923: the Backtest page's Test-a-day card shows the newest run and links to the full run list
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
      <p className={styles.note}>Run a recorded day and read its report in <a href={view.link}>Backtest · Test a day</a>.</p>
    </div>
  </section>;
}
