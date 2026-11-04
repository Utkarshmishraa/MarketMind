'use client';
// T-2687 (owner 2 Nov 2026): "Monitored", the ideas you chose with "Monitor this idea" and what happened after: which
// came first (target 1 / stop / time exit / expiry), the live premium in session and the paper result since your click.
// ONE list component (MonitoredList) and ONE read (useMonitored, the ideas service's Monitored read), drawn on the Desk
// (DeskMonitored, with the clicks that were NOT added) and on Backtest › Paper (useMonitoredCard). PAPER, never an order.
import {useQuery} from '@tanstack/react-query';
import {QUERY_KEYS} from '@/hooks/query-core';
import {sessionPeriod} from '@/lib/poll-cadence';
import {deskApi} from './desk-core';
import {MONITORED_LABEL, fetchMonitored, monitoredView} from './monitored-model';
import s from './Monitored.module.css';
import {provenanceLabel} from '@/lib/ui-core/provenance.js';   // T-2642 Part 8

export function useMonitored(fetcher = fetch) {
  return useQuery({queryKey: QUERY_KEYS.monitored(), queryFn: () => fetchMonitored(fetcher, deskApi()),
    refetchInterval: () => sessionPeriod(30000), refetchIntervalInBackground: false, retry: false});
}

/** The clicks that were NOT added (useDeskActions notAdded): kept on screen with why. */
export function NotAddedList({items}) {
  if (!items?.length) return null;
  return <ul className={s.cards} data-testid="monitored-not-added" aria-label="Monitor clicks not added">
    {items.map(x => <li key={x.event_id} data-tone="bad" role="alert"><strong>{x.title}</strong><span>{x.text}</span></li>)}
  </ul>;
}

/** The list itself: `data` the Monitored body, `error` the read's error. */
export function MonitoredList({data, error, now}) {
  const view = monitoredView(data, now);
  return <div data-testid="monitored-list">
    {error ? <p className={s.muted} role="status">Monitored ideas are unavailable: {error.message}</p> : null}
    {view ? <>
      <p className={s.muted}>{view.session} · last {view.days} days · {view.note}</p>
      {view.rows.length ? <ul className={s.cards}>{view.rows.map(r => <li key={r.id} data-tone={r.tone} data-urgency={r.urgency} data-testid="monitored-row">
        <strong>{r.title}</strong>
        <span className={s.muted}>{r.label}</span>
        {r.lines.map(([k, v]) => <span key={k}>{k}: {v}</span>)}
      </li>)}</ul> : <p className={s.muted}>No idea monitored in the last {view.days} days. "Monitor this idea" on a Desk card adds it here.</p>}
    </> : null}
  </div>;
}

/** Owner 2 Nov: on the Desk the list stays folded to one line (count + today's outcomes) so it never pushes the queue
 *  down; a click that was NOT added is always shown. Backtest › Paper keeps the full card. */
export function monitoredSummary(data, now) {
  const view = monitoredView(data, now);
  if (!view) return 'Monitored';
  const today = view.rows.filter(r => r.urgency === 'act').length;
  return `Monitored · ${view.rows.length} in the last ${view.days} days${today ? ` · ${today} hit a target or stop today` : ''}`;
}

export default function DeskMonitored({notAdded = [], fetcher = fetch}) {
  const q = useMonitored(fetcher);
  return <section className={s.wrap} data-testid="desk-monitored" aria-label="Monitored">
    <NotAddedList items={notAdded} />
    <details data-testid="desk-monitored-fold">
      <summary className={s.head}><strong>{monitoredSummary(q.data)}</strong></summary>
      <p className={s.label}><strong>{MONITORED_LABEL}</strong></p>
      <MonitoredList data={q.data} error={q.error} />
    </details>
  </section>;
}

/** Backtest › Paper's card (PageLayout GridCard) of the same list. */
export function useMonitoredCard() {
  const q = useMonitored();
  const act = (q.data?.items || []).some(i => i.urgency === 'act');
  return {id: 'monitored', title: 'Monitored ideas', w: 2, urgency: act ? 'act' : 'info', asOf: q.data?.as_of,
    provenance: provenanceLabel('PAPER · not your trade', 'paper'), body: <MonitoredList data={q.data} error={q.error} />, footer: MONITORED_LABEL};
}
