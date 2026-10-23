'use client';
// T-1574: the Desk's Review in the app's one drawer. Every section of the old Desk's Review (desk-review.js SECTIONS) is
// listed in its order with its own words; two are ported so far, on the old Desk's own builders: "Your closed trades"
// (GET /personal/closed, desk-review.js closedTrackerReview: what happened and what to learn, from your fills and rules)
// and "Your day vs MIA" (GET /personal/day-review, desk-model.js dayReviewView). The others say so and link to the old
// Desk's Review until they are ported. Read-only: nothing here approves, orders or hides anything.
import {useQuery} from '@tanstack/react-query';
import FactRows from '@/components/ui/FactRows';
import {getJson} from '@/lib/get-json';
import {M, F, REVIEW} from './desk-core';
import {DESK_KEY} from './useDeskReads';
import styles from './Desk.module.css';

// T-1473: raw server / config text goes through FactRows `facts` (lib/ui-core/fact-format: codes said in words)
const kv = lines => lines.map((l, i) => ({key: `${l.k}-${i}`, label: l.k, value: l.v ?? '—', tone: l.tone || 'calm'}));

function ClosedTrades({src, now}) {
  const q = useQuery({queryKey: [DESK_KEY, 'review-closed'], queryFn: () => getJson(`${M.API_BASE}/personal/closed`, {maxAgeMs: 24_000}), refetchInterval: 30000, retry: false});
  if (q.error) return <p className={styles.state}>Tracker closed legs UNAVAILABLE: {q.error.message}</p>;
  if (!q.data) return <p className={styles.state}>Reading the Tracker closed legs…</p>;
  const recs = q.data.items || [];
  const m = src.monitor || {};
  const rules = M.rulesFromItems([...(m.queue?.items || []), ...(m.queue?.blocked || []), ...(m.queue?.hard_to_exit || []), ...(m.queue?.held || []), ...(src.history || [])], true);
  if (!recs.length) return <p className={styles.state}>No trade of yours closed today (from your Kite fills).</p>;
  return <>{recs.map(rec => {
    const rv = REVIEW.closedTrackerReview(rec, {plan: q.data.plan_exit, candles: null, candlesReason: 'not read in this view', rules, seen: src.seen?.get?.(String(rec.id)) || null, now});
    return <section key={rec.id} data-testid="review-closed-leg" data-leg={rec.id}><h3>{rv.name}</h3><FactRows facts={kv(rv.lines)} label={rv.name} /></section>;
  })}</>;
}

function DayReview() {
  const day = F.todayIst();
  const q = useQuery({queryKey: [DESK_KEY, 'review-day', day], queryFn: () => getJson(`${M.API_BASE}/personal/day-review?date=${encodeURIComponent(day)}`), retry: false});
  if (q.error) return <p className={styles.state}>The day review could not be read: {q.error.message}</p>;
  if (!q.data) return <p className={styles.state}>Reading the day review…</p>;
  const v = M.dayReviewView(q.data);
  if (!v.available) return <p className={styles.state}>{v.text}</p>;
  return <>{[v.yours, v.mia].map(p => <section key={p.title} data-testid={`dayreview-${p === v.yours ? 'yours' : 'mia'}`}>
    <h3>{p.title} <span className="ui-chip" data-tone="mute">{p.tag}</span></h3>
    {p.unavailable ? <p className={styles.state}>Not available: {p.unavailable}</p> : <FactRows facts={kv(p.rows)} label={p.title} />}
  </section>)}
  {v.overlap.length ? <ul>{v.overlap.map((o, i) => <li key={i}>{o}</li>)}</ul> : null}
  <p className={styles.state}>{v.label}</p></>;
}

export default function ReviewDrawer({src, now}) {
  return (
    <div className={styles.review} data-testid="desk-review">
      {REVIEW.SECTIONS.map(s => (
        <section key={s.id} data-review={s.id}>
          <h3>{s.title}</h3>
          <p className={styles.state}>{s.blurb}</p>
          {s.id === 'closed' ? <ClosedTrades src={src} now={now} /> : s.id === 'dayreview' ? <DayReview />
            : <p className={styles.state}>Not in the new Desk yet: <a href="/orchestrator?desk=old">open the current Desk</a> › Review.</p>}
        </section>
      ))}
    </div>
  );
}
