'use client';
// T-3397 (owner 12 Nov 2026): the Dashboard's "Your Kite alerts": the alerts you set on Kite, as Kite lists them
// (name, condition, on or off, when it last triggered), worked out by the trades service (core/trades/kite_calcs.py,
// GET /api/trades/personal/kite-alerts, the owner's alone). Read only: set or change an alert on Kite.
// T-3849 (17 Nov 2026: Account B's alerts were shown unlabelled whatever account was chosen): the read follows the
// viewer's one account choice (?account=a|b|both) and the card names the account of each list; Both is each account's
// own list, one after the other.
import {useQuery} from '@tanstack/react-query';
import {getJson} from '@/lib/get-json';
import {trackerBaseUrl} from '@/lib/backend-transport';
import {useAccountChoice, withAccount} from '@/lib/account-choice';
import {whenText} from '@/components/trades/trades-words';
import {AccountChip} from '@/components/trades/history/ChargesCheck';

export const KITE_ALERTS_PATH = '/api/trades/personal/kite-alerts';
const SHOWN = 8;   // a compact list: the latest triggered first; the rest are on Kite

/** UI WP-2 (spec H8, owner review 16 Nov: "1 alert on Kite, 1 on" and "COCHINSHIP on" read as a cut account name): an
 *  alert's status as a word of its own ("Active", "Off") and the count line in full words. */
export const alertStatusWord = s => (s === 'on' ? 'Active' : s ? String(s).charAt(0).toUpperCase() + String(s).slice(1) : 'Not known');
/** T-4275 (live review 20 Nov 2026: an alert that last triggered on 9 Sep read 'Active'): an alert still on that has already triggered says so. */
export const rowStatusWord = r => (r?.status === 'on' && r.last_triggered ? 'Triggered, still on' : alertStatusWord(r?.status));
export function alertsHeadline(rows) {
  if (!rows.length) return 'No alert set on Kite';
  const active = rows.filter(r => r.status === 'on').length;
  return `${rows.length} alert${rows.length === 1 ? '' : 's'} on Kite · ${active} active`;
}

/** The card's body for one answer (pure: tests render it with a fixed answer and clock). */
export function KiteAlertsBody({data, error = '', now = Date.now()}) {
  if (error) return <p className="ui-state" data-tone="act" data-testid="kite-alerts-unreadable">Your Kite alerts not read: {error}</p>;
  if (!data) return <p className="ui-state" role="status" aria-busy="true">Reading your Kite alerts…</p>;
  if (Array.isArray(data.accounts)) return <div data-testid="kite-alerts-accounts">{data.accounts.map(block =>
    <KiteAlertsBody key={block.account?.id} data={block} now={now} />)}</div>;
  if (data.state !== 'ok') return <p className="ui-state" data-testid="kite-alerts-not-read"><AccountChip account={data.account} />{' '}
    Your Kite alerts not read: {data.reason || 'no answer'}</p>;
  const rows = Array.isArray(data.rows) ? data.rows : [];
  return <div data-testid="kite-alerts" data-account={data.account?.letter}>
    <p className="ui-state" data-testid="kite-alerts-headline"><AccountChip account={data.account} />{' '}{alertsHeadline(rows)}</p>
    {rows.length ? <ul aria-label="Your Kite alerts">{rows.slice(0, SHOWN).map(r => <li key={r.id || r.name} data-testid="kite-alert" data-status={r.status}>
      <b>{r.name}</b> <span className="ui-chip" data-tone={r.status === 'on' ? 'ok' : 'info'} title={r.why_off || undefined}>{rowStatusWord(r)}</span>
      <br /><small>{r.condition || 'condition not given'}</small>
      <br /><small>{r.last_triggered ? `Last triggered ${whenText(r.last_triggered, now)}` : r.times ? `Triggered ${r.times} time${r.times === 1 ? '' : 's'}` : 'Not triggered yet'}
        {r.kind ? ` · ${r.kind}` : ''}</small>
    </li>)}</ul> : null}
    {rows.length > SHOWN ? <p className="ui-state"><small>{rows.length - SHOWN} more on Kite</small></p> : null}
    <p className="ui-state"><small>{data.basis}</small></p>
  </div>;
}

/** The card (its own read per account choice, kept a minute; the owner's Dashboard only). */
export default function KiteAlerts({now}) {
  const [account] = useAccountChoice();
  const q = useQuery({queryKey: ['trades', 'kite-alerts', account], retry: false, refetchOnWindowFocus: false, staleTime: 60_000,
    queryFn: () => getJson(`${trackerBaseUrl()}${withAccount(KITE_ALERTS_PATH, account)}`, {maxAgeMs: 60_000})});
  return <KiteAlertsBody data={q.data ?? null} error={q.error ? q.error.message || 'no answer' : ''} now={now} />;
}
