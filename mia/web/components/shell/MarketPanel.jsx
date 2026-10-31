'use client';
// T-1399 (owner 22 Oct ~20:15 "I should be able to see indices prices always on screens ... centralised common details to
// one place so it's visible all the time like alerts"); T-2116 (owner 29 Oct): the Market & status STRIP, one thin row
// directly under the header on every page and width (it left the right rail, which is alerts only now). T-2507 (design
// 8.1 / 8.2): "can I trust the system right now, and does anything need me?". Left, fixed: Session (time left; the
// holiday or special-session line) · Kite "OK until 06:00" · Data "Prices 2 s · capture OK" · Ready ("Ready" or "1 to fix:
// …", opens System › Health) · Open risk "3 open · ₹x at stops" (never a P&L figure; Trades, riskiest first) · Alerts "2
// need you · 1 new since HH:MM" (opens the rail) and at most one warning. Right: NIFTY 50, BANK NIFTY, FIN NIFTY, MIDCAP
// and India VIX (last, change %, direction cue, age; the close when the market is closed) from the shell's ONE
// /api/market/indices poll: a static row when it fits, else it moves by itself (lib/ui-core/ticker.js). On a phone the
// fixed part keeps the session, Kite and Ready; "?" opens the full words of every part. The System pill and the "No
// orders" chip are gone (the Ready chip; the ? menu says No orders).
import Link from 'next/link';
import {useEffect, useLayoutEffect, useRef, useState} from 'react';
import {useDismiss} from '../ui/Popover';
import {marketPanelView} from './market-panel';
import {wsView} from './ws-view';
import {useDataset} from '@/hooks/query-core';
import {OPEN_RISK_HREF} from '@/lib/open-risk';
import {alertsChipView} from '../alerts-global/alert-count';
import LiveValue from '../dashboard/LiveValue';
import {WHY, phaseWhy, quoteWhy} from './teaching';
import {tickerMode, tickerSeconds} from '@/lib/ui-core/ticker.js';
import {LAYOUT} from '@/lib/ui-layout';
import styles from './Shell.module.css';

const REDUCED = '(prefers-reduced-motion: reduce)';
// measured before the browser paints (no frame with the wrong mode); the server render has no layout
const useMeasureEffect = typeof window === 'undefined' ? useEffect : useLayoutEffect;

/** The index rows; `copy` = the moving loop's second copy (hidden from screen readers, no data-index). */
function IndexRows({rows, copy = false}) {
  return (
    <table className={styles.mktTable} data-testid={copy ? undefined : 'market-indices'} aria-label={copy ? undefined : 'Index prices'}
      aria-hidden={copy ? 'true' : undefined} data-copy={copy ? 'true' : undefined}>
      <tbody>
        {rows.map((r) => (
          <tr key={r.name} data-index={copy ? undefined : r.name} data-age-state={r.ageState} title={r.title || undefined}>
            <th scope="row">{r.name}</th>
            {/* a new price cues up / down for 400 ms (T-584); T-1616: each value in a .cell span (no shift when it gains a digit) */}
            <LiveValue as="td" className={styles.num} value={r.lastValue}><span className={styles.cell}>{r.last}</span></LiveValue>
            <td className={`${styles.num} ui-tone`} data-tone={r.tone}><span className={styles.cell}>{r.change}</span></td>
            <td className={styles.age} data-age-tone={r.ageTone} title={r.ageTitle || undefined}><span className={styles.cell}>{r.age}</span></td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** The measured ticker: static / marquee / scroll (lib/ui-core/ticker.js), re-measured when either box changes size. */
function useTicker(view, track, key) {
  const [t, setT] = useState({mode: 'static', seconds: 0});
  useMeasureEffect(() => {
    const v = view.current, tr = track.current;
    if (!v || !tr || typeof ResizeObserver === 'undefined') return undefined;
    const media = typeof window.matchMedia === 'function' ? window.matchMedia(REDUCED) : null;
    const measure = () => {
      const trackW = tr.firstElementChild ? tr.firstElementChild.getBoundingClientRect().width : 0;
      const mode = tickerMode({trackW, viewW: v.clientWidth, reducedMotion: Boolean(media?.matches)});
      const seconds = mode === 'marquee' ? tickerSeconds(trackW, LAYOUT.ticker) : 0;
      setT((old) => (old.mode === mode && old.seconds === seconds ? old : {mode, seconds}));
    };
    const observer = new ResizeObserver(measure);
    observer.observe(v);
    if (tr.firstElementChild) observer.observe(tr.firstElementChild);
    media?.addEventListener?.('change', measure);
    measure();
    return () => { observer.disconnect(); media?.removeEventListener?.('change', measure); };
  }, [view, track, key]);
  return t;
}

/** The details' Data line with the Kite stream (WS) in words. T-1928: the WS state is read only while this line is
 *  shown (the shellStream dataset, polled while mounted), never on a page load: the read waited 3 s on every page
 *  whenever the collector rests. The last answer stays through a failed read. */
function DataWhy({title, learn}) {
  const q = useDataset('shellStream');
  const ws = wsView(q.data ?? (q.isError ? null : undefined));
  return <p data-chip="ws"><b>Data.</b> {title}. {ws.title}.{learn ? ` ${WHY.data}` : ''}</p>;
}

export default function MarketPanel({status, now, risk, learn = false, alerts = null, seenAt = null, onAlerts = () => {}}) {
  const v = marketPanelView(status, now, risk);
  const al = alertsChipView(alerts, seenAt);
  const [open, setOpen] = useState(false);
  const [touched, setTouched] = useState(false);
  const details = open || learn;
  const whyButton = useRef(null), whyPanel = useRef(null), view = useRef(null), track = useRef(null);
  useDismiss(open, () => setOpen(false), [whyButton, whyPanel], whyButton);   // the shared popover behaviour
  const ticker = useTicker(view, track, v.indices.rows.length);
  const ctx = status?.context || null;
  const warn = v.kite.loggedOut ? null : v.indices.warn;
  // a touch on the moving row holds it still until the finger lifts (hover and focus hold it in CSS)
  const hold = (on) => (event) => { if (event.pointerType === 'touch') setTouched(on); };
  return (
    <section className={styles.mkt} data-testid="market-panel" data-state={v.indices.state} aria-label="Market and status"
      data-warn={v.kite.loggedOut || v.indices.warn ? 'true' : undefined}>
      <div className={styles.mktFixed} data-testid="market-status">
        <span className="ui-chip" data-tone={v.session.tone} data-chip="phase" data-phase={v.session.id} title={v.session.title}>
          {v.session.text}{v.session.line ? <span className={styles.dayLine} data-testid="session-day-line"> · {v.session.line}</span> : null}</span>
        {/* fixed slots, so a word that changes length never moves its neighbours */}
        <span className={`${styles.slotKite} ui-tone`} data-chip="kite" data-tone={v.kite.tone} title={v.kite.full}>{v.kite.text}</span>
        <span className={`${styles.slotData} ui-tone`} data-chip="data" data-tone={v.data.tone} title={v.data.title}>{v.data.text}</span>
        <Link href="/system" prefetch={false} className={`ui-chip ${styles.ready}`} data-chip="ready" data-state={v.ready.state} data-tone={v.ready.tone}
          title={v.ready.title} aria-label={`${v.ready.word}: open System › Health`}>{v.ready.word}</Link>
        <Link href={OPEN_RISK_HREF} prefetch={false} className={styles.mktRisk} data-testid="market-open-risk" data-state={v.risk.state}
          data-tone={v.risk.tone} title={v.risk.title || v.risk.text}>{v.risk.text}</Link>
        <button type="button" className={`ui-plain ${styles.alertsChip}`} data-chip="alerts" data-tone={al.tone} title={al.title} onClick={onAlerts}
          aria-label={al.title}>{al.text}{al.fresh ? <span className={styles.fresh} data-testid="alerts-new-since"> · {al.fresh}</span> : null}</button>
        {warn ? <span className={styles.mktWarn} role="status" data-testid="market-warn" title={v.indices.warnTitle}>{warn}</span> : null}
        {v.kite.loggedOut ? <span className={styles.mktWarn} data-tone="crit" role="status" data-testid="kite-warn"
          title="Kite logged out: prices stop updating. Log in on System › Kite and accounts (the live PC only).">
          Log in to Kite: <Link href="/system?view=kite" prefetch={false}>System › Kite and accounts</Link></span> : null}
        {/* T-2169: the button is a plain (unpainted) touch target; the small themed "?" circle is its inner ui-q mark */}
        <button type="button" ref={whyButton} className={`ui-plain ${styles.why}`} data-control="status-why" aria-expanded={details} aria-controls="market-why"
          aria-label="What these mean (session, Kite, data, ready, open risk)" onClick={() => setOpen((x) => !x)}><span className="ui-q" aria-hidden="true">?</span></button>
      </div>
      <div ref={view} className={styles.ticker} data-testid="index-ticker" data-ticker={ticker.mode} data-paused={touched ? 'true' : undefined}
        style={ticker.seconds ? {'--ticker-s': `${ticker.seconds}s`} : undefined} onPointerDown={hold(true)} onPointerUp={hold(false)} onPointerCancel={hold(false)}
        tabIndex={ticker.mode === 'static' ? undefined : 0} aria-label={ticker.mode === 'static' ? undefined : 'Index prices (moving row; hover, focus or touch holds it)'}>
        <div ref={track} className={styles.tickerTrack}>
          <IndexRows rows={v.indices.rows} />
          {ticker.mode === 'marquee' ? <IndexRows rows={v.indices.rows} copy /> : null}
        </div>
      </div>
      {details ? (
        <div id="market-why" ref={whyPanel} className={styles.mktWhy} role="note" data-testid="market-why">
          <p><b>Session.</b> {v.session.title || v.session.text}{learn && v.session.phase ? ` ${phaseWhy(v.session.phase, ctx)}` : ''}</p>
          <p><b>Kite.</b> {v.kite.full}.{learn ? ` ${WHY.kite} ${quoteWhy(ctx?.staleSeconds ?? null)}` : ''}</p>
          <DataWhy title={v.data.title} learn={learn} />
          <p data-testid="market-why-ready"><b>Ready.</b> <Link href="/system" prefetch={false}>{v.ready.title}</Link></p>
          <p><b>Open risk.</b> <Link href={OPEN_RISK_HREF} prefetch={false}>{v.risk.title || v.risk.text}</Link></p>
          {v.indices.warnTitle ? <p><b>Prices.</b> {v.indices.warnTitle}</p> : null}
        </div>
      ) : null}
    </section>
  );
}
