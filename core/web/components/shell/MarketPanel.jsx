'use client';
// T-1399 (owner 22 Oct ~20:15 "I should be able to see indices prices always on screens"); T-2116 (owner 29 Oct): the
// Market strip, one thin row directly under the header on every page and width: NIFTY 50, BANK NIFTY, FIN NIFTY, MIDCAP
// and India VIX (last, change %, direction cue; one shared age for the row, T-2580; the close when the market is closed)
// from the shell's ONE /api/market/indices poll: a static row when it fits, else it moves by itself
// (lib/ui-core/ticker.js), and at most one prices warning. Owner 4 Nov 2026: the status chips (session, Kite, data,
// ready, open risk) left this strip for the header, next to the clock (StatusChips.jsx); the alert count is the bell.
// T-2764 (owner 4 Nov): GIFT NIFTY (price, change since the NSE close) follows India VIX, with market-data's implied-open
// line labelled RESEARCH; every item keeps its full words and the row wraps to another line where they do not fit.
import {useEffect, useLayoutEffect, useRef, useState} from 'react';
import {marketPanelView} from './market-panel';
import LiveValue from '../dashboard/LiveValue';
import {tickerMode, tickerSeconds} from '@/lib/ui-core/ticker.js';
import {LAYOUT} from '@/lib/ui-layout';
import styles from './Shell.module.css';

const REDUCED = '(prefers-reduced-motion: reduce)';
// measured before the browser paints (no frame with the wrong mode); the server render has no layout
const useMeasureEffect = typeof window === 'undefined' ? useEffect : useLayoutEffect;

/** The index rows and their ONE shared data age (T-2580; each index's own age is its title, a stale one that lags
 *  the others shows its own); `copy` = the moving loop's second copy (hidden from screen readers, no data-index). */
function IndexRows({rows, age, implied = null, copy = false}) {
  return (
    <table className={styles.mktTable} data-testid={copy ? undefined : 'market-indices'} aria-label={copy ? undefined : 'Index prices'}
      aria-hidden={copy ? 'true' : undefined} data-copy={copy ? 'true' : undefined}>
      <tbody>
        {rows.map((r) => (
          <tr key={r.name} data-index={copy ? undefined : r.name} data-age-state={r.ageState} title={[r.name, r.title].filter(Boolean).join(' · ')}>
            {/* T-2580: the short plain name (layout.json ticker.shortNames); the full name is the title and the accessible name */}
            <th scope="row" aria-label={r.name}>{r.short || r.name}</th>
            {/* a new price cues up / down for 400 ms (T-584); T-1616: each value in a .cell span (no shift when it gains a digit) */}
            <LiveValue as="td" className={styles.num} value={r.lastValue}><span className={styles.cell}>{r.last}</span></LiveValue>
            <td className={`${styles.num} ui-tone`} data-tone={r.tone}><span className={styles.cell}>{r.change}</span></td>
            {r.marked ? <td className={styles.age} data-age-tone={r.ageTone} data-marked="true" title={r.ageTitle || undefined}><span className={styles.cell}>{r.age}</span></td> : null}
          </tr>
        ))}
        <tr data-testid={copy ? undefined : 'market-age'} data-age-state={age.state} title={age.title}>
          <td className={styles.age} data-age-tone={age.tone}><span className={styles.cell}>{age.text}</span></td>
        </tr>
        {/* T-2764: GIFT NIFTY's implied open (market-data's one estimate), labelled RESEARCH until proven; advisory only */}
        {implied ? (
          <tr data-testid={copy ? undefined : 'gift-implied'} data-strip-item="gift-implied" title={implied.title}>
            <td className={styles.implied}>{implied.text} <span className="ui-chip" data-tone="info" data-label={implied.label}>{implied.label}</span></td>
          </tr>
        ) : null}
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

export default function MarketPanel({status, now, risk}) {
  const v = marketPanelView(status, now, risk);
  const [touched, setTouched] = useState(false);
  const view = useRef(null), track = useRef(null);
  const ticker = useTicker(view, track, v.indices.rows.length);
  const warn = v.kite.loggedOut ? null : v.indices.warn;
  // a touch on the moving row holds it still until the finger lifts (hover and focus hold it in CSS)
  const hold = (on) => (event) => { if (event.pointerType === 'touch') setTouched(on); };
  return (
    <section className={styles.mkt} data-testid="market-panel" data-state={v.indices.state} aria-label="Market prices"
      data-warn={v.kite.loggedOut || v.indices.warn ? 'true' : undefined}>
      {warn ? <span className={styles.mktWarn} role="status" data-testid="market-warn" title={v.indices.warnTitle}>{warn}</span> : null}
      <div ref={view} className={styles.ticker} data-testid="index-ticker" data-ticker={ticker.mode} data-paused={touched ? 'true' : undefined}
        style={ticker.seconds ? {'--ticker-s': `${ticker.seconds}s`} : undefined} onPointerDown={hold(true)} onPointerUp={hold(false)} onPointerCancel={hold(false)}
        tabIndex={ticker.mode === 'static' ? undefined : 0} aria-label={ticker.mode === 'static' ? undefined : 'Index prices (moving row; hover, focus or touch holds it)'}>
        <div ref={track} className={styles.tickerTrack}>
          <IndexRows rows={v.indices.rows} age={v.indices.age} implied={v.indices.implied} />
          {ticker.mode === 'marquee' ? <IndexRows rows={v.indices.rows} age={v.indices.age} implied={v.indices.implied} copy /> : null}
        </div>
      </div>
    </section>
  );
}
