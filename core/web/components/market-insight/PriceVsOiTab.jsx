'use client';
import { useEffect, useState } from 'react';
import s from './MarketInsight.module.css';
import MultiLine from './MultiLine';
import { INSIGHT_QUERIES, OPTIONS_POLL_MS, useInsight } from '@/hooks/useMarketInsight';
import { BtnGroup, DataStateBar, Panel } from './ui';
import EmptyState from '@/components/ui/EmptyState';
import { DASH, isNum, lakhs, price, strike as fmtStrike } from './lib/format';
import { dayWords } from '@/lib/ist-format';
import { indexName } from '@/lib/indices';
import { exactMoney, fixed } from '@/lib/ui-core/money.js';
import { chipTone, SYMBOLS } from './lib/labels';
import { NO_TRADES, readMark } from './lib/read-marks';
import { NOT_TRADED } from './options-model';
import { LAYOUT } from '@/lib/ui-layout.js';
import Icon from '@/components/ui/Icon';

// Original price_vs_oi.js (PRICE vs OI MATRIX): settings rail (index with ‹ ›, Live / Historical, date with ‹ ›,
// expiry, timeframe 1/3/5/15 m, strike list with ATM tag), a top bar (strike, spot, straddle, PCR, live / closed) and
// six synchronised panels: price CE vs PE, straddle + PCR, OI CE vs PE, OI change CE vs PE, CE price vs OI,
// PE price vs OI, with a shared hover card. The PCR here is the STRIKE PCR (PE OI / CE OI of the selected strike).
// The original's hover "insight" sentence (e.g. "call writing wall dominating") was a client guess about who traded;
// this page says what moved instead (OI change is not observed writing).

const C = { ce: 'var(--buy-text)', pe: 'var(--sell-text)', pcr: 'var(--hold-text)', other: 'var(--watch-text)' };

/** T-1062: the first bar at or after the pinned HH:MM (the last bar when the alert came after the data ends). */
export function pinnedIndex(times, pin) {
  if (!times.length || !/^\d{2}:\d{2}$/.test(String(pin))) return null;
  const i = times.findIndex(t => String(t).slice(0, 5) >= pin);
  return i < 0 ? times.length - 1 : i;
}

/** Plain description of one point: which leg added more OI and which premium is higher. No claim about who traded. */
export function pointReading(p) {
  if (!p || !isNum(p.ce_oi_chg) || !isNum(p.pe_oi_chg)) return 'Not enough data for this point';
  const oi = p.ce_oi_chg === p.pe_oi_chg ? 'equal OI change on both legs' : p.ce_oi_chg > p.pe_oi_chg ? 'call OI rose more than put OI' : 'put OI rose more than call OI';
  return `Since the session's first snapshot: ${oi}. Fits, not proof: OI change does not show who traded.`;
}

/** Owner 16 Nov 2026 (Option chain item 9, no inner scroll): the strikes a picker shows by default: the ones within
 *  layout.json optionCharts.strikeNear steps of ATM, and the chosen one; every strike with `all`. Order kept. Pure. */
export function nearStrikes(strikes, atm, chosen, all = false) {
  const list = Array.isArray(strikes) ? strikes : [];
  if (all) return list;
  const at = list.findIndex(x => x.strike === atm || x.is_atm);
  if (at < 0) return list.slice(0, 2 * LAYOUT.optionCharts.strikeNear + 1);
  const n = LAYOUT.optionCharts.strikeNear;
  return list.filter((x, i) => Math.abs(i - at) <= n || x.strike === chosen);
}

export function PriceVsOiView(p) {
  const { symbol, setSymbol, mode, setMode, dates, date, setDate, interval, setInterval, strike, setStrike, data, error, loading, session, now, pin = null } = p;
  const [hover, setHover] = useState(null);
  const [allStrikes, setAllStrikes] = useState(false);
  const d = data || {};
  const series = d.series || [];
  // T-4225: a chain with no trades near the price states no straddle premium (the page's one read-marks rule)
  const untraded = readMark(d)?.word === NO_TRADES;
  const times = series.map(x => x.time);
  // T-1062: the pinned alert minute is the hover point until the reader moves the pointer (first bar at or after it)
  const pinIndex = pin ? pinnedIndex(times, pin) : null;
  const shown = isNum(hover) ? hover : pinIndex;
  const col = k => series.map(x => (isNum(x[k]) ? x[k] : null));
  const k = d.strike ?? strike;
  const pt = isNum(shown) ? series[shown] : series[series.length - 1];
  const open = Boolean(session?.is_market_open);
  const step = (list, cur, dir) => { const i = list.indexOf(cur); return list[Math.max(0, Math.min(list.length - 1, i + dir))]; };
  return (
    <div className={s.split}>
      <Panel title="Settings">
        <label className={s.tiny}>Index
          <span className={s.headerGroup}>
            <select className={s.select} value={symbol} onChange={e => setSymbol(e.target.value)} aria-label="Price vs OI index">{SYMBOLS.map(x => <option key={x} value={x}>{indexName(x)}</option>)}</select>
            <button type="button" className={s.btn} onClick={() => setSymbol(step(SYMBOLS, symbol, -1))} aria-label="Previous index">‹</button>
            <button type="button" className={s.btn} onClick={() => setSymbol(step(SYMBOLS, symbol, 1))} aria-label="Next index">›</button>
          </span></label>
        <span className={s.tiny}>Select mode</span>
        <BtnGroup label="Price vs OI mode" value={mode} onChange={setMode} options={[['LIVE', open ? 'Live' : 'Live (closed)'], ['HISTORICAL', 'Historical']]} />
        {mode === 'HISTORICAL' && <label className={s.tiny}>Date
          <span className={s.headerGroup}>
            <select className={s.select} value={date || ''} onChange={e => setDate(e.target.value)} aria-label="Price vs OI date">
              {(dates.length ? dates : ['']).map(x => <option key={x} value={x}>{x ? dayWords(x) || x : 'No dates found'}</option>)}</select>
            <button type="button" className={s.btn} onClick={() => setDate(step(dates, date, 1))} aria-label="Older date">‹</button>
            <button type="button" className={s.btn} onClick={() => setDate(step(dates, date, -1))} aria-label="Newer date">›</button>
          </span></label>}
        <span className={s.tiny}>Expiry: <strong>{(d.expiry_dates || [])[0] ? dayWords(d.expiry_dates[0]) || d.expiry_dates[0] : DASH}</strong> (the recorded expiry)</span>
        <span className={s.tiny}>Timeframe</span>
        <BtnGroup label="Price vs OI timeframe" value={interval} onChange={setInterval} options={[1, 3, 5, 15].map(m => [m, `${m}m`])} />
        <span className={s.tiny}>Select strike · ATM: {fmtStrike(d.atm_strike)}</span>
        <div className={s.strikeList} data-testid="pvo-strikes">
          {(d.available_strikes || []).length ? nearStrikes(d.available_strikes, d.atm_strike, k, allStrikes).map(x => (
            <button key={x.strike} type="button" className={s.btn} aria-pressed={x.strike === k} onClick={() => setStrike(x.strike)}>
              {fmtStrike(x.strike)} {x.is_atm ? <span className="ui-chip" data-tone="act">ATM</span> : null}{x.strike === k ? <Icon name="check" size={12} /> : null}
            </button>)) : <span className={s.muted}>No strikes available</span>}
          {(d.available_strikes || []).length > nearStrikes(d.available_strikes, d.atm_strike, k, false).length
            ? <button type="button" className="ui-btn" aria-expanded={allStrikes} data-testid="pvo-strikes-all" onClick={() => setAllStrikes(x => !x)}>
              {allStrikes ? 'Show the strikes near ATM' : `Show all ${d.available_strikes.length}`}</button> : null}
        </div>
      </Panel>
      <div className={s.column}>
        <Panel title={`${fmtStrike(k)} strike matrix`} actions={<span className={s.headerGroup}>
          {pin ? <span data-testid="pvo-pinned"><span className="ui-chip" title="Opened from an alert: the cursor sits on the alert minute until you move the pointer">HISTORICAL · alert at {pin}</span></span> : null}
          <span className="ui-chip" title={untraded ? NOT_TRADED : undefined}>Straddle: {untraded ? 'Not traded' : exactMoney(d.latest?.straddle_price)}</span><span className="ui-chip" title="PE OI / CE OI of this strike">Strike PCR: {fixed(d.latest?.pcr, 3)}</span>
          <span className="ui-chip" data-tone={chipTone(open ? 'live' : 'neutral')}>{open ? '● LIVE' : 'MARKET CLOSED'}</span></span>}>
          <span className={s.small}>Spot: ≈ ₹{price(d.spot_price, 1)} · day {d.trade_date ? dayWords(d.trade_date) || d.trade_date : DASH} · {d.change_basis || ''}</span>
          <DataStateBar data={data} error={error} loading={loading} session={session} now={now} />
          {pt ? <div className={s.hud}>
            <span><Icon name="clock" size={13} /> {pt.time}</span><span>{fmtStrike(k)} matrix</span>
            <span>CE price <b>{exactMoney(pt.ce_price)}</b></span><span>PE price <b>{exactMoney(pt.pe_price)}</b></span>
            <span>Straddle premium <b>{untraded ? 'Not traded' : exactMoney(pt.straddle_price)}</b></span><span>Strike PCR <b>{fixed(pt.pcr, 3)}</b></span>
            <span>CE open interest <b>{lakhs(pt.ce_oi)} ({lakhs(pt.ce_oi_chg, { sign: true })})</b></span>
            <span>PE open interest <b>{lakhs(pt.pe_oi)} ({lakhs(pt.pe_oi_chg, { sign: true })})</b></span>
            <span className={s.muted}>{pointReading(pt)}</span>
          </div> : null}
        </Panel>
        {!series.length ? <EmptyState state="waiting" what={`recorded points for ${indexName(symbol)} ${fmtStrike(k)}`} reason={d.reason} /> : (
          <div className={s.grid6}>
            <Panel title="Price (call vs put)">
              <MultiLine times={times} hover={shown} onHover={setHover} label="Price call vs put" series={[{ name: 'ce', values: col('ce_price'), colour: C.ce }, { name: 'pe', values: col('pe_price'), colour: C.pe }, { name: 'pcr', values: col('pcr'), colour: C.pcr, axis: 'right', dashed: true }]} />
              <div className={s.legend}><span style={{ color: C.ce }}>{fmtStrike(k)} CE price</span><span style={{ color: C.pe }}>{fmtStrike(k)} PE price</span><span style={{ color: C.pcr }}>Strike PCR</span></div>
            </Panel>
            <Panel title={`${fmtStrike(k)} - straddle price + PCR`}>
              <MultiLine times={times} hover={shown} onHover={setHover} label="Straddle and PCR" series={[{ name: 'st', values: col('straddle_price'), colour: C.other }, { name: 'pcr', values: col('pcr'), colour: C.pcr, axis: 'right', dashed: true }]} />
              <div className={s.legend}><span style={{ color: C.other }}>Straddle price</span><span style={{ color: C.pcr }}>Strike PCR</span></div>
            </Panel>
            <Panel title="OI (call vs put)">
              <MultiLine times={times} hover={shown} onHover={setHover} label="OI call vs put" fmtLeft={v => lakhs(v)} series={[{ name: 'ce', values: col('ce_oi'), colour: C.ce }, { name: 'pe', values: col('pe_oi'), colour: C.pe }, { name: 'pcr', values: col('pcr'), colour: C.pcr, axis: 'right', dashed: true }]} />
              <div className={s.legend}><span style={{ color: C.ce }}>{fmtStrike(k)} CE OI</span><span style={{ color: C.pe }}>{fmtStrike(k)} PE OI</span><span style={{ color: C.pcr }}>Strike PCR</span></div>
            </Panel>
            <Panel title="OI change (call vs put)">
              <MultiLine times={times} hover={shown} onHover={setHover} label="OI change call vs put" fmtLeft={v => lakhs(v, { sign: true })} series={[{ name: 'ce', values: col('ce_oi_chg'), colour: C.ce }, { name: 'pe', values: col('pe_oi_chg'), colour: C.pe }]} />
              <div className={s.legend}><span style={{ color: C.ce }}>{fmtStrike(k)} CE OI change</span><span style={{ color: C.pe }}>{fmtStrike(k)} PE OI change</span><span>since the first snapshot</span></div>
            </Panel>
            <Panel title={`${fmtStrike(k)} CE - price vs OI`}>
              <MultiLine times={times} hover={shown} onHover={setHover} label="CE price vs OI" fmtRight={v => lakhs(v)} series={[{ name: 'p', values: col('ce_price'), colour: C.ce }, { name: 'oi', values: col('ce_oi'), colour: C.other, axis: 'right', dashed: true }]} />
              <div className={s.legend}><span style={{ color: C.ce }}>CE price</span><span style={{ color: C.other }}>CE OI (right axis)</span><span>PCR: see the top bar</span></div>
            </Panel>
            <Panel title={`${fmtStrike(k)} PE - price vs OI`}>
              <MultiLine times={times} hover={shown} onHover={setHover} label="PE price vs OI" fmtRight={v => lakhs(v)} series={[{ name: 'p', values: col('pe_price'), colour: C.pe }, { name: 'oi', values: col('pe_oi'), colour: C.other, axis: 'right', dashed: true }]} />
              <div className={s.legend}><span style={{ color: C.pe }}>PE price</span><span style={{ color: C.other }}>PE OI (right axis)</span><span>PCR: see the top bar</span></div>
            </Panel>
          </div>
        )}
      </div>
    </div>
  );
}

export default function PriceVsOiTab({ initialSymbol = 'NIFTY', session, now, link = null }) {
  const open = Boolean(session?.is_market_open);
  const [symbol, setSymbolRaw] = useState(initialSymbol);
  // T-1062: an alert link opens the alert's day (HISTORICAL) and strike, with the alert minute pinned on every chart
  const [mode, setMode] = useState(link?.date ? 'HISTORICAL' : open ? 'LIVE' : 'HISTORICAL');
  const [date, setDate] = useState(link?.date || null);
  const [interval, setIntervalMin] = useState(1);
  const [strike, setStrike] = useState(link?.strike ?? null);
  const datesQ = useInsight(INSIGHT_QUERIES.priceVsOiDates(symbol));
  const dates = datesQ.data?.dates || [];
  useEffect(() => { if (!date && dates.length) setDate(dates[0]); }, [dates, date]);
  const day = mode === 'LIVE' ? null : date;
  const q = useInsight(INSIGHT_QUERIES.priceVsOi(symbol, strike, day, interval, mode === 'LIVE' ? OPTIONS_POLL_MS : 0));   // T-4000: the page's one 15 s cadence (was 5 s, always open)
  const setSymbol = v => { setSymbolRaw(v); setStrike(null); setDate(null); };
  const pin = link && link.at && mode === 'HISTORICAL' && date === link.date ? link.at : null;
  return <PriceVsOiView {...{ symbol, setSymbol, mode, setMode, dates, date, setDate, interval, setInterval: setIntervalMin, strike, setStrike, session, now, pin }} {...q} />;
}
