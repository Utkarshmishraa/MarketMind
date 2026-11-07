'use client';
// Owner 4 Nov 2026 ("show them ONCE, in the app's top bar next to the clock"): the ONE place the app's state chips are
// drawn: Session ("CLOSED", "IN SESSION · 3 h 19 m left", + the holiday or special-session line) · Kite ("Dev PC", "Kite
// OK until 06:00", "Kite logged out" + its "Log in to Kite ›" link) · Data ("Prices 2 s · capture OK") · Ready ("Ready" or
// "1 to fix: …", opens System › Health) · Open risk ("No open trades", "3 open · ₹x at stops", opens Trades). The alert
// count is the header's bell next to them (Strip.jsx AlertsButton), never a second chip. Rendered by the shell header
// (Strip) only; no page draws its own copy, and the Market strip under the header keeps the index prices only. Compact
// chips in a group that wraps (never cut): every chip's full words are its title and the "?" details. Pure view of the
// shell's one status read (market-panel.js marketPanelView). Read-only: nothing here changes a mode, a setting or an order.
// T-2970: while the checks are read the Ready chip shows '…' in the room 'Ready' takes (its name says 'Checking…'), so the
// answer never widens or narrows the header row (the old 'Checking…' frame was 32 px wider than 'Ready': header CLS).
// T-3185: data-short = the words a chip keeps where the header's one row has no room (Shell.module.css draws them, by the
// widths of layout.json header.fold; the DOM text and the title stay the full words); rank 1 gives way first.
import Link from 'next/link';
import {Suspense, lazy, useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore} from 'react';
import {chromeState, onChromeState} from '../alerts-global/chrome-notify';
import {useDismiss} from '../ui/Popover';
import {marketPanelView} from './market-panel';
import {OPEN_RISK_HREF} from '@/lib/open-risk';
import styles from './Shell.module.css';

// T-2524: the details' lines (teaching texts, the WS line and its read) load when the details first open
const MarketWhy = lazy(() => import('./MarketWhy'));
// measured before the browser paints; the server render has no layout
const useMeasureEffect = typeof window === 'undefined' ? useEffect : useLayoutEffect;
const WHY_LOADING = <p role="status" data-testid="market-why-loading">Reading the details…</p>;

/** T-3102: the owner's sign that alerts will not reach Chrome: {text, tone, title}; null while on, on a phone, for a viewer. Pure. */
export function chromeSign(access, state) {
  if (access !== 'owner' || (state !== 'off' && state !== 'blocked')) return null;
  return state === 'blocked'
    ? {text: 'Chrome alerts blocked', short: 'Chrome off', tone: 'crit', title: 'Chrome is blocking alert notifications. Open System › Health.'}
    : {text: 'Chrome alerts off', short: 'Chrome off', tone: 'act', title: 'Chrome notifications are off. Turn them on in System › Health.'};
}

/** Known only in the browser, so it appears after the first paint: from 1280 it lies over the Market strip (Shell.jsx .signs),
 *  never in the header's wrapping row, which it would push the page down with; below that `seat` draws it in the chips' own
 *  grid row. */
export function ChromeSign({access, seat = false}) {
  const sign = chromeSign(access, useSyncExternalStore(onChromeState, chromeState, () => 'unsupported'));
  return sign ? <Link href="/system" prefetch={false} className={`ui-chip ${styles.chip} ${seat ? styles.seatHeader : ''}`} data-testid="chrome-sign" data-tone={sign.tone} data-short={sign.short} title={sign.title}>{sign.text}</Link> : null;
}

export default function StatusChips({status, now, risk, learn = false}) {
  const v = marketPanelView(status, now, risk);
  const [open, setOpen] = useState(false);
  const details = open || learn;
  const whyButton = useRef(null), whyPanel = useRef(null);
  useDismiss(open, () => setOpen(false), [whyButton, whyPanel], whyButton);   // the shared popover behaviour
  // the details lie just under the header, however many lines the chips wrapped to
  const [top, setTop] = useState(null);
  useMeasureEffect(() => {
    if (!details) return undefined;
    const place = () => { const h = whyButton.current?.closest?.('header'); if (h) setTop(Math.round(h.getBoundingClientRect().bottom) + 2); };
    place();
    window.addEventListener?.('resize', place);
    return () => window.removeEventListener?.('resize', place);
  }, [details]);
  return (
    <div className={styles.chips} data-testid="status-chips" role="group" aria-label="Status">
      <span className={`ui-chip ${styles.chip}`} data-tone={v.session.tone} data-chip="phase" data-phase={v.session.id} data-short={v.short.phase} data-short-rank="1" title={v.session.title}>
        {v.session.text}{v.session.line ? <span className={styles.dayLine} data-testid="session-day-line"> · {v.session.line}</span> : null}</span>
      <span className={`ui-tone ${styles.chip}`} data-chip="kite" data-tone={v.kite.tone} data-short={v.short.kite} data-short-rank="2" title={v.kite.full}>{v.kite.text}</span>
      {v.kite.loggedOut ? <span className={styles.chip} data-tone="crit" role="status" data-testid="kite-warn"
        title="Kite logged out: prices stop updating. Log in on System › Kite and accounts (the live PC only).">
        <Link href="/system?view=kite" prefetch={false} aria-label="Log in to Kite: System › Kite and accounts" data-short="Log in ›" data-short-rank="2">Log in to Kite ›</Link></span> : null}
      <span className={`ui-tone ${styles.chip}`} data-chip="data" data-tone={v.data.tone} data-short={v.short.data} data-short-rank="1" title={v.data.title}>{v.data.text}</span>
      <Link href="/system" prefetch={false} className={`ui-chip ${styles.chip} ${styles.ready}`} data-chip="ready" data-state={v.ready.state} data-tone={v.ready.tone} data-short={v.short.ready} data-short-rank="1"
        title={v.ready.title} aria-label={`${v.ready.word}: open System › Health`}>{v.ready.state === 'pending' ? '…' : v.ready.word}</Link>
      <Link href={OPEN_RISK_HREF} prefetch={false} className={`${styles.chip} ${styles.risk}`} data-chip="risk" data-testid="market-open-risk" data-state={v.risk.state}
        data-tone={v.risk.tone} data-short={v.short.risk} data-short-rank="2" title={v.risk.title || v.risk.text}>{v.risk.text}</Link>
      <ChromeSign access={status?.machine?.access} seat />
      {/* T-2169: the button is a plain (unpainted) touch target; the small themed "?" circle is its inner ui-q mark */}
      <button type="button" ref={whyButton} className={`ui-plain ${styles.why}`} data-control="status-why" aria-expanded={details} aria-controls="status-why"
        aria-label="What these mean (session, Kite, data, ready, open risk)" onClick={() => setOpen((x) => !x)}><span className="ui-q" aria-hidden="true">?</span></button>
      {details ? (
        <div id="status-why" ref={whyPanel} className={styles.chipsWhy} style={top !== null ? {top} : undefined} role="note" data-testid="market-why">
          <Suspense fallback={WHY_LOADING}><MarketWhy v={v} status={status} learn={learn} /></Suspense>
        </div>
      ) : null}
    </div>
  );
}
