'use client';
// Owner 9 Nov 2026 ("refactor, not change"): two old Trades cards moved back (deleted in the 9 Nov Trades rebuild):
// "Your day vs the ideas" (T-1323 / T-1923: GET /api/ideas/personal/day-review, worded by lib/desk-shared.js DAY
// dayReviewView: your trades | the paper ideas, facts only) and "Alerts on your trades" (T-1184: today's whole list from
// the shell's one alerts feed, lib/alert-view.js tradeAlertLines; acknowledge in the Alert box). Read-only.
import {useQuery} from '@tanstack/react-query';
import FactRows from '@/components/ui/FactRows';
import EmptyState from '@/components/ui/EmptyState';
import ReadError from '@/components/ui/ReadError';
import {getJson} from '@/lib/get-json';
import {orchestratorBaseUrl} from '@/lib/backend-transport';
import {sessionPeriod} from '@/lib/poll-cadence';
import {lastGoodText} from '@/lib/read-failure';
import {plainLabel} from '@/lib/ui-core/plain-words.js';
import {tradeAlertLines} from '@/lib/alert-view';
import {useMonitorFeed} from '@/components/alerts-global/monitor-feed';
import {kiteDisplayName} from '@/lib/personal-trades';
import {DAY, F} from '@/lib/desk-shared';
import {DEFAULT_ACCOUNT, withAccount} from '@/lib/account-choice';
import styles from './History.module.css';

const kv = lines => lines.map((line, i) => ({key: `${line.k}-${i}`, label: line.k, value: line.v ?? '—', tone: line.tone || 'calm'}));
// T-3419: `account` = the viewer's Kite account choice (a, b or both): your side is that account's own trades
export const DAY_REVIEW_PATH = (day, account = DEFAULT_ACCOUNT) => withAccount(`/api/ideas/personal/day-review?date=${encodeURIComponent(day)}`, account);

export function DayVsIdeasView({body}) {
  const view = DAY.dayReviewView(body);
  if (!view.available) return <EmptyState state="unavailable" title={view.text} reason="The review compares your trades with the ideas; it is read again on the next refresh." />;
  return <div data-testid="trades-day-review">
    {[view.yours, view.mia].map((part, i) => <section key={part.title} data-testid={i === 0 ? 'dayreview-yours' : 'dayreview-mia'}>
      <h4 className={styles.dim}>{part.title} <span className="ui-chip" data-tone="mute">{part.tag}</span></h4>
      {part.unavailable ? <p className={styles.dim}>Not available: {part.unavailable}</p> : <FactRows facts={kv(part.rows)} label={part.title} />}
    </section>)}
    {view.overlap.length ? <ul>{view.overlap.map((line, i) => <li key={i}>{line}</li>)}</ul> : null}
    <p className={styles.dim}>{view.label}</p>
  </div>;
}

export function DayVsIdeas({account = DEFAULT_ACCOUNT}) {
  const day = F.todayIst();
  const q = useQuery({queryKey: ['trades-day-review', day, account], retry: false, refetchIntervalInBackground: false,
    queryFn: () => getJson(`${orchestratorBaseUrl()}${DAY_REVIEW_PATH(day, account)}`), refetchInterval: () => sessionPeriod(60000)});
  if (q.error) return <ReadError what="today's review" lastGood={lastGoodText(q.dataUpdatedAt)} onRetry={() => q.refetch()} />;
  if (!q.data) return <p className={styles.dim} role="status">Reading today’s review…</p>;
  // Both: each account's own review, named, one after the other (never one mixed tally)
  if (Array.isArray(q.data.accounts)) return <div data-testid="dayreview-accounts">{q.data.accounts.map(body =>
    <section key={body.account?.id} data-account={body.account?.letter}><h4 className={styles.dim}>{body.account?.label}</h4>
      <DayVsIdeasView body={body} /></section>)}</div>;
  return <DayVsIdeasView body={q.data} />;
}

const WORDS = {nameOf: tradingsymbol => kiteDisplayName({tradingsymbol}), wordOf: plainLabel};

export function TradeAlertsView({feed, now}) {
  const v = tradeAlertLines(feed, now, WORDS);
  return <div data-testid="pt-alerts" data-state={v.state}>
    {v.state === 'loading' ? <p className={styles.dim}>Reading alerts…</p>
      : v.state === 'unavailable' ? <p className={styles.warn}>The alerts on your trades could not be read just now; the header reads them again on its next refresh. Never read this as &quot;no alert&quot;.</p>
        : !v.rows.length ? <div data-testid="pt-alerts-empty"><EmptyState state="none" title="No alert on your trades today" today
          reason="An alert shows here when an open trade nears its stop or target, or its exit time comes." /></div>
          : <ul className={styles.alertList}>{v.rows.map(r => <li key={r.id} data-testid="pt-alert" data-tone={r.tone}>
            <span className="num">{r.time}</span><strong>{r.name}</strong><span>{r.what}</span></li>)}</ul>}
    {v.more ? <p className={styles.dim}>+{v.more} earlier today</p> : null}
    <p className={styles.dim}>Acknowledge in the Alert box at the top. Alerts about the ideas stay on the Desk.</p>
  </div>;
}

export function TradeAlerts({now}) {
  return <TradeAlertsView feed={useMonitorFeed()} now={now} />;
}
