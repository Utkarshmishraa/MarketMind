'use client';
import { Children, useEffect, useState } from 'react';
import s from './MarketInsight.module.css';
import { BtnGroup, DataStateBar, OiChangeState, Panel, Stat } from './ui';
import EmptyState from '@/components/ui/EmptyState';
import { DASH, enumLabel, isNum, lakhs, price, strike as fmtStrike } from './lib/format';
import { expiryDay } from './model';
import { fixed } from '@/lib/ui-core/money.js';
import { TIMELINE_PCR_WINDOW, pcrBand } from './lib/labels';
import { NOT_TRADED, NOT_TRADED_MORE, PCR_ALL_WORDS, WALLS_CAVEAT, pcrLine, untradedNearPrice } from './options-model';
import { NO_TRADES, readMark } from './lib/read-marks';
import { hmText } from '@/lib/market-calendar';
import { chainWalls } from '@/lib/option-context';
import { tradingWindow } from '@/lib/trading-window';
import { useServedSchedule } from '@/hooks/query-core';
import Icon from '@/components/ui/Icon';
import { indexName } from '@/lib/indices';

// 17 Nov live check: with no OI payload (Kite logged out, right after a restart) the share object came without its
// figures and the tile read "calls undefined % : puts undefined %". No figures = no text (the tile shows a dash).
export function oiShareText(pressure) {
  const ce = pressure?.call_writer_pressure_pct, pe = pressure?.put_writer_pressure_pct;
  return isNum(ce) && isNum(pe) ? `calls ${ce} % : puts ${pe} %` : '';
}


// Original oi_charts.js (CALL vs PUT OI ANALYTICS), per symbol of the pair: KPI strip (PCR, share of open OI, largest put /
// call OI; T-898: OI shows neither writers nor barriers, so no "writer" / "support" / "resistance" words), the intraday OI timeline over the day's trading window (TOTAL / CHANGE / NET DIFF, spot on a second axis, hover HUD) and the
// strike OI bars (Change + Total / OI Change / Total OI, ATM ±10/15/20, spot and max-pain markers, hover HUD).

const toMin = t => { const m = /^(\d{1,2}):(\d{2})/.exec(t || ''); return m ? Number(m[1]) * 60 + Number(m[2]) : null; };
const dayOf = p => String(p?.timestamp || '').slice(0, 10);
// Time-awareness G10 #4: the axis is the day's trading window from the served schedule (lib/trading-window: earliest
// continuous open to the latest close of the day's era, so the Muhurat session 14:20-15:40 has its own axis); was a fixed
// 09:15-15:40 that drew a special session in its last sixth and dropped points after 15:45. Unread schedule: the axis is
// the recorded points' own span (no clock rule here).
const GRACE_MIN = 5;   // a snapshot stamped just after the close still belongs to the day (recorder lag; display rule)

/** {start, end} minutes of the timeline axis for the points' day: the schedule's trading window, else their own span. */
export function timelineWindow(schedule, points) {
  const list = Array.isArray(points) ? points : [];
  const day = list.reduce((acc, p) => (dayOf(p) > acc ? dayOf(p) : acc), '');
  const w = day ? tradingWindow(schedule, day) : null;
  if (w) return { start: w.open, end: w.close };
  const mins = list.filter(p => dayOf(p) === day).map(p => toMin(p.time)).filter(Number.isFinite);
  return mins.length ? { start: Math.min(...mins), end: Math.max(Math.max(...mins), Math.min(...mins) + 1) } : null;
}

/** Axis labels: the window's ends and each full hour between them (an hour within 20 min of an end is left out). */
export function timelineTicks(win) {
  if (!win) return [];
  const ticks = [win.start];
  for (let h = Math.ceil(win.start / 60) * 60; h < win.end; h += 60) if (h - win.start >= 20 && win.end - h >= 20) ticks.push(h);
  ticks.push(win.end);
  return ticks;
}

/** Points of the latest recorded day inside the session window (`win`, timelineWindow), as the original filtered them,
 * for ONE expiry: the chain shown (`expiry`), else the front one. Live 23 Oct the recorder's two nearest expiries came
 * interleaved minute by minute and the line jumped between their totals (a flat block with spikes); insight_data now
 * serves one expiry. No window: every point of that day. */
export function sessionPoints(points, expiry = null, win = null) {
  const all = Array.isArray(points) ? points : [];
  const front = expiry || all.map(p => p?.expiry).filter(Boolean).sort()[0] || null;
  const list = front ? all.filter(p => !p?.expiry || p.expiry === front) : all;
  const day = list.reduce((acc, p) => (dayOf(p) > acc ? dayOf(p) : acc), '');
  if (!day) return [];
  return list.filter(p => dayOf(p) === day && toMin(p.time) !== null
    && (!win || (toMin(p.time) >= win.start && toMin(p.time) <= win.end + GRACE_MIN)));
}

/** Series for one timeline mode; null where the service sent no value (never 0). */
export function timelineSeries(points, mode) {
  if (mode === 'change') return [points.map(p => p.ce_oi_chg ?? null), points.map(p => p.pe_oi_chg ?? null)];
  if (mode === 'diff') return [points.map(p => (isNum(p.ce_oi) && isNum(p.pe_oi) ? p.ce_oi - p.pe_oi : null))];
  return [points.map(p => p.ce_oi ?? null), points.map(p => p.pe_oi ?? null)];
}

/** T-3982: what the timeline sums, from its points (market-data sums one fixed strike set for the day, so a moving
 *  nearest strike no longer moves the line); an older answer without the set summed the moving ATM ±20 window. */
export function timelineSumWords(points) {
  const p = (Array.isArray(points) ? points : []).find(x => isNum(x?.sum_low) && isNum(x?.sum_high));
  return p ? `strikes ${p.sum_low}–${p.sum_high}, fixed for the day` : 'moving ATM ±20 window';
}

/** T-898 (audit M4): the page's ONE PCR band (labels.js PCR_BAND, = the service's votes), UNCALIBRATED and uncoloured.
 * Was 1.10 / 0.85 here, 1.15 / 0.85 in the ATM table and 1.2 / 0.8 in the service. */
export const pcrTone = pcrBand;

function linePath(xs, ys, fx, fy) {
  let d = '';
  ys.forEach((y, i) => { if (isNum(y)) d += `${d && isNum(ys[i - 1]) ? 'L' : 'M'} ${fx(xs[i]).toFixed(1)} ${fy(y).toFixed(1)} `; });
  return d.trim();
}

export function OiTimeline({ points, mode, symbol, expiry = null }) {
  const [hover, setHover] = useState(null);
  const schedule = useServedSchedule();
  const win = timelineWindow(schedule, points);
  const pts = sessionPoints(points, expiry, schedule ? win : null);
  if (!pts.length || !win) return <EmptyState state="waiting" what={`intraday snapshots of the session for ${indexName(symbol)}`} />;
  const START = win.start, END = win.end, TICKS = timelineTicks(win);
  const W = 640, H = 210, L = 52, R = 52, T = 22, B = 32, cw = W - L - R, ch = H - T - B;
  const series = timelineSeries(pts, mode);
  const all = series.flat().filter(isNum);
  let lo = all.length ? Math.min(...all) : 0, hi = all.length ? Math.max(...all) : 1;
  if (lo === hi) { lo -= 100; hi += 100; }
  const spots = pts.map(p => p.spot).filter(isNum);
  let slo = spots.length ? Math.min(...spots) : 0, shi = spots.length ? Math.max(...spots) : 1;
  if (slo === shi) { slo -= 50; shi += 50; }
  const xs = pts.map(p => toMin(p.time));
  const fx = m => L + ((Math.max(START, Math.min(END, m)) - START) / (END - START)) * cw;
  const fy = v => T + ch - ((v - lo) / (hi - lo)) * ch;
  const fs = v => T + ch - ((v - slo) / (shi - slo)) * ch;
  const last = pts[pts.length - 1];
  const h = hover === null ? null : pts[hover];
  const onMove = e => {
    const rect = e.currentTarget.getBoundingClientRect();
    const target = START + Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width)) * (END - START);
    let best = 0;
    xs.forEach((m, i) => { if (Math.abs(m - target) < Math.abs(xs[best] - target)) best = i; });
    setHover(best);
  };
  const shown = h || last;
  return (
    <div>
      <div className={s.hud} aria-live="polite">
        <span><Icon name="clock" size={13} /> {shown.time}</span>
        <span>SPOT: <b>{fixed(shown.spot, 1)}</b></span>
        <span>PE OI: <b>{lakhs(shown.pe_oi)}</b></span>
        <span>CE OI: <b>{lakhs(shown.ce_oi)}</b></span>
        <span>DIFF (CE - PE): <b>{isNum(shown.ce_oi) && isNum(shown.pe_oi) ? lakhs(shown.ce_oi - shown.pe_oi, { sign: true }) : DASH}</b></span>
        <span title={TIMELINE_PCR_WINDOW}>PCR ({TIMELINE_PCR_WINDOW}): <b>{fixed(shown.pcr, 2)}</b></span>
        {!h && <span className={s.muted}>(latest point; hover the chart to inspect)</span>}
      </div>
      <div className={s.chartBox}>
        <svg viewBox={`0 0 ${W} ${H}`} className={s.chart} role="img" aria-label={`${indexName(symbol)} intraday OI timeline`}>
          {[0, 0.33, 0.66, 1].map(f => (
            <g key={f}>
              <line x1={L} x2={W - R} y1={T + f * ch} y2={T + f * ch} stroke="var(--border)" strokeDasharray="2,2" />
              <text x={L - 6} y={T + f * ch + 3} fontSize="9" fill="var(--muted)" textAnchor="end">{lakhs(hi - f * (hi - lo))}</text>
              <text x={W - R + 6} y={T + f * ch + 3} fontSize="9" fill="var(--watch-text)">{(shi - f * (shi - slo)).toFixed(0)}</text>
            </g>
          ))}
          {TICKS.map(t => (
            <g key={t}>
              <line x1={fx(t)} x2={fx(t)} y1={T} y2={H - B} stroke="var(--border)" strokeDasharray="2,2" />
              <text x={fx(t)} y={H - 10} fontSize="9" fill="var(--muted)" textAnchor={t === START ? 'start' : t === END ? 'end' : 'middle'}>{hmText(t)}</text>
            </g>
          ))}
          <path d={linePath(xs, pts.map(p => p.spot ?? null), fx, fs)} fill="none" stroke="var(--watch-text)" strokeWidth="1.6" strokeDasharray="3,3" />
          {mode === 'diff'
            ? <path d={linePath(xs, series[0], fx, fy)} fill="none" stroke="var(--hold-text)" strokeWidth="2" />
            : <>
              <path d={linePath(xs, series[1], fx, fy)} fill="none" stroke="var(--buy-text)" strokeWidth="2" />
              <path d={linePath(xs, series[0], fx, fy)} fill="none" stroke="var(--sell-text)" strokeWidth="2" />
            </>}
          <line x1={fx(toMin(last.time))} x2={fx(toMin(last.time))} y1={T} y2={H - B} stroke="var(--hold-text)" strokeDasharray="3,3" />
          <text x={fx(toMin(last.time))} y={T - 6} fontSize="9" fill="var(--hold-text)" textAnchor="middle">{last.time}</text>
          {h && <line x1={fx(toMin(h.time))} x2={fx(toMin(h.time))} y1={T} y2={H - B} stroke="var(--text)" strokeDasharray="2,2" opacity="0.6" />}
          <rect x={L} y={T} width={cw} height={ch} fill="transparent" onMouseMove={onMove} onMouseLeave={() => setHover(null)} />
        </svg>
      </div>
      <div className={s.legend}>
        {mode !== 'diff'
          ? <><span><i className={s.legendSwatch} style={{ background: 'var(--buy-text)' }} />PUT OI</span>
            <span><i className={s.legendSwatch} style={{ background: 'var(--sell-text)' }} />CALL OI</span></>
          : <span><i className={s.legendSwatch} style={{ background: 'var(--hold-text)' }} />NET DIFF (CE - PE)</span>}
        <span><i className={s.legendSwatch} style={{ background: 'var(--watch-text)' }} />SPOT PRICE (secondary axis)</span>
        {mode === 'change' && <span>Change = OI against the previous session close, summed over the recorded strikes</span>}
      </div>
    </div>
  );
}

/** Rows of strike_comparison inside ATM ± range (the original slice). */
export function visibleStrikes(rows, atm, range) {
  const list = Array.isArray(rows) ? rows : [];
  const i = list.findIndex(r => r.strike === atm);
  if (i === -1) return list.slice(0, range * 2 + 1);
  return list.slice(Math.max(0, i - range), Math.min(list.length, i + range + 1));
}

/** The bars chart's one strike column width (px of the drawn chart). */
export const STRIKE_COL_W = 34;
/**
 * UI WP-2 (spec OC11, owner review 16 Nov: on a phone the strike bars scrolled sideways, 1074 px in a 317 px box): the
 * strikes either side of the ATM that fit the chart's own width at STRIKE_COL_W each (never more than asked, at least
 * one); `width` null (not measured yet) keeps the asked range.
 */
export function fitRange(range, width) {
  if (!isNum(width) || width <= 0) return range;
  const cols = Math.floor((width - 20) / MIN_STRIKE_COL_W);
  return Math.max(1, Math.min(range, Math.floor((cols - 1) / 2)));
}

/** T-3985 (live 17 Nov 2026, 1920 px: ±15 and ±20 changed only the title, the chart stayed at ±11): every column was
 *  STRIKE_COL_W wide, so a half-width chart fitted 23 strikes. Columns now narrow to fit the asked range, down to
 *  MIN_STRIKE_COL_W (half a column: the two bars stay visible); only below that is the range cut. */
export const MIN_STRIKE_COL_W = STRIKE_COL_W / 2;
export function strikeColWidth(shownRange, width) {
  if (!isNum(width) || width <= 0) return STRIKE_COL_W;
  return Math.max(MIN_STRIKE_COL_W, Math.min(STRIKE_COL_W, Math.floor((width - 20) / (2 * shownRange + 1))));
}

/** The chart box's own width, measured whenever the box is drawn (a callback ref: the box may appear after the data). */
function useBoxWidth() {
  const [el, setEl] = useState(null);
  const [width, setWidth] = useState(null);
  useEffect(() => {
    if (!el || typeof ResizeObserver === 'undefined') return undefined;
    const ro = new ResizeObserver(() => setWidth(el.clientWidth));
    ro.observe(el);
    setWidth(el.clientWidth);
    return () => ro.disconnect();
  }, [el]);
  return [setEl, width];
}

export function StrikeOiBars({ rows, atm, spot, maxPain, mode, range, symbol }) {
  const [hover, setHover] = useState(null);
  const [box, boxWidth] = useBoxWidth();
  const shownRange = fitRange(range, boxWidth);
  const vis = visibleStrikes(rows, atm, shownRange);
  if (!vis.length) return <EmptyState state="waiting" what={`strike option data for ${indexName(symbol)}`} />;
  const val = (v) => (isNum(v) ? v : 0);
  let max = 1;
  vis.forEach(r => {
    const ct = Math.max(0, val(r.ce_oi)), pt = Math.max(0, val(r.pe_oi)), cc = val(r.ce_oi_chg), pc = val(r.pe_oi_chg);
    const peaks = mode === 'total' ? [ct, pt] : mode === 'change' ? [Math.abs(cc), Math.abs(pc)]
      : [cc < 0 ? ct + Math.abs(cc) : ct, pc < 0 ? pt + Math.abs(pc) : pt];
    max = Math.max(max, ...peaks);
  });
  const nearestSpot = isNum(spot) ? vis.reduce((b, r) => (Math.abs(r.strike - spot) < Math.abs(b.strike - spot) ? r : b), vis[0]).strike : null;
  const colW = strikeColWidth(shownRange, boxWidth), W = Math.max(Math.min(320, boxWidth || 320), vis.length * colW + 20), H = 220, base = 180, top = 26, hgt = base - top;
  const barW = (colW - 6) / 2, mid = colW / 2 - 2;
  const atmAt = vis.findIndex(r => r.strike === atm);
  const labelled = i => colW >= STRIKE_COL_W * 0.8 || (i - Math.max(0, atmAt)) % 2 === 0;   // narrow columns: every other strike named
  const segs = (tot, chg) => {
    const t = Math.max(0, val(tot)), c = val(chg);
    if (mode === 'total') return [{ k: 'solid', v: t }];
    if (mode === 'change') return [{ k: c >= 0 ? 'inc' : 'dec', v: Math.abs(c) }];
    return c >= 0 ? [{ k: 'solid', v: Math.max(0, t - c) }, { k: 'inc', v: c }] : [{ k: 'solid', v: t }, { k: 'dec', v: Math.abs(c) }];
  };
  const fill = (side, k) => {
    const colour = side === 'CE' ? 'var(--sell-text)' : 'var(--buy-text)';
    return k === 'solid' ? { fill: colour, opacity: 0.85 } : k === 'inc' ? { fill: colour, opacity: 0.4 } : { fill: 'none', stroke: colour, opacity: 0.9 };
  };
  const h = hover === null ? null : vis[hover];
  return (
    <div>
      <div className={s.hud} aria-live="polite">
        {h ? <>
          <span>STRIKE {fmtStrike(h.strike)}</span>
          <span>CALL OI: <b>{lakhs(h.ce_oi)} ({lakhs(h.ce_oi_chg, { sign: true })})</b></span>
          <span>PUT OI: <b>{lakhs(h.pe_oi)} ({lakhs(h.pe_oi_chg, { sign: true })})</b></span>
          <span>NET DIFF (PE - CE): <b>{lakhs(h.oi_difference, { sign: true })}</b></span>
          <span>● {isNum(h.oi_difference) ? (h.oi_difference >= 0 ? 'Put OI higher' : 'Call OI higher') : DASH}</span>
          {h.net_bias ? <span>Service tag: {enumLabel(h.net_bias)}</span> : null}
        </> : <span className={s.muted}>Hover a strike for its call / put OI and change</span>}
      </div>
      {shownRange < range ? <p className={s.tiny} data-testid="oi-bars-fit">ATM ± {shownRange} shown to fit this screen; wider screens show ± {range}</p> : null}
      <div className={s.chartBox} ref={box}>
        <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${indexName(symbol)} strike OI bars`}>
          {vis.map((r, i) => {
            const x = 10 + i * colW;
            let yc = base, yp = base;
            const isAtm = r.strike === atm;
            return (
              <g key={r.strike} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}>
                <title>{`Call OI ${fmtStrike(r.strike)}: ${lakhs(r.ce_oi)} (${lakhs(r.ce_oi_chg, { sign: true })}) · Put OI: ${lakhs(r.pe_oi)} (${lakhs(r.pe_oi_chg, { sign: true })})`}</title>
                <rect x={x} y={top} width={colW - 4} height={base - top} style={{ fill: isAtm ? 'color-mix(in srgb, var(--focus) 6%, transparent)' : 'transparent' }} />
                {segs(r.ce_oi, r.ce_oi_chg).map((sg, j) => { const hh = (sg.v / max) * hgt; yc -= hh; return <rect key={`c${j}`} x={x + 2} y={yc} width={barW} height={Math.max(0, hh)} {...fill('CE', sg.k)} />; })}
                {segs(r.pe_oi, r.pe_oi_chg).map((sg, j) => { const hh = (sg.v / max) * hgt; yp -= hh; return <rect key={`p${j}`} x={x + 3 + barW} y={yp} width={barW} height={Math.max(0, hh)} {...fill('PE', sg.k)} />; })}
                {labelled(i) ? <text x={x + mid} y={base + 14} fontSize="9" textAnchor="middle" fill={isAtm ? 'var(--accent)' : 'var(--muted)'}>{fmtStrike(r.strike)}</text> : null}
                {r.strike === nearestSpot && <text x={x + mid} y={top - 14} fontSize="9" textAnchor="middle" fill="var(--watch-text)">Spot {fixed(spot, 1)}</text>}
                {isNum(maxPain) && r.strike === maxPain && r.strike !== nearestSpot && <text x={x + mid} y={top - 4} fontSize="9" textAnchor="middle" fill="var(--hold-text)">Max Pain {fmtStrike(maxPain)}</text>}
              </g>
            );
          })}
        </svg>
      </div>
      <div className={s.legend}>
        <span><i className={s.legendSwatch} style={{ background: 'var(--sell-text)' }} />Call OI</span>
        <span><i className={s.legendSwatch} style={{ background: 'var(--sell-text)', opacity: 0.4 }} />Call OI increase</span>
        <span><i className={s.legendSwatch} style={{ border: '1px solid var(--sell-text)' }} />Call OI decrease</span>
        <span><i className={s.legendSwatch} style={{ background: 'var(--buy-text)' }} />Put OI</span>
        <span><i className={s.legendSwatch} style={{ background: 'var(--buy-text)', opacity: 0.4 }} />Put OI increase</span>
        <span><i className={s.legendSwatch} style={{ border: '1px solid var(--buy-text)' }} />Put OI decrease</span>
        <span>ATM: {fmtStrike(atm)}</span>
        <span>Max Pain: {fmtStrike(maxPain)}</span>
        <span>Spot: {fixed(spot, 1)}</span>
      </div>
    </div>
  );
}

function wallSub(wall) {
  if (!wall) return DASH;
  // T-3813: "1.25 Cr open · weak lead, 12.9 % more than 25200" (was "OI 1.25 Cr units · Weak (margin 12.9% to runner-up 25200)")
  const lead = String(enumLabel(wall.strength) || '').toLowerCase();
  return `${lakhs(wall.oi)} open${lead && lead !== '—' ? ` · ${lead} lead` : ''}${isNum(wall.margin) ? `, ${wall.margin} % more than ${fmtStrike(wall.runnerUp)}` : ''}`;
}

/** Owner 16 Nov 2026 (Option chain item 9): the OI charts side by side where the room allows (each capped at
 *  layout.json optionCharts.chartMaxH by the stylesheet); Expand gives one chart the full width, Half width returns it. */
export function ChartPair({ children }) {
  const [wide, setWide] = useState(null);
  return <div className={s.chartPair} data-testid="oi-chart-pair">
    {Children.toArray(children).filter(Boolean).map((child, i) => (
      <div key={i} className={s.chartCell} data-wide={wide === i ? 'true' : undefined}>
        <button type="button" className="ui-btn" aria-pressed={wide === i} data-testid="oi-chart-expand"
          onClick={() => setWide(w => (w === i ? null : i))}>{wide === i ? 'Half width' : 'Expand'}</button>
        {child}
      </div>))}
  </div>;
}

/**
 * T-4225 (live 19 Nov 2026, BANKEX: 'Most put positions at 71700 · clear lead' and 'Puts vs calls 1.14' on a chain with no
 * trades near the price; the top tiles were right): the page's one read-marks reading (lib/read-marks.js, the tiles'
 * rule: options-model untradedNearPrice) decides whether this card may state its walls and ratio. -> {untraded, walls,
 * ratio} where a figure that may not be stated is 'Not traded' with the reason, never a number.
 */
export function oiFigures(d) {
  const mark = readMark(d);
  const untraded = mark?.word === NO_TRADES || untradedNearPrice(d);
  return { untraded, mark, said: NOT_TRADED };
}

export function OiSymbolBlock({ symbol, data, error, loading, session, now }) {
  const [mode, setMode] = useState('total');
  const [smode, setSmode] = useState('composite');
  const [range, setRange] = useState(15);
  const d = data || {};
  const walls = chainWalls(d);   // T-2507 audit M9: the one walls reader
  const pressure = d.pressure || null;
  const pt = pcrTone(d.pcr);
  const { untraded, said } = oiFigures(d);
  const sameWall = Boolean(walls.put && walls.call && walls.put.strike === walls.call.strike);   // T-4229: said once
  return (
    <div className={s.column}>
      <div className={s.colHead}>
        <span className={s.colTitle}><Icon name="bolt" size={13} /> {indexName(symbol)}</span>
        <span className={`${s.mono} ${s.small}`}>Price {price(d.spot_price, 1)}{d.expiry ? ` · expiry ${expiryDay(d.expiry)}` : ''}</span>
      </div>
      <DataStateBar data={data} error={error} loading={loading} session={session} now={now}
        extra={<OiChangeState status={d.oi_change_status} session={session} />} />
      <div className={s.stats}>
        {/* T-3813 (owner 17 Nov 2026: the top tiles said "positions", these said "OI", "PCR", "ATM ±20" for the same
            figures): the page's one vocabulary (options-model: Puts vs calls over all recorded strikes, Most put / call
            positions at); the terms are explained once, in the page's glossary */}
        <Stat label={`Puts vs calls · ${PCR_ALL_WORDS}`} value={untraded ? 'Not traded' : fixed(d.pcr, 2)} tone={untraded ? undefined : pt.tone}
          sub={untraded ? said : pcrLine(d.pcr, d.pcr_atm_5) || DASH} />
        <Stat label="Share of open positions" value={untraded ? 'Not traded' : oiShareText(pressure) || DASH}
          sub={untraded ? said : oiShareText(pressure) ? `over ${PCR_ALL_WORDS}` : 'Not reported'} />
        {sameWall && !untraded
          ? <Stat label="Most put and call positions at" value={fmtStrike(walls.put.strike)} sub="the same strike has the most of both" />
          : <>
            <Stat label="Most put positions at" value={untraded ? 'Not traded' : walls.put ? fmtStrike(walls.put.strike) : DASH} sub={untraded ? said : wallSub(walls.put)} />
            <Stat label="Most call positions at" value={untraded ? 'Not traded' : walls.call ? fmtStrike(walls.call.strike) : DASH} sub={untraded ? said : wallSub(walls.call)} />
          </>}
      </div>
      {untraded ? <p className={s.caveat}>{NOT_TRADED_MORE}</p> : walls.put || walls.call ? <p className={s.caveat}>{WALLS_CAVEAT}</p> : null}
      <ChartPair>
      <Panel title={`${indexName(symbol)} intraday OI timeline (${timelineSumWords(d.timeline)})`}
        actions={<BtnGroup label="Timeline mode" value={mode} onChange={setMode} options={[['total', 'Total'], ['change', 'Change'], ['diff', 'Net diff']]} />}>
        {d.timeline_status ? <p className={s.watch}>{d.timeline_status}</p> : null}
        <OiTimeline points={d.timeline} mode={mode} symbol={symbol} expiry={d.expiry || null} />
      </Panel>
      <Panel title={`${indexName(symbol)} strike OI (ATM ±${range} strikes)`}
        actions={<div className={s.headerGroup}>
          <BtnGroup label="Strike chart mode" value={smode} onChange={setSmode}
            options={[['composite', 'Change + Total', 'Change stacked on total OI'], ['change', 'OI Change'], ['total', 'Total OI']]} />
          <BtnGroup label="Strike range" value={range} onChange={setRange} options={[[10, '±10'], [15, '±15'], [20, '±20']]} />
        </div>}>
        <StrikeOiBars rows={d.strike_comparison} atm={d.atm_strike} spot={d.spot_price} maxPain={d.max_pain} mode={smode} range={range} symbol={symbol} />
        <p className={s.caveat}>OI in units (contracts × lot size), as Kite reports it. Max pain: no evidence it pulls price.</p>
      </Panel>
      </ChartPair>
    </div>
  );
}

export default function OiAnalyticsTab({ symbols, oi, session, now }) {
  return (
    <div className={s.dual}>
      {symbols.map((sym, i) => <OiSymbolBlock key={sym} symbol={sym} {...(oi[i] || {})} session={session} now={now} />)}
    </div>
  );
}
