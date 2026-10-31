// T-2507 wave 1 (audit M13): the ONE reading of a market day's shape: the gap at the open and the breadth from the index
// feed (the shell's one /api/market/indices row, Dashboard home), and the shown session of a chart's closed candles
// (open, high, low, close, range, volume; Charts home). Pure; the caller passes the phase from lib/session-phase.js, so no
// clock rule lives here (the F&O pre-open end comes from the served schedule). A missing input is "Not available" with
// its reason, never 0. Was dashboard/model.js gapFor / breadthView and chart-kpis sessionOf + LiveChartView sessionFacts.
import {istClock, istDateKey} from './ist-format.js';
import {dayLabel, eraFor, hmText, istNow} from './market-calendar.js';
import {sessionTimes} from './session-phase.js';
import {fixed, moveText} from './ui-core/money.js';
import {UNAVAILABLE_VALUE as NOT_AVAILABLE} from './missing-words.js';

const isNum = v => v !== null && v !== undefined && v !== '' && typeof v !== 'boolean' && Number.isFinite(Number(v));
const n = v => Number(v);
const todayIst = (stamp, phase) => {
  const at = istNow(stamp);
  return at && phase?.date && at.date === phase.date ? at : null;
};

/**
 * Gap = today's open vs the previous close (review must-fix 1). Not available before the F&O pre-open ends (from the
 * schedule) and until a pre-open price with today's timestamp arrives. During the pre-open it is the indicative gap.
 * -> {value (percent) | null, pts (points) | undefined, text, detail?, basis?}
 */
export function gapFor(row, phase) {
  const t = phase?.times || {};
  if (!row) return {value: null, text: `${NOT_AVAILABLE} · index not in the feed`};
  if (!['EARLY', 'PREOPEN', 'SESSION', 'AUCTION', 'POSTAUCTION', 'CLOSED'].includes(phase?.id)) {
    return {value: null, text: `${NOT_AVAILABLE} · no session today`};
  }
  if (!t.foPreopen) return {value: null, text: `${NOT_AVAILABLE} · this schedule era has no F&O pre-open`};
  const from = t.foPreopen[1];
  if (phase.minutes < from) return {value: null, text: `Pre-open prices from about ${hmText(from)}`,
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

/** Last vs today's open (review must-fix 3): only once the session has opened and the open is today's. -> {pts, pct} | null */
/** The phases in which today's open is known (the continuous session has started). */
export const OPEN_PHASES = Object.freeze(['SESSION', 'AUCTION', 'POSTAUCTION', 'CLOSED']);
export function fromOpen(row, phase) {
  if (!OPEN_PHASES.includes(phase?.id)) return null;
  if (!todayIst(row?.timestamp, phase) || !isNum(row?.open) || n(row.open) <= 0 || !isNum(row?.last) || n(row.last) <= 0) return null;
  const pts = n(row.last) - n(row.open);
  return {pts, pct: pts / n(row.open) * 100};
}

/**
 * T-2507 (design 8.2): on a weekend or a holiday, when the market opens next: "Closed until Mon 2 Nov 09:15", from the
 * phase's next session and that day's era of the served schedule (never a hard-coded time). null on a session day, or
 * when the calendar cannot name the next session.
 */
export function closedUntil(config, phase) {
  if (!['WEEKEND', 'HOLIDAY'].includes(phase?.id)) return null;
  if (!phase.next) return {text: `${NOT_AVAILABLE} · next session not known (calendar unread)`, day: null};
  const open = sessionTimes(eraFor(config?.schedule, phase.next), config?.rules || {}).open;
  return {text: `Closed until ${dayLabel(phase.next)}${Number.isFinite(open) ? ` ${hmText(open)}` : ''}`, day: phase.next};
}

/** One breadth figure for the whole app (the Insight feed's NIFTY 50 count, with its n). */
export function breadthView(insight) {
  const b = insight?.data?.breadth;
  if (!b || !isNum(b.advances) || !isNum(b.declines)) return {main: NOT_AVAILABLE, sub: 'breadth not in the index feed'};
  const quoted = isNum(b.constituents_quoted) ? `${b.constituents_quoted} quoted` : 'quoted count not supplied';
  return {main: `${b.advances} ▲ · ${b.declines} ▼`, sub: `NIFTY 50 · ${quoted}${isNum(b.ratio) ? ` · A/D ${fixed(n(b.ratio), 2)}` : ''}`,
    advances: n(b.advances), declines: n(b.declines), quoted: isNum(b.constituents_quoted) ? n(b.constituents_quoted) : null};
}

/**
 * The shown session of a chart: its closed candles of the IST calendar day of the last candle (time in epoch seconds).
 * -> {open, high, low, close, change, pct, range, candles, firstTime, lastTime, volume (null for an index)} or null.
 */
export function candleSession(closed, {indexSeries = false} = {}) {
  const bars = (closed || []).filter(c => c && Number.isFinite(c.time));
  if (!bars.length) return null;
  const day = c => istDateKey(c.time * 1000);
  const last = day(bars.at(-1));
  const today = bars.filter(c => day(c) === last);
  const open = Number(today[0].open), close = Number(today.at(-1).close);
  const high = Math.max(...today.map(c => Number(c.high))), low = Math.min(...today.map(c => Number(c.low)));
  return {open, high, low, close, change: close - open, pct: open ? ((close - open) / open) * 100 : null, range: high - low,
    candles: today.length, firstTime: today[0].time, lastTime: bars.at(-1).time,
    volume: indexSeries ? null : today.reduce((sum, c) => sum + (Number(c.volume) || 0), 0)};
}
