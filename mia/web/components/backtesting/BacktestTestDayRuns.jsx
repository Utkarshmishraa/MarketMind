'use client';
// T-1923: the recorded-day runner and its reports live on Backtest, not Desk Review.
import {useState} from 'react';
import {useQuery} from '@tanstack/react-query';
import {PageLayout} from '@/components/ui';
import {useTestMode} from '@/hooks/useTestMode';
import {getJson} from '@/lib/get-json';
import {REVIEW, deskApi} from '@/components/desk/desk-core';
import ReviewBlocks from '@/components/desk/ReviewBlocks';
import styles from '@/components/desk/Review.module.css';
import BacktestDayReplay from './BacktestDayReplay';

export default function BacktestTestDayRuns() {
  const {status} = useTestMode();
  const [picked, setPicked] = useState('');
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const runs = useQuery({queryKey: ['backtest-test-day-runs'], retry: false, refetchOnWindowFocus: false,
    queryFn: () => getJson(`${deskApi()}/test-day/runs`),
    refetchInterval: query => ((query.state.data?.runs || []).some(run => run.state === 'QUEUED' || run.state === 'RUNNING') ? 15000 : false)});
  const view = REVIEW.testDayView(runs.data ?? null, status ?? null, false);
  const day = picked || view.days[0] || '';
  const run = async () => {
    if (busy || view.run.disabled || !day) return;
    setBusy(true); setMessage('');
    try {
      const response = await fetch(`${deskApi()}/test-day/runs`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({session: day})});
      let data = {}; try { data = await response.json(); } catch { /* empty */ }
      if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : `HTTP ${response.status}`);
      setMessage(REVIEW.TEST_DAY_TEXT.queued);
      runs.refetch();
    } catch (error) { setMessage(REVIEW.TEST_DAY_TEXT.failed(error.message)); }
    finally { setBusy(false); }
  };
  const content = <div data-testid="backtest-test-day-runs">
    <ReviewBlocks blocks={view.blocks} />
    {runs.error ? <p className={styles.note} role="status">{REVIEW.TEST_DAY_TEXT.unavailable(runs.error.message || 'network')}</p> : null}
    <div className={styles.tools}>
      <label>Recorded day <select aria-label="Recorded day" value={day} onChange={event => setPicked(event.target.value)} disabled={!view.days.length}>
        {view.days.map(date => <option key={date} value={date}>{date}</option>)}</select></label>
      <button type="button" className="ui-btn" data-testid="test-day-run" disabled={busy || view.run.disabled || !day} title={view.run.title} onClick={run}>▶ Run this day</button>
    </div>
    {view.run.disabled && view.run.title ? <p className={styles.note} data-testid="test-day-why">{view.run.title}</p> : null}
    {message ? <p className={styles.note} role="status">{message}</p> : null}
    {view.rows.length ? <ul className={styles.list} data-testid="test-day-runs">{view.rows.map(row => <li key={row.id} data-state={row.state}>
      <span>{row.text}</span>{row.canShow ? <> · <a href={`/orchestrator?testRun=${encodeURIComponent(row.id)}`}>Show this run on the Desk</a></> : null}
    </li>)}</ul> : null}
  </div>;
  return <main data-page="backtest-test-day-runs"><PageLayout label="Backtest · Test a day"><section aria-label="Recorded-day test">{content}</section><BacktestDayReplay /></PageLayout></main>;
}
