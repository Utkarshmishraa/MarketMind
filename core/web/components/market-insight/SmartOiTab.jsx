'use client';
import { useContext, useEffect, useState } from 'react';
import s from './MarketInsight.module.css';
import MultiLine from './MultiLine';
import { INSIGHT_QUERIES, useInsight } from '@/hooks/useMarketInsight';
import { DataStateBar, Panel, BtnGroup, PageSpotContext, pageSpotOf } from './ui';
import EmptyState from '@/components/ui/EmptyState';
import { DASH, isNum, price } from './lib/format';
import { fixed } from '@/lib/ui-core/money.js';
import { SYMBOLS } from './lib/labels';
import { expiryDay } from './model';
import Icon from '@/components/ui/Icon';
import { indexName } from '@/lib/indices';

// Original smart_oi_view.js (SMART OI TRENDS): index, expiry, 1/3/5/15 m, Live / Historical with a date, strike range
// All / ±10 / ±5 with the strike-bounds label, spot chip, refresh; the main pane (index OHLC candles, Smart OI flow
// bars, option volume), the day OI-change pane (Put / Call / PE-CE toggles with value pills) and the PCR pane
// (OI PCR / volume PCR toggles with pills, neutral 1.00 guide); a synchronised footer names the selected candle.

export function MainPane({ candles, hover, onHover }) {
  const n = candles.length;
  const W = 640, H = 380, L = 45, R = 65, T = 15, B = 25, cw = W - L - R;
  const topH = (H - T - B) * 0.6, dH = (H - T - B) * 0.25, vH = (H - T - B) * 0.15;
  const dTop = T + topH + 8, vTop = dTop + dH + 8;
  const hi = Math.max(...candles.map(c => c.high)), lo = Math.min(...candles.map(c => c.low));
  const span = hi - lo || 40;
  const fy = v => T + topH - ((v - (lo - span * 0.04)) / (span * 1.08)) * topH;
  const step = cw / Math.max(1, n - 1), bw = Math.max(3, Math.min(18, step * 0.7));
  const fx = i => L + (n === 1 ? cw / 2 : i * step);
  const deltas = candles.map(c => (isNum(c.smart_oi) ? c.smart_oi : 0));
  const maxD = Math.max(1, ...deltas.map(Math.abs));
  const vols = candles.map(c => (isNum(c.volume) ? c.volume : 0));
  const maxV = Math.max(1, ...vols);
  const zeroY = dTop + dH / 2;
  const move = e => { const r = e.currentTarget.getBoundingClientRect(); onHover(Math.round(Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)) * (n - 1))); };
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className={s.chart} role="img" aria-label="Candles, Smart OI flow and volume">
      {[0, 0.5, 1].map(f => <text key={f} x={W - R + 4} y={T + f * topH + 3} fontSize="9" fill="var(--muted)">{(hi - f * span).toFixed(0)}</text>)}
      {candles.map((c, i) => {
        const up = c.close >= c.open, col = up ? 'var(--buy-text)' : 'var(--sell-text)';
        return <g key={i}>
          <line x1={fx(i)} x2={fx(i)} y1={fy(c.high)} y2={fy(c.low)} stroke={col} />
          <rect x={fx(i) - bw / 2} y={Math.min(fy(c.open), fy(c.close))} width={bw} height={Math.max(2, Math.abs(fy(c.close) - fy(c.open)))} fill={col} />
          <rect x={fx(i) - bw / 2} y={deltas[i] >= 0 ? zeroY - (Math.abs(deltas[i]) / maxD) * (dH / 2 - 4) : zeroY} width={bw}
            height={(Math.abs(deltas[i]) / maxD) * (dH / 2 - 4)} fill={deltas[i] >= 0 ? 'var(--buy-text)' : 'var(--sell-text)'} opacity="0.8" />
          {isNum(c.volume) && <rect x={fx(i) - bw / 2} y={vTop + vH - (vols[i] / maxV) * vH} width={bw} height={(vols[i] / maxV) * vH} fill="var(--muted)" opacity="0.5" />}
        </g>;
      })}
      <line x1={L} x2={W - R} y1={zeroY} y2={zeroY} stroke="var(--border-strong)" />
      <text x={W - R + 4} y={zeroY + 3} fontSize="9" fill="var(--muted)">Smart OI</text>
      <text x={W - R + 4} y={vTop + vH} fontSize="9" fill="var(--muted)">Volume</text>
      {isNum(hover) && <line x1={fx(hover)} x2={fx(hover)} y1={T} y2={H - B} stroke="var(--text)" strokeDasharray="2,2" opacity="0.6" />}
      <rect x={L} y={T} width={cw} height={H - T - B} fill="transparent" onMouseMove={move} onMouseLeave={() => onHover(null)} />
    </svg>
  );
}

export function SmartOiView(p) {
  const pageSpot = useContext(PageSpotContext);   // T-4191: the page's one spot
  const { symbol, setSymbol, interval, setInterval, mode, setMode, dates, date, setDate, range, setRange, data, error, loading, reload, session, now } = p;
  const [hover, setHover] = useState(null);
  const [show, setShow] = useState({ put: true, call: true, diff: true, oiPcr: true, volPcr: true });
  const d = data || {};
  const candles = (d.candles || []).filter(c => [c.open, c.high, c.low, c.close].every(isNum));
  const oiT = d.oi_trend || [], pcrT = d.pcr_trend || [];
  const n = candles.length;
  const idx = isNum(hover) ? hover : n - 1;
  const c = candles[idx], oi = oiT[idx] || {}, pc = pcrT[idx] || {};
  const times = candles.map(x => x.time);
  const toggle = k => setShow(v => ({ ...v, [k]: !v[k] }));
  const T = (k, text, value) => <button type="button" className={s.btn} aria-pressed={show[k]} onClick={() => toggle(k)}>{text} <span className="ui-chip">{value}</span></button>;
  return (
    <div className={s.column}>
      <Panel title="Smart OI trends" actions={<span className={s.headerGroup}><span className="ui-chip">{indexName(symbol)} spot {price(pageSpotOf(pageSpot, symbol, d.current_spot), 1)}</span>
        <button type="button" className={s.btn} onClick={reload}><Icon name="refresh" size={13} /> Refresh</button></span>}>
        <div className={s.headerGroup}>
          <select className={s.select} aria-label="Smart OI index" value={symbol} onChange={e => setSymbol(e.target.value)}>{SYMBOLS.map(x => <option key={x} value={x}>{indexName(x)}</option>)}</select>
          <span className={s.tiny}>Expiry: <strong>{expiryDay((d.expiries || [])[0])}</strong></span>
          <BtnGroup label="Smart OI interval" value={interval} onChange={setInterval} options={[1, 3, 5, 15].map(m => [m, `${m}m`])} />
          <BtnGroup label="Smart OI mode" value={mode} onChange={setMode} options={[['LIVE', 'Live'], ['HISTORICAL', 'Historical']]} />
          {mode === 'HISTORICAL' && <select className={s.select} aria-label="Smart OI date" value={date || ''} onChange={e => setDate(e.target.value)}>
            {(dates.length ? dates : ['']).map(x => <option key={x} value={x}>{x || 'No dates found'}</option>)}</select>}
          <span className={s.tiny}>Range:</span>
          <BtnGroup label="Smart OI strike range" value={range} onChange={setRange} options={[['ALL', 'All'], ['10', '±10'], ['5', '±5']]} />
          <span className="ui-chip">{d.strike_bounds?.label || 'strike bounds n/a'}</span>
        </div>
        <DataStateBar data={data} error={error} loading={loading} session={session} now={now} />
        <p className={s.caveat}>Smart OI per candle = change in (sum PE OI - sum CE OI) over the candle, in units. Index candles come from recorded minute snapshots of the index level. Volume = {d.volume_basis || 'option contracts traded in the candle'}. OI change {d.change_basis || 'since the first snapshot of the session'}.</p>
      </Panel>
      {!n ? <EmptyState state="waiting" what={`intraday candles for ${indexName(symbol)}`} reason={d.reason} /> : <>
        <div className={s.dual}>
          <Panel title={`${indexName(symbol)} OHLC · Smart OI flow · Volume`}>
            <div className={s.hud}>
              <span>O: <b>{fixed(c?.open, 1)}</b> H: <b>{fixed(c?.high, 1)}</b> L: <b>{fixed(c?.low, 1)}</b> C: <b>{fixed(c?.close, 1)}</b></span>
              <span>Smart OI: <b>{isNum(c?.smart_oi) ? `${c.smart_oi > 0 ? '+' : ''}${c.smart_oi.toLocaleString('en-IN')}` : DASH}</b></span>
              <span>Volume: <b>{isNum(c?.volume) ? c.volume.toLocaleString('en-IN') : DASH}</b></span>
            </div>
            <MainPane candles={candles} hover={hover} onHover={setHover} />
          </Panel>
          <div className={s.column}>
            <Panel title="Cumulative OI change (day)">
              <div className={s.headerGroup}>
                {T('put', 'Put OI (chg day)', `${fixed(oi.put_oi_chg, 2)} Cr`)}
                {T('call', 'Call OI (chg day)', `${fixed(oi.call_oi_chg, 2)} Cr`)}
                {T('diff', 'PE-CE (chg day)', `${fixed(oi.pe_minus_ce, 2)} Cr`)}
              </div>
              <MultiLine times={times} hover={hover} onHover={setHover} label="Cumulative OI change" fmtLeft={v => `${v.toFixed(2)}Cr`}
                series={[show.put && { name: 'put', values: oiT.map(x => x.put_oi_chg ?? null), colour: 'var(--buy-text)' },
                  show.call && { name: 'call', values: oiT.map(x => x.call_oi_chg ?? null), colour: 'var(--sell-text)' },
                  show.diff && { name: 'diff', values: oiT.map(x => x.pe_minus_ce ?? null), colour: 'var(--hold-text)', dashed: true }].filter(Boolean)} />
            </Panel>
            <Panel title="PCR (OI & volume)" actions={<span className={s.tiny}>Neutral: 1.00</span>}>
              <div className={s.headerGroup}>
                {T('oiPcr', 'OI PCR', fixed(pc.oi_pcr, 3))}
                {T('volPcr', 'Vol PCR (total)', fixed(pc.vol_pcr, 3))}
                <span className={s.tiny}>Window: {d.range_mode === 'ALL' || !d.range_mode ? 'recorded ATM ±20 window' : `ATM ±${d.range_mode} strikes`}{d.strike_bounds?.label ? ` (${d.strike_bounds.label})` : ''}</span>
              </div>
              <MultiLine times={times} hover={hover} onHover={setHover} label="PCR trend" fmtLeft={v => v.toFixed(2)}
                series={[show.oiPcr && { name: 'oi', values: pcrT.map(x => x.oi_pcr ?? null), colour: 'var(--accent)' },
                  show.volPcr && { name: 'vol', values: pcrT.map(x => x.vol_pcr ?? null), colour: 'var(--watch-text)' },
                  { name: 'neutral', values: pcrT.map(() => 1), colour: 'var(--border-strong)', dashed: true }].filter(Boolean)} />
            </Panel>
          </div>
        </div>
        <div className={`${s.notice}`}>Selected candle: {d.trade_date || DASH} ● {c?.time || DASH} IST (Index: {idx + 1}/{n}) — hover any chart to inspect the synchronised panes</div>
      </>}
    </div>
  );
}

export default function SmartOiTab({ session, now, initialSymbol = 'NIFTY' }) {
  const [symbol, setSymbolRaw] = useState(initialSymbol);
  const [interval, setIntervalMin] = useState(5);
  // time-awareness G10: LIVE only while Insight's session says the market is open; closed (night, weekend, holiday) opens
  // the last recorded day (HISTORICAL), as Price vs OI does. Unknown session stays LIVE; a pick by the trader wins.
  const [picked, setMode] = useState(null);
  const mode = picked || (session?.is_market_open === false ? 'HISTORICAL' : 'LIVE');
  const [date, setDate] = useState(null);
  const [range, setRange] = useState('ALL');
  const datesQ = useInsight(INSIGHT_QUERIES.smartOiDates(symbol));
  const dates = datesQ.data?.dates || [];
  useEffect(() => { if (mode === 'HISTORICAL' && !date && dates.length) setDate(dates[0]); }, [mode, dates, date]);
  const day = mode === 'LIVE' ? null : date;
  const q = useInsight(INSIGHT_QUERIES.smartOiTrend(symbol, interval, day, range, mode === 'LIVE' ? 10000 : 0));
  const setSymbol = v => { setSymbolRaw(v); setDate(null); };
  return <SmartOiView {...{ symbol, setSymbol, interval, setInterval: setIntervalMin, mode, setMode, dates, date, setDate, range, setRange, session, now }} {...q} />;
}
