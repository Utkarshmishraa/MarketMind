'use client';
// Owner 9 Nov 2026 ("refactor, not change"; restore every lost feature): Trades > Performance as it was before the 9 Nov
// rebuild: the period buttons (today / week / month / all) over the Performance figures, and the history cards on the
// same period (calendar, trade R buckets, rule adherence, What to fix), the gave-back record, your day vs the ideas,
// and, as its own view (owner 10 Nov 2026), the journal; the alerts on your trades are on Today's list. ONE read for the period (GET /api/trades/analytics); while it
// is read, or when it fails, the Performance card shows the Trades view's last-30-days figures, labelled so.
import Loading from '@/components/ui/Loading';
import {useState} from 'react';
import {keepPreviousData, useQuery} from '@tanstack/react-query';
import ReadError from '@/components/ui/ReadError';
import {UpdatingChip} from '@/components/ui/Updating';
import {getJson} from '@/lib/get-json';
import {trackerBaseUrl} from '@/lib/backend-transport';
import {lastGoodText} from '@/lib/read-failure';
import Performance from '../Performance';
import {Adherence, FixList, GaveBack, RBuckets} from './HistoryCards';
import TradingCalendar from './TradingCalendar';
import {DayVsIdeas} from './DayAndAlerts';
import ManualJournal from './ManualJournal';
import RangeTrades from './RangeTrades';
import ChargesCheck from './ChargesCheck';
import {ANALYTICS_PATH, DEFAULT_PERIOD, PERIODS, coverageLine, periodPerf} from './history-model';
import {DEFAULT_ACCOUNT} from '@/lib/account-choice';
import styles from './History.module.css';

/** The chosen period and its analytics read (kept a minute per period). */
export function useTradesHistory(active = true, account = DEFAULT_ACCOUNT) {   // read only while History shows (owner 10 Nov 2026)
  const [period, setPeriod] = useState(DEFAULT_PERIOD);
  // T-4056: a new period or account keeps the last answer on screen, marked Updating, until its own answer is in
  const q = useQuery({queryKey: ['trades', 'analytics', period, account], enabled: active, retry: false, refetchOnWindowFocus: false, staleTime: 60_000,
    placeholderData: keepPreviousData,
    queryFn: () => getJson(`${trackerBaseUrl()}${ANALYTICS_PATH(period, account)}`, {maxAgeMs: 30_000})});
  return {period, setPeriod, account, data: q.data ?? null, error: q.error ? q.error.message || 'no answer' : '', at: q.dataUpdatedAt || null,
    updating: q.isPlaceholderData, retry: () => q.refetch()};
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
    {history.updating ? <UpdatingChip title="Reading this period" /> : null}
    {history.error ? <ReadError what="your results for this period" lastGood={lastGoodText(history.at)} onRetry={history.retry} /> : null}
    {perf ? <p className={styles.dim} data-testid="coverage">{coverageLine(history.data)}</p>
      : fallback ? <p className={styles.dim} data-testid="coverage-fallback">{history.error ? 'Showing the last 30 days.' : 'Reading this period… showing the last 30 days.'}</p> : null}
    <Performance perf={perf || fallback} />
  </div>;
}

const needs = (history, draw) => (history.data ? draw(history.data) : history.error
  ? <ReadError what="your results for this period" lastGood={lastGoodText(history.at)} onRetry={history.retry} />
  : <Loading label="Reading this period…" lines={1} />);

// owner 10 Nov 2026 (the old Performance view's folds): the tables open on request, as before the rebuild
const folded = (summary, id, body) => <details data-testid={`fold-${id}`}><summary className={styles.dim}>{summary}</summary>{body}</details>;

/** History > Performance (GridCard[]) in the old view's order: the figures, gave back, what to fix, rule adherence,
 *  trade R buckets, the calendar, then your day vs the ideas; each table folded as it was. */
export function historyCards({history, fallback = null, schedule = null}) {
  // T-3419: Both = each Kite account's own Performance cards, named, one account after the other (never one mixed
  // report); the day review and the range below follow the same choice
  const reports = Array.isArray(history.data?.accounts) ? history.data.accounts : null;
  if (reports) {
    return [...reports.flatMap(report => periodCards({...history, data: report}, null, schedule).map(card => ({...card,
      id: `${card.id}-${report.account?.letter || report.account?.id}`, title: `${card.title} · ${report.account?.label || ''}`}))),
    ...sharedCards(history.account)];
  }
  return [...periodCards(history, fallback, schedule), ...sharedCards(history.account)];
}

function sharedCards(account) {
  return [
    {id: 'day-review', title: 'Your day vs the ideas', body: <DayVsIdeas account={account} />},
    // T-3397 (owner 12 Nov 2026): Kite's charges of today's fills against our charges model; T-3849: of the chosen account
    {id: 'charges', title: 'Charges check · today', body: <ChargesCheck account={account} />},
    // owner 11 Nov 2026 (the old History range): any span of closed trades, older than Today's 30 days too
    {id: 'range', title: 'Trades in a range', w: 2, body: <RangeTrades account={account} />},
  ];
}

function periodCards(history, fallback, schedule) {
  const label = (PERIODS.find(([k]) => k === history.period) || [])[1] || '';
  return [
    // owner 12 Dec 2026 ("unable to see the calendar of what I earned or lost each day"): open, right under the 30 days
    {id: 'calendar', title: 'Profit and loss by day', w: 2, lead: true, body: needs(history, d => <TradingCalendar period={d.period} schedule={schedule} calendar={d.booked_calendar} />)},
    {id: 'performance', title: 'Performance', w: 2, body: <PerformanceBody history={history} fallback={fallback} />},
    {id: 'gave-back', title: 'Gave back by session', body: needs(history, d => <GaveBack record={d.gave_back} />)},
    {id: 'fix', title: `What to fix · ${label}`, body: needs(history, d => <>
      <p className={styles.dim}>{(d.fixes || []).length ? `${d.fixes.length} ${d.fixes.length === 1 ? 'thing' : 'things'} to fix, from your closed trades` : 'No behaviour findings yet.'}</p>
      {folded('Review checks and evidence', 'fix', <FixList fixes={d.fixes} findings={d.behaviour} />)}</>)},
    // UI spec TH2 (16 Nov: Rule adherence, Trade R buckets and Calendar were near-empty cards of one folded link each):
    // ONE "Checks" card, a row per check with its count, each table folded under its row as before
    {id: 'checks', title: `Checks · ${label}`, w: 2, body: needs(history, d => <div data-testid="history-checks">{checkRows(d).filter(r => r.id !== 'calendar').map(r =>
      <div key={r.id} data-check={r.id}>{folded(`${r.label} · ${r.count}`, r.id, r.id === 'adherence' ? <Adherence rows={d.adherence} />
        : r.id === 'r-buckets' ? <RBuckets buckets={d.r_buckets} />
          : <TradingCalendar period={d.period} schedule={schedule} calendar={d.booked_calendar} />)}</div>)}</div>)},
  ];
}

const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
/** The Checks card's rows: each check with the count it holds (the analytics read's own rows; nothing is computed). */
export function checkRows(d = {}) {
  const adherence = Array.isArray(d.adherence) ? d.adherence.length : 0;
  const bucketed = typeof d.r_buckets?.n === 'number' ? d.r_buckets.n : 0;
  const days = Array.isArray(d.booked_calendar?.days) ? d.booked_calendar.days.length : 0;
  return [
    {id: 'adherence', label: 'Rule adherence', count: adherence ? plural(adherence, 'rule') : 'no rule checked yet'},
    {id: 'r-buckets', label: 'Trade R buckets', count: bucketed ? plural(bucketed, 'trade') : 'no trade with a stop yet'},
    {id: 'calendar', label: 'Trading calendar', count: days ? plural(days, 'booked day') : 'no booked day yet'},
  ];
}

/** History > Journal and evening notes (the old JournalView): the evening notes, the manual trade journal, then the
 *  tradebook import folded. */
export function journalCards({schedule = null, notes, importer}) {
  return [
    {id: 'notes', title: 'Evening notes', w: 2, body: notes},
    {id: 'journal', title: 'Manual trade journal', w: 2, body: <ManualJournal schedule={schedule} />},
    {id: 'import', title: 'Import tradebook', body: folded('Open the import', 'import', importer)},
  ];
}


