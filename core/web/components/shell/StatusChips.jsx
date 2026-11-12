'use client';
// Owner 4 Nov 2026 ("show them ONCE, in the app's top bar next to the clock"); T-3410 (owner 12 Nov 2026: "remove more from
// the header", Kite information once for both accounts, nothing duplicated): the header keeps only what a trader needs at
// a glance, each drawn once, here:
//   Session  "CLOSED", "IN SESSION · 3 h 19 m left" (+ the holiday or special-session line)
//   Kite     ONE chip for every Kite account: "Kite A ✓ B ✓ until 06:00" ("Dev PC", "Kite logged out" on a one-account
//            machine); its popover lists each account (logged in since, your book or tracking) and links System › Kite
//   Status   "2 to check" / "All OK": its popover holds what left the row: Prices and capture, Ready (System › Health),
//            Open risk (Trades), Chrome alerts off; each with its full words and its link
// The alert count is the header's bell (Strip.jsx AlertsButton; a blocked sound marks it), never a chip here. No page draws
// its own copy, and the Market strip under the header keeps the index prices only. Every chip's full words are its title.
// Pure view of the shell's one status read (market-panel.js marketPanelView) and the Kite account list. Read-only: nothing
// here changes a mode, a setting or an order, and nothing here logs in.
// T-2970: while the checks are read the Status button shows '…' (never a widening answer). T-3185: data-short = the words
// a chip keeps where the header's one row has no room (Shell.module.css draws them by layout.json header.fold).
import Link from 'next/link';
import {Suspense, lazy, useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore} from 'react';
import {chromeState, onChromeState} from '../alerts-global/chrome-notify';
import Popover, {useDismiss} from '../ui/Popover';
import {marketPanelView, statusSummary} from './market-panel';
import styles from './Shell.module.css';

// T-2524: the details' lines (teaching texts, the WS line and its read) load when the Status popover first opens
const MarketWhy = lazy(() => import('./MarketWhy'));
// measured before the browser paints; the server render has no layout
const useMeasureEffect = typeof window === 'undefined' ? useEffect : useLayoutEffect;
const WHY_LOADING = <span role="status" data-testid="market-why-loading">Reading the details…</span>;

/** T-3102: the owner's sign that alerts will not reach Chrome: {text, tone, title}; null while on, on a phone, for a viewer. Pure. */
export function chromeSign(access, state) {
  if (access !== 'owner' || (state !== 'off' && state !== 'blocked')) return null;
  return state === 'blocked'
    ? {text: 'Chrome alerts blocked', short: 'Chrome off', tone: 'crit', title: 'Chrome is blocking alert notifications. Open System › Health.'}
    : {text: 'Chrome alerts off', short: 'Chrome off', tone: 'act', title: 'Chrome notifications are off. Turn them on in System › Health.'};
}

/** The Kite chip's popover: each account's login (since when, your book or tracking), how long it lasts, where to log in. */
export function KiteDetails({kite}) {
  const rows = kite.accounts || [];
  const many = rows.length > 1;
  return (
    <span className={styles.popBody} data-testid="kite-accounts">
      <b>Kite login</b>
      {many ? (
        <span className={styles.popRows}>
          {rows.map((r) => (
            <span key={r.id} className={styles.popRow} data-account={r.id} data-state={r.state}>
              <span className="ui-tone" data-tone={r.state === 'in' ? 'ok' : 'act'} aria-hidden="true">{r.mark}</span>
              <span>{r.label}: {r.words}{r.since ? ` since ${r.since}` : ''} · {r.role === 'book' ? 'your book' : 'tracking'}</span>
            </span>
          ))}
        </span>
      ) : null}
      <span>{many ? kite.until : `${kite.full}.`}</span>
      <Link href="/system?view=kite" prefetch={false} data-testid={kite.loggedOut ? 'kite-warn' : undefined}>
        {kite.loggedOut ? 'Log in: System › Kite and accounts ›' : 'System › Kite and accounts ›'}</Link>
    </span>
  );
}

/** The one Kite chip: every account in its words; its popover holds the details. */
function KiteChip({kite}) {
  return (
    <Popover label={`Kite: ${kite.full}`} title={kite.full} trigger={kite.text} id="kite-accounts" role="group" align="end" width={340}
      triggerClassName={`ui-plain ui-tone ${styles.chip} ${styles.chipBtn}`} wrapClassName={styles.chipWrap} panelClassName={styles.pop}
      triggerProps={{'data-chip': 'kite', 'data-tone': kite.tone, 'data-short': kite.short, 'data-short-rank': '2', 'data-accounts': kite.accounts?.length || undefined}}>
      {() => <KiteDetails kite={kite} />}
    </Popover>
  );
}

export default function StatusChips({status, now, risk, learn = false}) {
  const access = status?.machine?.access;
  // the Kite account list: the shell's status read (lib/use-shell-status.js, owner machine only); null = not read
  const v = marketPanelView(status, now, risk, status?.kiteAccounts ?? null);
  const chrome = chromeSign(access, useSyncExternalStore(onChromeState, chromeState, () => 'unsupported'));
  const s = statusSummary(v, {chrome});
  // the Status details: open from their button, and always while the ? menu's Learn mode is on (its teaching notes)
  const [open, setOpen] = useState(false);
  const details = open || learn;
  const whyButton = useRef(null), whyPanel = useRef(null);
  useDismiss(open, () => setOpen(false), [whyButton, whyPanel], whyButton);   // the shared popover behaviour
  // the details lie just under the header (fixed: the header clips its own overflow)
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
      <KiteChip kite={v.kite} />
      <button type="button" ref={whyButton} className={`ui-plain ${styles.chip} ${styles.chipBtn}`} data-control="status-why" data-testid="status-button"
        data-tone={s.tone} data-look={s.look.join(' ') || undefined} aria-expanded={details} aria-controls="status-why"
        aria-label={`Status: ${s.text}. Prices and capture, ready to trade, open risk${chrome ? ', Chrome alerts' : ''}`}
        title="Prices and capture · ready to trade · open risk · alerts in Chrome" onClick={() => setOpen((x) => !x)}>{s.text}</button>
      {details ? (
        <div id="status-why" ref={whyPanel} className={`${styles.pop} ${styles.statusPop}`} style={top !== null ? {top} : undefined} role="group"
          aria-label="Status details" data-testid="market-why">
          <span className={styles.popBody}>
            {chrome ? <Link href="/system" prefetch={false} className="ui-tone" data-testid="chrome-sign" data-tone={chrome.tone} title={chrome.title}>{chrome.text} ›</Link> : null}
            <Suspense fallback={WHY_LOADING}><MarketWhy v={v} status={status} learn={learn} /></Suspense>
          </span>
        </div>
      ) : null}
    </div>
  );
}
