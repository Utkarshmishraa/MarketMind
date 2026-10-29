'use client';
// T-1399 (owner 22 Oct ~20:15 "I should be able to see indices prices always on screens ... centralised common details to
// one place so it's visible all the time like alerts"); T-2116 (owner 29 Oct): the Market & status STRIP, one thin row
// directly under the header on every page and width (it left the right rail, which is alerts only now). Left, fixed: the
// session + time left, the system pill, SHADOW · Kite · data age, the open-risk line (never a P&L figure; click -> Trades)
// and at most one warning. Right: NIFTY 50, BANK NIFTY, FIN NIFTY, MIDCAP and India VIX (last, change %, direction cue,
// age) from the shell's ONE /api/market/indices poll: a static row when it fits, else it moves by itself (paused on hover,
// focus or touch; still with prefers-reduced-motion, where the user scrolls it): lib/ui-core/ticker.js. On a phone the
// fixed part keeps the session and Kite; "?" opens the full words of every part (mode, Kite, stream, data, risk, system).
import Link from 'next/link';
import {useEffect, useLayoutEffect, useRef, useState} from 'react';
import {useDismiss} from '../ui/Popover';
import {marketPanelView} from './market-panel';
import LiveValue from '../dashboard/LiveValue';
import {systemHealthLine, systemPillText} from './system-health';
import {WHY, phaseWhy, quoteWhy} from './teaching';
import {tickerMode, tickerSeconds} from '@/lib/ui-core/ticker.js';
import {LAYOUT} from '@/lib/ui-layout';
import styles from './Shell.module.css';

const HEALTH_TONE = {ok: 'ok', action: 'act', critical: 'crit', info: 'info'};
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

export default function MarketPanel({status, now, risk, learn = false}) {
  const v = marketPanelView(status, now, risk);
  const [open, setOpen] = useState(false);
  const [touched, setTouched] = useState(false);
  const sys = systemHealthLine(status, now);
  const details = open || learn;
  const whyButton = useRef(null), whyPanel = useRef(null), view = useRef(null), track = useRef(null);
  useDismiss(open, () => setOpen(false), [whyButton, whyPanel], whyButton);   // the shared popover behaviour
  const ticker = useTicker(view, track, v.indices.rows.length);
  const ctx = status?.context || null;
  const warn = v.status.kite.loggedOut ? null : v.indices.warn;
  // a touch on the moving row holds it still until the finger lifts (hover and focus hold it in CSS)
  const hold = (on) => (event) => { if (event.pointerType === 'touch') setTouched(on); };
  return (
    <section className={styles.mkt} data-testid="market-panel" data-state={v.indices.state} aria-label="Market and status"
      data-warn={v.status.kite.loggedOut || v.indices.warn ? 'true' : undefined}>
      <div className={styles.mktFixed} data-testid="market-status">
        <span className="ui-chip" data-tone={v.session.tone} data-chip="phase" data-phase={v.session.id} title={v.session.title}>{v.session.text}</span>
        {/* the platform health, always visible (the old footer's System pill, owner 23 Oct: no feature removed); opens System */}
        <Link href="/system" prefetch={false} className={`ui-chip ${styles.sys}`} data-chip="system" data-tone={HEALTH_TONE[sys.tone] || 'info'}
          data-short={sys.short} title={sys.text} aria-label={`${sys.text}: open System`}>
          {/* T-1616: a new mark is a new text node (key), so "…" -> "OK" re-centred in the fixed pill is not a layout shift */}
          <span key={systemPillText(sys.short)}>{systemPillText(sys.short)}</span></Link>
        {/* fixed slots, so a word that changes length (Kite …, Kite OK; Data 2 s, Data 12 s) never moves its neighbours */}
        <span className={styles.slotMode} data-chip="mode" title={v.status.mode.full}>{v.status.mode.text}</span>
        <span className={`${styles.slotKite} ui-tone`} data-chip="kite" data-tone={v.status.kite.tone} data-long={v.status.kite.long ? 'true' : undefined} title={v.status.kite.full}>{v.status.kite.text}</span>
        <span className={`${styles.slotData} ui-tone`} data-chip="data" data-tone={v.status.data.tone} title={v.status.data.full}>{v.status.data.text}</span>
        <Link href="/personal-trades" prefetch={false} className={styles.mktRisk} data-testid="market-open-risk" data-state={v.risk.state}
          data-tone={v.risk.tone} title={v.risk.title || v.risk.text}>{v.risk.text}</Link>
        {warn ? <span className={styles.mktWarn} role="status" data-testid="market-warn" title={v.indices.warnTitle}>{warn}</span> : null}
        {v.status.kite.loggedOut ? <span className={styles.mktWarn} data-tone="crit" role="status" data-testid="kite-warn"
          title="Kite logged out: prices stop updating. Log in on System › Kite (the live PC only).">
          Log in to Kite: <Link href="/system?view=settings" prefetch={false}>System › Kite</Link></span> : null}
        {/* T-2169: the button is a plain (unpainted) touch target; the small themed "?" circle is its inner ui-q mark. The
            ui-q class on the <button> itself kept the browser's white button face, grown to the touch size: a big white disc */}
        <button type="button" ref={whyButton} className={`ui-plain ${styles.why}`} data-control="status-why" aria-expanded={details} aria-controls="market-why"
          aria-label="What these mean (mode, Kite, data, stream, risk, system)" onClick={() => setOpen((x) => !x)}><span className="ui-q" aria-hidden="true">?</span></button>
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
          <p><b>Mode.</b> {v.status.mode.full}. {WHY.mode}</p>
          <p><b>Kite.</b> {v.status.kite.full}. {learn ? `${WHY.kite} ${quoteWhy(ctx?.staleSeconds ?? null)}` : ''}</p>
          <p data-chip="ws"><b>Kite stream.</b> {v.status.ws.title}</p>
          <p><b>Data.</b> {v.status.data.full || 'Market data from Kite.'}{learn ? ` ${WHY.data}` : ''}</p>
          <p><b>Open risk.</b> <Link href="/personal-trades" prefetch={false}>{v.risk.text}</Link></p>
          {v.indices.warnTitle ? <p><b>Prices.</b> {v.indices.warnTitle}</p> : null}
          <p data-testid="market-why-system"><b>System.</b> <Link href="/system" prefetch={false}>{sys.text}</Link></p>
        </div>
      ) : null}
    </section>
  );
}
