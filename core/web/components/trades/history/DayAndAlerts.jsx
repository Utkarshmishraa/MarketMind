'use client';
// Owner 9 Nov 2026 ("refactor, not change"): two old Trades cards moved back (deleted in the 9 Nov Trades rebuild):
// "Your day vs the ideas" (T-1323 / T-1923: GET /api/ideas/personal/day-review, worded by lib/desk-shared.ts DAY
// dayReviewView: your trades | the paper ideas, facts only) and "Alerts on your trades" (T-1184: today's whole list from
// the shell's one alerts feed, lib/alert-view.js tradeAlertLines; acknowledge in the Alert box). Read-only.
import Loading from '@/components/ui/Loading';
import {useQuery} from '@tanstack/react-query';
import FactRows from '@/components/ui/FactRows';
import EmptyState from '@/components/ui/EmptyState';
import ReadError from '@/components/ui/ReadError';
import {getJson} from '@/lib/get-json';
import {ideasBaseUrl} from '@/lib/backend-transport';
import {sessionPeriod} from '@/lib/poll-cadence';
import {lastGoodText} from '@/lib/read-failure';
import {tradeAlertLines} from '@/lib/alert-view';
import {istClock} from '@/lib/ist-format';
import {useMonitorFeed} from '@/components/alerts-global/monitor-feed';
import {eventName, kiteDisplayName} from '@/lib/personal-trades';
import {price, shortContract} from '../trades-words';
import {DAY, F} from '@/lib/desk-shared';
import {DEFAULT_ACCOUNT, withAccount} from '@/lib/account-choice';
import styles from './History.module.css';
import {Chip} from '@/components/ui';

const kv = lines => lines.map((line, i) => ({key: `${line.k}-${i}`, label: line.k, value: line.v ?? '—', tone: line.tone || 'calm'}));
// T-3419: `account` = the viewer's Kite account choice (a, b or both): your side is that account's own trades
export const DAY_REVIEW_PATH = (day, account = DEFAULT_ACCOUNT) => withAccount(`/api/ideas/personal/day-review?date=${encodeURIComponent(day)}`, account);

// UI spec TH7 (16 Nov: "T1 before stop"): the paper row in words. TH3 (21 repeated labels "NIFTY NIFTY … PAGEIND" under
// the chart): the overlap lines counted once each ("NIFTY ×18 · PAGEIND"). Page-local, over desk-day.js's served words.
// WP-1: use lib/plain-words.ts for the row label once the display-name map has it.
const ROW_WORDS = {'T1 before stop': 'Reached target 1 first'};
export function countedLines(lines) {
  const by = new Map();
  for (const l of lines || []) by.set(l, (by.get(l) || 0) + 1);
  return [...by].map(([l, n]) => (n > 1 ? `${l} ×${n}` : l));
}
const wordRows = part => ({...part, rows: (part.rows || []).map(r => ({...r, k: ROW_WORDS[r.k] || r.k}))});

export function DayVsIdeasView({body}) {
  const raw = DAY.dayReviewView(body);
  const view = raw.available ? {...raw, yours: wordRows(raw.yours), mia: wordRows(raw.mia), overlap: countedLines(raw.overlap)} : raw;
  if (!view.available) return <EmptyState state="unavailable" title={view.text} reason="The review compares your trades with the ideas; it is read again on the next refresh." />;
  return <div data-testid="trades-day-review">
    {[view.yours, view.mia].map((part, i) => <section key={part.title} data-testid={i === 0 ? 'dayreview-yours' : 'dayreview-mia'}>
      <h4 className={styles.dim}>{part.title} <Chip tone="mute">{part.tag}</Chip></h4>
      {part.unavailable ? <p className={styles.dim}>Not available: {part.unavailable}</p> : <FactRows facts={kv(part.rows)} label={part.title} />}
    </section>)}
    {view.overlap.length ? <p className={styles.dim} data-testid="dayreview-overlap">Both: {view.overlap.join(' · ')}</p> : null}
    <p className={styles.dim}>{view.label}</p>
  </div>;
}

export function DayVsIdeas({account = DEFAULT_ACCOUNT}) {
  const day = F.todayIst();
  const q = useQuery({queryKey: ['trades-day-review', day, account], retry: false, refetchIntervalInBackground: false,
    queryFn: () => getJson(`${ideasBaseUrl()}${DAY_REVIEW_PATH(day, account)}`), refetchInterval: () => sessionPeriod(60000)});
  if (q.error) return <ReadError what="today's review" lastGood={lastGoodText(q.dataUpdatedAt)} onRetry={() => q.refetch()} />;
  if (!q.data) return <Loading label="Reading today’s review…" lines={1} />;
  // Both: each account's own review, named, one after the other (never one mixed tally)
  if (Array.isArray(q.data.accounts)) return <div data-testid="dayreview-accounts">{q.data.accounts.map(body =>
    <section key={body.account?.id} data-account={body.account?.letter}><h4 className={styles.dim}>{body.account?.label}</h4>
      <DayVsIdeasView body={body} /></section>)}</div>;
  return <DayVsIdeasView body={q.data} />;
}

const WORDS = {nameOf: tradingsymbol => kiteDisplayName({tradingsymbol}), wordOf: eventName};
// T-3939: the alert names its contract as the list beside it does (shortContract); Kite's display name in the tooltip

/** T-3922 (live 17 Nov: the row said "Last alert Target 2 hit 11:17", this card listed only Target 1): the trades
 *  service keeps every target after the first quiet on purpose (one target alert a session), so those never reach the
 *  alert feed. The view's `quiet` part lists them; here they become rows of this card: time, contract, "Target 2
 *  reached", marked quiet (no sound, nothing to acknowledge). Pure. */
export function quietRows(part, positionId = null) {
  const rows = part && part.state === 'ok' && Array.isArray(part.rows) ? part.rows : [];
  return rows.filter(r => r && r.at && (positionId == null || String(r.position_id ?? '') === String(positionId)))
    .map(r => ({id: `quiet-${r.id}`, time: istClock(r.at) || '—', name: r.name || r.symbol || 'your position',
    what: `Target ${r.n} reached${typeof r.level === 'number' ? ` at ${price(r.level)}` : ''}`, tone: 'calm', quiet: true, why: r.why || ''}));
}

/** Keep the server's response shape; Open can narrow the shared feed by its documented position_id. */
export function alertsForPosition(feed, positionId = null) {
  if (positionId == null || !Array.isArray(feed?.data?.alerts)) return feed;
  return {...feed, data: {...feed.data, alerts: feed.data.alerts.filter(a => a && String(a.position_id ?? '') === String(positionId))}};
}

/** The feed's rows and the quiet ones, newest first (both are today's, so the IST clock orders them). */
export function withQuiet(rows, quiet) {
  return [...rows, ...quiet].map((r, i) => [r, i]).sort((a, b) => (a[0].time < b[0].time ? 1 : a[0].time > b[0].time ? -1 : a[1] - b[1])).map(([r]) => r);
}

export function TradeAlertsView({feed, now, quiet = null, positionId = null}) {
  const v = tradeAlertLines(alertsForPosition(feed, positionId), now, WORDS);
  const silent = quietRows(quiet, positionId);
  // the feed not read: the quiet rows (the trades service's own) still show, under the line that says so
  const rows = v.state === 'ok' ? withQuiet(v.rows, silent) : silent;
  return <div data-testid="pt-alerts" data-state={v.state}>
    {v.state === 'loading' ? <p className={styles.dim}>Reading alerts…</p>
      : v.state === 'unavailable' ? <p className={styles.warn}>The alerts {positionId == null ? 'on your trades' : 'for this position'} could not be read just now; the header reads them again on its next refresh. Never read this as &quot;no alert&quot;.</p>
      : !rows.length ? <div data-testid="pt-alerts-empty"><EmptyState state="none" title={positionId == null ? 'No alert on your trades today' : 'No alert on this position today'} today
          reason="An alert shows here when an open trade nears its stop or target, or its exit time comes." /></div> : null}
    {rows.length ? <ul className={styles.alertList}>{rows.map(r => <li key={r.id} data-testid="pt-alert" data-tone={r.tone} data-quiet={r.quiet ? 'true' : undefined}
      title={r.quiet ? r.why || undefined : undefined}>
      <span className="num">{r.time}</span><strong title={r.name}>{shortContract(r.name)}</strong><span>{r.what}{r.quiet ? <small> · no sound</small> : null}</span></li>)}</ul> : null}
    {v.more ? <p className={styles.dim}>+{v.more} earlier today</p> : null}
    {silent.length ? <p className={styles.dim} data-testid="pt-alerts-quiet-note">Only the first target of the day rings; the later ones are listed here without a sound.</p> : null}
    <p className={styles.dim}>Acknowledge in the Alert box at the top. Alerts about the ideas stay in Ideas.</p>
  </div>;
}

export function TradeAlerts({now, quiet = null, positionId = null}) {
  return <TradeAlertsView feed={useMonitorFeed()} now={now} quiet={quiet} positionId={positionId} />;
}
