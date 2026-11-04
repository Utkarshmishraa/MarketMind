'use client';
// T-2687 (owner 2 Nov 2026): "Monitored", the ideas you chose with "Monitor this idea" and what happened after: which
// came first (target 1 / stop / time exit / expiry), the live premium in session and the paper result since your click.
// ONE list component (MonitoredList) and ONE read (useMonitored, the ideas service's Monitored read), drawn on Backtest ›
// Paper (useMonitoredCard). Owner 4 Nov 2026: the Desk has no Monitored section; a click that was NOT added says so in the
// clicked card's own row feedback (useDeskActions). PAPER, never an order.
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

/** Backtest › Paper's card (PageLayout GridCard) of the same list. */
export function useMonitoredCard() {
  const q = useMonitored();
  const act = (q.data?.items || []).some(i => i.urgency === 'act');
  return {id: 'monitored', title: 'Monitored ideas', w: 2, urgency: act ? 'act' : 'info', asOf: q.data?.as_of,
    provenance: provenanceLabel('PAPER · not your trade', 'paper'), body: <MonitoredList data={q.data} error={q.error} />, footer: MONITORED_LABEL};
}
