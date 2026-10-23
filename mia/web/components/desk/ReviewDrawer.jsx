'use client';
// T-1574 / T-1601: the Desk's Review in the app's one drawer. Every section of the old Desk's Review (desk-review.js
// SECTIONS) is a button in its order with its own words; one section is shown at a time (the last one opened is
// remembered on this browser, as the old Desk does) and it reads only while it is shown. Ported on the old Desk's own
// builders: "Your closed trades" (GET /personal/closed, desk-review.js closedTrackerReview), "Your day vs MIA"
// (GET /personal/day-review, desk-model.js dayReviewView) and, T-1601, every section in ReviewSections.jsx on the shared
// desk-review.js views. The rest say where they still are. Read-only: nothing here approves, orders or hides anything.
import {useState} from 'react';
import {useQuery} from '@tanstack/react-query';
import FactRows from '@/components/ui/FactRows';
import {getJson} from '@/lib/get-json';
import {M, F, REVIEW} from './desk-core';
import {DESK_KEY} from './useDeskReads';
import {useDeskLive} from './DeskLive';
import {PORTED} from './ReviewSections';
import styles from './Desk.module.css';
import rs from './Review.module.css';

// T-1473: raw server / config text goes through FactRows `facts` (lib/ui-core/fact-format: codes said in words)
const kv = lines => lines.map((l, i) => ({key: `${l.k}-${i}`, label: l.k, value: l.v ?? '—', tone: l.tone || 'calm'}));
export const REVIEW_KEY = 'mia.desk.review';   // the old Desk's key: the last opened section, a per-viewer convenience
const readPref = () => { try { return window.localStorage.getItem(REVIEW_KEY); } catch { return null; } };
const writePref = v => { try { window.localStorage.setItem(REVIEW_KEY, v); } catch { /* preference only */ } };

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

// the sections that live elsewhere until they are ported (said in words, with the way there)
const ELSEWHERE = {
  replay: <>Not in the new Desk yet: <a href="/orchestrator?desk=old">open the current Desk</a> › Review › Day replay.</>,
  test: <>Not in the new Desk yet: <a href="/orchestrator?desk=old">open the current Desk</a> › Review › TEST runs.</>,
  markets: <>Manual watch charts: <a href="/chart">open Charts</a>. The option-alert workspace is still in <a href="/orchestrator?desk=old">the current Desk</a> › Review › Markets.</>,
  operations: <>Release readiness and service health: <a href="/system">open System</a>. After-close batches and service performance are still in <a href="/orchestrator?desk=old">the current Desk</a> › Review › Operations.</>,
};

export default function ReviewDrawer({src, now}) {
  const live = useDeskLive();
  const [id, setId] = useState(() => { const p = readPref(); return REVIEW.SECTIONS.some(s => s.id === p) ? p : 'outcomes'; });
  const open = next => { if (!REVIEW.SECTIONS.some(s => s.id === next)) return; setId(next); writePref(next); };
  const s = REVIEW.SECTIONS.find(x => x.id === id);
  const liveSrc = live ? live.src : src, liveNow = live ? live.now : now;
  const Ported = PORTED[id];
  return (
    <div className={styles.review} data-testid="desk-review">
      <nav className={rs.nav} aria-label="Review sections">
        {REVIEW.SECTIONS.map(x => <button key={x.id} type="button" className="ui-btn" data-section={x.id} aria-pressed={x.id === id} title={x.blurb} onClick={() => open(x.id)}>{x.title}</button>)}
      </nav>
      <section key={id} className={rs.sec} data-review={id}>
        <h2>{s.title}</h2>
        <p className={styles.state}>{s.blurb}</p>
        {id === 'closed' ? <ClosedTrades src={liveSrc} now={liveNow} /> : id === 'dayreview' ? <DayReview />
          : Ported && live ? <Ported onOpen={open} /> : <p className={styles.state}>{ELSEWHERE[id] || 'Not in the new Desk yet.'}</p>}
      </section>
    </div>
  );
}
