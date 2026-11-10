'use client';
// Owner 9 Nov 2026 ("refactor, not change"; restore every lost feature): Trades > Performance as it was before the 9 Nov
// rebuild: the period buttons (today / week / month / all) over the Performance figures, and the history cards on the
// same period (calendar, trade R buckets, rule adherence, What to fix), the gave-back record, your day vs the ideas,
// the alerts on your trades and the manual trade journal. ONE read for the period (GET /api/trades/analytics); while it
// is read, or when it fails, the Performance card shows the Trades view's last-30-days figures, labelled so.
import {useState} from 'react';
import {useQuery} from '@tanstack/react-query';
import ReadError from '@/components/ui/ReadError';
import {getJson} from '@/lib/get-json';
import {trackerBaseUrl} from '@/lib/backend-transport';
import {lastGoodText} from '@/lib/read-failure';
import Performance from '../Performance';
import {Adherence, FixList, GaveBack, RBuckets} from './HistoryCards';
import TradingCalendar from './TradingCalendar';
import {DayVsIdeas, TradeAlerts} from './DayAndAlerts';
import ManualJournal from './ManualJournal';
import {ANALYTICS_PATH, DEFAULT_PERIOD, PERIODS, coverageLine, periodPerf} from './history-model';
import styles from './History.module.css';

/** The chosen period and its analytics read (kept a minute per period). */
export function useTradesHistory(active = true) {   // read only while History shows (owner 10 Nov 2026)
  const [period, setPeriod] = useState(DEFAULT_PERIOD);
  const q = useQuery({queryKey: ['trades', 'analytics', period], enabled: active, retry: false, refetchOnWindowFocus: false, staleTime: 60_000,
    queryFn: () => getJson(`${trackerBaseUrl()}${ANALYTICS_PATH(period)}`, {maxAgeMs: 30_000})});
  return {period, setPeriod, data: q.data ?? null, error: q.error ? q.error.message || 'no answer' : '', at: q.dataUpdatedAt || null,
    retry: () => q.refetch()};
}

export function PeriodButtons({period, onPeriod}) {
  return <div className={styles.seg} role="group" aria-label="Period" data-testid="period-buttons">
    {PERIODS.map(([k, label]) => <button key={k} type="button" aria-pressed={period === k} onClick={() => onPeriod(k)}>{label}</button>)}
  </div>;
}

function PerformanceBody({history, fallback}) {
  const perf = periodPerf(history.data);
  return <div>
    <PeriodButtons period={history.period} onPeriod={history.setPeriod} />
    {history.error ? <ReadError what="your results for this period" lastGood={lastGoodText(history.at)} onRetry={history.retry} /> : null}
    {perf ? <p className={styles.dim} data-testid="coverage">{coverageLine(history.data)}</p>
      : fallback ? <p className={styles.dim} data-testid="coverage-fallback">{history.error ? 'Showing the last 30 days.' : 'Reading this period… showing the last 30 days.'}</p> : null}
    <Performance perf={perf || fallback} />
  </div>;
}

const needs = (history, draw) => (history.data ? draw(history.data) : history.error
  ? <ReadError what="your results for this period" lastGood={lastGoodText(history.at)} onRetry={history.retry} />
  : <p className={styles.dim} role="status">Reading this period…</p>);

/** The Performance card and the history cards (GridCard[]) for the Trades page. */
export function historyCards({history, fallback = null, now = null, schedule = null}) {
  const label = (PERIODS.find(([k]) => k === history.period) || [])[1] || '';
  return [
    {id: 'performance', title: 'Performance', w: 2, body: <PerformanceBody history={history} fallback={fallback} />},
    {id: 'calendar', title: `Calendar · ${label}`, w: 2, body: needs(history, d => <TradingCalendar period={d.period} schedule={schedule} calendar={d.booked_calendar} />)},
    {id: 'r-buckets', title: `Trade R buckets · ${label}`, body: needs(history, d => <RBuckets buckets={d.r_buckets} />)},
    {id: 'adherence', title: `Rule adherence · ${label}`, body: needs(history, d => <Adherence rows={d.adherence} />)},
    {id: 'fix', title: `What to fix · ${label}`, body: needs(history, d => <FixList fixes={d.fixes} findings={d.behaviour} />)},
    {id: 'gave-back', title: 'Gave back by session', body: needs(history, d => <GaveBack record={d.gave_back} />)},
    {id: 'day-review', title: 'Your day vs the ideas', body: <DayVsIdeas />},
    {id: 'alerts', title: 'Alerts on your trades', body: <TradeAlerts now={now} />},
    {id: 'journal', title: 'Manual trade journal', w: 2, body: <ManualJournal schedule={schedule} />},
  ];
}

