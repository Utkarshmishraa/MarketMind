// T-2507 wave 1 (audit M13): the ONE reading of a market day's shape: the gap at the open and the breadth from the index
// feed (the shell's one /api/market/indices row, Dashboard home), and the shown session of a chart's closed candles
// (open, high, low, close, range, volume; Charts home). Pure; the caller passes the phase from lib/session-phase.ts, so no
// clock rule lives here (the F&O pre-open end comes from the served schedule). A missing input is "Not available" with
// its reason, never 0. Was dashboard/model.js gapFor / breadthView and chart-kpis sessionOf + LiveChartView sessionFacts.
import {istClock, istDateKey} from './ist-format.js';
import {indexRoot} from './indices.js';
import {dayLabel, eraFor, hmText, istNow} from './market-calendar.js';
import {sessionTimes} from './session-phase';
import {fixed, moveText, signedNumber} from './ui-core/money.js';
import {UNAVAILABLE_VALUE as NOT_AVAILABLE} from './missing-words';

// A served JSON body: its fields are read as the server sends them.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Served = Record<string, any>;
type Phase = Served | null | undefined;
const isNum = (v: unknown): boolean => v !== null && v !== undefined && v !== '' && typeof v !== 'boolean' && Number.isFinite(Number(v));
const n = (v: unknown): number => Number(v);
const todayIst = (stamp: unknown, phase: Phase): Served | null => {
  const at = istNow(stamp);
  return at && phase?.date && at.date === phase.date ? at : null;
};

/**
 * Gap = today's open vs the previous close (review must-fix 1). Not available before the F&O pre-open ends (from the
 * schedule) and until a pre-open price with today's timestamp arrives. During the pre-open it is the indicative gap.
 * -> {value (percent) | null, pts (points) | undefined, text, detail?, basis?}
 */
export type Gap = {value: number | null; text: string; pts?: number; detail?: string; basis?: string};
export function gapFor(row: Served | null | undefined, phase: Phase): Gap {
  const t = phase?.times || {};
  if (!row) return {value: null, text: `${NOT_AVAILABLE} · index not in the feed`};
  if (!['EARLY', 'PREOPEN', 'SESSION', 'AUCTION', 'POSTAUCTION', 'CLOSED'].includes(phase?.id)) {
    return {value: null, text: `${NOT_AVAILABLE} · no session today`};
  }
  if (!t.foPreopen) return {value: null, text: `${NOT_AVAILABLE} · this schedule era has no F&O pre-open`};
  const from = t.foPreopen[1];
  if ((phase as Served).minutes < from) return {value: null, text: `Pre-open prices from about ${hmText(from)}`,
    detail: `Indicative F&O prices usually arrive from about ${hmText(from)}. The gap is shown after a current-day price arrives.`};
  const stamp = todayIst(row.timestamp, phase);
  if (!stamp || stamp.minutes < from) return {value: null, text: `${NOT_AVAILABLE} · no pre-open price received yet today`};
  const isIndicative = phase?.id === 'PREOPEN';
  const reference = isIndicative ? row.last : row.open;
  if (!isNum(reference) || n(reference) <= 0 || !isNum(row.previous_close) || n(row.previous_close) <= 0) {
    return {value: null, text: `${NOT_AVAILABLE} · open or previous close missing in the quote`};
  }
  const value = (n(reference) / n(row.previous_close) - 1) * 100;
  const digits = isIndicative || (value !== 0 && Math.abs(value) < 0.1) ? 3 : 2;
  return {value, pts: n(reference) - n(row.previous_close), text: `${isIndicative ? 'Indicative pre-open ' : ''}${moveText(value, digits)} · as of ${istClock(row.timestamp, true)}`,
    basis: isIndicative ? 'indicative_preopen' : 'open'};
}

/**
 * T-4169 / T-4224 (live 10 Dec: NIFTY "close of Wed 9 Dec" read 25,911.40 on 15m beside 25,963.35 on 1D, BANKEX 72,301.21
 * beside the header's 72,355.39): ONE close and open of an index for one session day, from the index feed the header strip
 * shows. `close`: the feed's last session close for that day, else that day's last value (use it only when the market is
 * closed). `open`: that day's open. The last intraday candle is not the exchange's close. A fact not served is null.
 */
export function indexDayFacts(body: Served | null | undefined, symbol: unknown, day: string | null | undefined): {close: number | null; open: number | null} {
  const root = indexRoot(symbol);
  const rows: Served[] = [...(body?.indices || []), ...(body?.other_indices || [])];
  const row = root ? rows.find((r) => indexRoot(r?.symbol) === root) : null;
  if (!row || !day) return {close: null, open: null};
  const today = istNow(row.timestamp)?.date === day;
  const past = row.last_session?.date === day ? row.last_session.close : null;
  const close = past ?? (today ? row.last : null);
  return {close: isNum(close) && n(close) > 0 ? n(close) : null, open: today && isNum(row.open) && n(row.open) > 0 ? n(row.open) : null};
}

/** Last vs today's open (review must-fix 3): only once the session has opened and the open is today's. -> {pts, pct} | null */
/** The phases in which today's open is known (the continuous session has started). */
export const OPEN_PHASES = Object.freeze(['SESSION', 'AUCTION', 'POSTAUCTION', 'CLOSED']);
export function fromOpen(row: Served | null | undefined, phase: Phase): {pts: number; pct: number} | null {
  if (!OPEN_PHASES.includes(phase?.id)) return null;
  if (!todayIst(row?.timestamp, phase) || !isNum(row?.open) || n(row?.open) <= 0 || !isNum(row?.last) || n(row?.last) <= 0) return null;
  const pts = n(row?.last) - n(row?.open);
  return {pts, pct: pts / n(row?.open) * 100};
}

/**
 * T-2507 (design 8.2): on a weekend or a holiday, when the market opens next: "Closed until Mon 2 Nov 09:15", from the
 * phase's next session and that day's era of the served schedule (never a hard-coded time). null on a session day, or
 * when the calendar cannot name the next session.
 */
export function closedUntil(config: Served | null | undefined, phase: Phase): {text: string; day: string | null} | null {
  if (!['WEEKEND', 'HOLIDAY'].includes(phase?.id)) return null;
  if (!phase?.next) return {text: `${NOT_AVAILABLE} · next session not known (calendar unread)`, day: null};
  const open = (sessionTimes(eraFor(config?.schedule, phase.next), config?.rules || {}) as Served).open;
  return {text: `Closed until ${dayLabel(phase.next)}${Number.isFinite(open) ? ` ${hmText(open)}` : ''}`, day: phase.next};
}

/**
 * T-2456 part 2: a stock's day change from ONE market-data quote answer (GET /api/market/quotes?symbols=NSE:<SYM>: a
 * Kite /quote body, stream first; `net_change` is Kite's last price minus the previous close). The change is worded by
 * the shared move format (lib/ui-core/money.js moveText) with the price's own time; off-market the same answer is the
 * last trade, said as such (`open`: the market is open now, lib/poll-cadence marketPhase). -> {price, pct, pts, at, text} | {text: 'Not available', reason} | null (not read yet).
 */
export type StockDayChange = {price?: number; pct?: number; pts?: number; at?: unknown; text: string; reason?: string};
export function stockDayChange(body: Served | null | undefined, symbol: unknown, {open = true}: {open?: boolean} = {}): StockDayChange | null {
  if (!body) return null;
  const q = body.quotes?.[`NSE:${String(symbol || '').toUpperCase()}`];
  if (!q) {
    const pending = (body.pending || []).length > 0;
    return {text: NOT_AVAILABLE, reason: pending ? 'the price is still being fetched' : 'market data has no quote for this stock'};
  }
  const close = isNum(q.ohlc?.close) && n(q.ohlc.close) > 0 ? n(q.ohlc.close) : null;
  if (!isNum(q.last_price) || n(q.last_price) <= 0 || close === null) {
    return {text: NOT_AVAILABLE, reason: close === null ? 'no previous close in the quote' : 'no last price in the quote'};
  }
  const price = n(q.last_price);
  const pts = isNum(q.net_change) ? n(q.net_change) : price - close;
  const pct = pts / close * 100;
  const at = q.timestamp || q.last_trade_time || null;
  return {price, pct, pts, at,
    text: `${fixed(price)} · ${moveText(pct)} (${signedNumber(pts)}) today · ${open ? 'as of' : 'last trade'} ${istClock(at) || 'time unknown'}`};
}

/** One breadth figure for the whole app (the Insight feed's NIFTY 50 count, with its n). */
export function breadthView(insight: Served | null | undefined): Served {
  const b = insight?.data?.breadth;
  if (!b || !isNum(b.advances) || !isNum(b.declines)) return {main: NOT_AVAILABLE, sub: 'breadth not in the index feed'};
  const quoted = isNum(b.constituents_quoted) ? `${b.constituents_quoted} quoted` : 'quoted count not supplied';
  return {main: `${b.advances} ▲ · ${b.declines} ▼`, sub: `NIFTY 50 · ${quoted}${isNum(b.ratio) ? ` · A/D ${fixed(n(b.ratio), 2)}` : ''}`,
    advances: n(b.advances), declines: n(b.declines), quoted: isNum(b.constituents_quoted) ? n(b.constituents_quoted) : null,
    // the rest of the quoted count, so up + down + the rest add to the total; `unchanged` only when the feed sends it
    unchanged: isNum(b.unchanged) ? n(b.unchanged) : null,
    rest: isNum(b.constituents_quoted) ? Math.max(0, n(b.constituents_quoted) - n(b.advances) - n(b.declines) - (isNum(b.unchanged) ? n(b.unchanged) : 0)) : null};
}

/**
 * The shown session of a chart: its closed candles of the IST calendar day of the last candle (time in epoch seconds).
 * -> {open, high, low, close, change, pct, range, candles, firstTime, lastTime, volume (null for an index)} or null.
 */
type Candle = {time: number; open?: unknown; high?: unknown; low?: unknown; close?: unknown; volume?: unknown};
export function candleSession(closed: readonly (Candle | null | undefined)[] | null | undefined, {indexSeries = false}: {indexSeries?: boolean} = {}) {
  const bars = (closed || []).filter((c): c is Candle => !!c && Number.isFinite(c.time));
  if (!bars.length) return null;
  const day = (c: Candle) => istDateKey(c.time * 1000);
  const last = day(bars.at(-1) as Candle);
  const today = bars.filter(c => day(c) === last);
  const open = Number(today[0].open), close = Number((today.at(-1) as Candle).close);
  const high = Math.max(...today.map(c => Number(c.high))), low = Math.min(...today.map(c => Number(c.low)));
  return {open, high, low, close, change: close - open, pct: open ? ((close - open) / open) * 100 : null, range: high - low,
    candles: today.length, firstTime: today[0].time, lastTime: (bars.at(-1) as Candle).time,
    volume: indexSeries ? null : today.reduce((sum, c) => sum + (Number(c.volume) || 0), 0)};
}

/**
 * T-4025 (owner 17 Nov 14:01: NIFTY drew the previous session at 14:01 with no word): on a session day after its first
 * bar closed (`phase` from lib/session-phase.ts), a chart whose newest bar `last` (closed or forming; epoch seconds) is
 * of an earlier day -> where it ends ("Mon 16 Nov 15:29"; day candles the day only, `stepS` null), else ''.
 */
export function behindToday(last: {time: number} | null | undefined, phase: Phase, stepS: number | null = null): string {
  const today = ['SESSION', 'AUCTION', 'POSTAUCTION', 'CLOSED'].includes(phase?.id) ? phase?.date : null;
  if (!last || !today || (phase as Served).minutes < ((phase as Served).times?.open ?? 0) + (stepS || 60) / 60) return '';
  const day = istDateKey(last.time * 1000);
  return (day as string) >= today ? '' : `${dayLabel(day)}${stepS ? ` ${istClock(new Date((last.time + stepS) * 1000))}` : ''}`;
}
