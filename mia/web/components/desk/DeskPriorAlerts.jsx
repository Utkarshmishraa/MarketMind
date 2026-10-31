'use client';
// T-1920: a compact, read-only view of today's earlier alerts and the previous verified session's alerts.
import {useQuery} from '@tanstack/react-query';
import {getJson} from '@/lib/get-json';
import {refetchOnReturn, sessionPeriod} from '@/lib/poll-cadence';
import {useServedSchedule} from '@/hooks/query-core';
import {sessionStep} from '@/lib/market-calendar';
import {alertLine, resultText} from './prior-alerts-model';   // T-2230: each line in words, the result from the idea's status
import {F, deskApi} from './desk-core';
import {DESK_KEY} from './useDeskReads';
import styles from './Desk.module.css';

const poll = (key, url) => ({queryKey: [DESK_KEY, 'prior-alerts', key, url], queryFn: () => getJson(url),
  refetchInterval: () => sessionPeriod(60000), refetchIntervalInBackground: false, refetchOnWindowFocus: refetchOnReturn, retry: false});

function AlertGroup({title, day, items, outcomes, outcomeError, loading, error, testId}) {
  return <section className={styles.priorAlerts} data-testid={testId}>
    <h3>{title}{day ? ` · ${day}` : ''}</h3>
    {loading ? <p className={styles.state} role="status">Loading alert history…</p> : null}
    {error ? <p className={styles.state} role="status">Alert history unavailable; retrying.</p> : null}
    {!loading && !error && !items.length ? <p className={styles.state}>No alerts recorded for this session.</p> : null}
    {!loading && !error && items.length ? <ul>{items.map((alert, index) => { const line = alertLine(alert); return <li key={alert.event_id || `${alert.event_at}-${index}`}>
      <span title={alert.tradingsymbol || undefined}>{F.hhmm(alert.event_at)} IST · {line.tier} · {line.event} · {line.contract}{line.own ? ' (your trade)' : ''}</span>
      {line.summary ? <span>{line.summary}</span> : null}
      <strong>Result: {resultText(alert, outcomes, outcomeError)}</strong>
    </li>; })}</ul> : null}
  </section>;
}

export default function DeskPriorAlerts({reads}) {
  const schedule = useServedSchedule();
  const today = F.todayIst();
  const previous = sessionStep(schedule?.session_days?.days, today, -1).day;
  const historyUrl = day => `${deskApi('/alerts/history')}?date=${encodeURIComponent(day)}`;
  const outcomesUrl = day => `${deskApi('/session-outcomes')}?date=${encodeURIComponent(day)}`;
  const previousHistory = useQuery({...poll('previous-history', historyUrl(previous || ''), 60000), enabled: Boolean(previous)});
  const todayOutcomes = useQuery({...poll('today-outcomes', outcomesUrl(today), 60000)});
  const previousOutcomes = useQuery({...poll('previous-outcomes', outcomesUrl(previous || ''), 60000), enabled: Boolean(previous)});
  const todayItems = Array.isArray(reads.alertHistory) ? reads.alertHistory : [];
  const previousItems = Array.isArray(previousHistory.data?.items) ? previousHistory.data.items : [];
  return <div className={styles.priorAlertsWrap} data-testid="desk-prior-alerts">
    <h2>Earlier alerts</h2>
    <AlertGroup title="Earlier today" items={todayItems} outcomes={todayOutcomes.data?.items} outcomeError={Boolean(todayOutcomes.error)} loading={reads.alertHistory == null && !reads.err?.alertHistory}
      error={Boolean(reads.err?.alertHistory)} testId="desk-alerts-earlier-today" />
    <AlertGroup title="Previous session" day={previous || ''} items={previousItems} outcomes={previousOutcomes.data?.items}
      outcomeError={Boolean(previousOutcomes.error)} loading={Boolean(previous) && !previousHistory.data && !previousHistory.error} error={Boolean(previousHistory.error)} testId="desk-alerts-previous-session" />
    {!previous ? <p className={styles.state} role="status">Previous session unavailable: the verified session calendar does not identify an earlier session.</p> : null}
    {(todayOutcomes.error || (previous && previousOutcomes.error)) ? <p className={styles.state} role="status">Some results are unavailable; alert history is still shown.</p> : null}
  </div>;
}
