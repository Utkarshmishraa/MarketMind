'use client';
// T-3397 (owner 12 Nov 2026): the Dashboard's "Your Kite alerts": the alerts you set on Kite, as Kite lists them
// (name, condition, on or off, when it last triggered), worked out by the trades service (core/trades/kite_calcs.py,
// GET /api/trades/personal/kite-alerts, the owner's alone). Read only: set or change an alert on Kite.
import {useQuery} from '@tanstack/react-query';
import {getJson} from '@/lib/get-json';
import {trackerBaseUrl} from '@/lib/backend-transport';
import {whenText} from '@/components/trades/trades-words';

export const KITE_ALERTS_PATH = '/api/trades/personal/kite-alerts';
const SHOWN = 8;   // a compact list: the latest triggered first; the rest are on Kite

/** UI WP-2 (spec H8, owner review 16 Nov: "1 alert on Kite, 1 on" and "COCHINSHIP on" read as a cut account name): an
 *  alert's status as a word of its own ("Active", "Off") and the count line in full words. */
export const alertStatusWord = s => (s === 'on' ? 'Active' : s ? String(s).charAt(0).toUpperCase() + String(s).slice(1) : 'Not known');
export function alertsHeadline(rows) {
  if (!rows.length) return 'No alert set on Kite';
  const active = rows.filter(r => r.status === 'on').length;
  return `${rows.length} alert${rows.length === 1 ? '' : 's'} on Kite · ${active} active`;
}

/** The card's body for one answer (pure: tests render it with a fixed answer and clock). */
export function KiteAlertsBody({data, error = '', now = Date.now()}) {
  if (error) return <p className="ui-state" data-tone="act" data-testid="kite-alerts-unreadable">Your Kite alerts not read: {error}</p>;
  if (!data) return <p className="ui-state" role="status" aria-busy="true">Reading your Kite alerts…</p>;
  if (data.state !== 'ok') return <p className="ui-state" data-testid="kite-alerts-not-read">Your Kite alerts not read: {data.reason || 'no answer'}</p>;
  const rows = Array.isArray(data.rows) ? data.rows : [];
  return <div data-testid="kite-alerts">
    <p className="ui-state" data-testid="kite-alerts-headline">{alertsHeadline(rows)}</p>
    {rows.length ? <ul aria-label="Your Kite alerts">{rows.slice(0, SHOWN).map(r => <li key={r.id || r.name} data-testid="kite-alert" data-status={r.status}>
      <b>{r.name}</b> <span className="ui-chip" data-tone={r.status === 'on' ? 'ok' : 'info'} title={r.why_off || undefined}>{alertStatusWord(r.status)}</span>
      <br /><small>{r.condition || 'condition not given'}</small>
      <br /><small>{r.last_triggered ? `Last triggered ${whenText(r.last_triggered, now)}` : r.times ? `Triggered ${r.times} time${r.times === 1 ? '' : 's'}` : 'Not triggered yet'}
        {r.kind ? ` · ${r.kind}` : ''}</small>
    </li>)}</ul> : null}
    {rows.length > SHOWN ? <p className="ui-state"><small>{rows.length - SHOWN} more on Kite</small></p> : null}
    <p className="ui-state"><small>{data.basis}</small></p>
  </div>;
}

/** The card (its own read, kept a minute; the owner's Dashboard only). */
export default function KiteAlerts({now}) {
  const q = useQuery({queryKey: ['trades', 'kite-alerts'], retry: false, refetchOnWindowFocus: false, staleTime: 60_000,
    queryFn: () => getJson(`${trackerBaseUrl()}${KITE_ALERTS_PATH}`, {maxAgeMs: 60_000})});
  return <KiteAlertsBody data={q.data ?? null} error={q.error ? q.error.message || 'no answer' : ''} now={now} />;
}
