// Part 9 (owner 4 Nov 2026: "alerts open their chart"; completes T-1055 / T-1062 / T-1261): THE one link from an alert or
// an idea's moment to the Charts page, and its reader. Every alert surface (a Desk case, Review › Alert history, Review ›
// Today, Backtest's Replay a day and family examples) builds its link here, and the Charts page reads it here, so the
// symbol, the contract (Kite symbol, exchange, strike, CE/PE, expiry), the timeframe, the signal day and the alert time
// survive the trip. The chart opens the contract (paired with its underlying) when there is one, on the alert's
// timeframe, centred on the alert time with an ALERT mark; the idea's levels are drawn only when they are prices of the
// opened chart. Pure ES module; its one import is the index list (lib/indices.js, T-3660). Replay context only: a link never
// makes a live idea.

import {INDEX_LIST} from './indices.js';

const SYMBOL = /^[A-Z0-9&_.-]{1,30}$/;
// T-3660: every recorded index from the one list; its BSE ones (SENSEX, BANKEX, SENSEX50) trade on BFO
const INDEX_ROOTS = new Set(INDEX_LIST.map(i => i.symbol));
const BSE_ROOTS = new Set(INDEX_LIST.filter(i => i.exchange === 'BSE').map(i => i.symbol));
/** The chart timeframes a link may carry (lib/chart-history TIMEFRAMES ids); anything else opens on 5 minutes. */
export const LINK_TIMEFRAMES = Object.freeze(['minute', '5minute', '15minute', '60minute', 'day']);
export const DEFAULT_TIMEFRAME = '5minute';
const IST_MS = 19800000;
const num = v => (v === null || v === undefined || v === '' || !Number.isFinite(Number(v)) ? null : Number(v));
const word = (v, n = 40) => (v === null || v === undefined ? '' : String(v).trim().slice(0, n));
/** An idea's timeframe in Kite's words ('5m', '5min', 5, '5minute' -> '5minute'); null when not one the chart draws. */
export function linkTimeframe(tf) {
  const t = word(tf).toLowerCase();
  if (LINK_TIMEFRAMES.includes(t)) return t;
  const m = /^(\d+)\s*(m|min|mins|minute|minutes)?$/.exec(t);
  if (m) { const id = m[1] === '1' ? 'minute' : `${m[1]}minute`; return LINK_TIMEFRAMES.includes(id) ? id : null; }
  if (t === '1h' || t === '60m' || t === 'hour') return '60minute';
  if (t === '1d' || t === 'daily') return 'day';
  return null;
}

/**
 * The Charts link of one alert / idea moment, or null when it has no symbol or no readable time.
 * a = {symbol (the underlying, e.g. NIFTY or RELIANCE), contract (the Kite tradingsymbol of an option or future),
 *      exchange, strike, optionType ('CE' | 'PE'), expiry ('YYYY-MM-DD'), timeframe, at (the alert time, ISO),
 *      what (what happened: 'alert', 'entry', ...), entry, stop, t1, t2 (levels in the opened chart's prices)}
 */
export function alertChartHref(a) {
  const symbol = word(a?.symbol).toUpperCase();
  const t = Date.parse(String(a?.at || '').replace(' ', 'T'));
  if (!SYMBOL.test(symbol) || !Number.isFinite(t)) return null;
  const contract = word(a?.contract).toUpperCase();
  const option = SYMBOL.test(contract) && contract !== symbol;
  const q = new URLSearchParams({symbol, kind: INDEX_ROOTS.has(symbol) ? 'index' : 'stock'});
  if (option) {
    q.set('contract', contract);
    q.set('exchange', word(a?.exchange, 8).toUpperCase() || (BSE_ROOTS.has(symbol) ? 'BFO' : 'NFO'));
    if (num(a?.strike) !== null) q.set('strike', String(num(a.strike)));
    if (/^(CE|PE)$/i.test(word(a?.optionType))) q.set('type', word(a.optionType).toUpperCase());
    const exp = /^\d{4}-\d{2}-\d{2}/.exec(word(a?.expiry));
    if (exp) q.set('expiry', exp[0]);
  }
  q.set('tf', linkTimeframe(a?.timeframe) || DEFAULT_TIMEFRAME);
  q.set('date', new Date(t + IST_MS).toISOString().slice(0, 10));   // the signal day (IST)
  q.set('at', new Date(t).toISOString());
  q.set('replay', word(a?.what) || 'alert');
  for (const k of ['entry', 'stop', 't1', 't2']) if (num(a?.[k]) !== null) q.set(k, String(num(a[k])));
  return `/charts?${q.toString()}`;
}

/** The link's fields, or null when it is not an alert link (a bad symbol or time: the chart opens as usual). `at` is in
 *  epoch seconds. `chartSymbol` is what the chart opens: the contract when there is one, else the symbol. */
export function parseAlertChartLink(search) {
  const q = new URLSearchParams(search || '');
  const symbol = String(q.get('symbol') || '').toUpperCase();
  const at = Date.parse(q.get('at') || '');
  if (!SYMBOL.test(symbol) || !Number.isFinite(at)) return null;
  const contract = String(q.get('contract') || '').toUpperCase();
  const hasContract = SYMBOL.test(contract) && contract !== symbol;
  const exchange = String(q.get('exchange') || '').toUpperCase();
  const type = String(q.get('type') || '').toUpperCase();
  return {symbol, kind: q.get('kind') === 'index' ? 'index' : 'stock', at: Math.floor(at / 1000), what: String(q.get('replay') || 'alert').slice(0, 40),
    contract: hasContract ? contract : null, exchange: hasContract && ['NFO', 'BFO', 'BSE', 'NSE'].includes(exchange) ? exchange : null,
    strike: hasContract ? num(q.get('strike')) : null, optionType: hasContract && (type === 'CE' || type === 'PE') ? type : null,
    expiry: hasContract && /^\d{4}-\d{2}-\d{2}$/.test(q.get('expiry') || '') ? q.get('expiry') : null,
    timeframe: linkTimeframe(q.get('tf')) || DEFAULT_TIMEFRAME, date: /^\d{4}-\d{2}-\d{2}$/.test(q.get('date') || '') ? q.get('date') : null,
    chartSymbol: hasContract ? contract : symbol,
    entry: num(q.get('entry')), stop: num(q.get('stop')), t1: num(q.get('t1')), t2: num(q.get('t2'))};
}

/** The visible range that centres the alert time: `half` seconds either side (default: 30 candles of the timeframe). */
export function alertWindow(atSec, timeframe, halfBars = 30) {
  const step = {minute: 60, '5minute': 300, '15minute': 900, '60minute': 3600, day: 86400}[timeframe] || 300;
  return {from: atSec - halfBars * step, to: atSec + halfBars * step};
}

/** The candle (of `bars`, ascending {time}) that holds the alert time: the last bar opened at or before it; null outside. */
export function alertBarTime(bars, atSec) {
  if (!bars?.length || atSec < bars[0].time) return null;
  let hit = null;
  for (const b of bars) { if (b.time <= atSec) hit = b.time; else break; }
  return hit;
}
