import {fixed} from '@/lib/ui-core/money.js';   // T-2507: the one price format (was chart/model.js fmtPrice)
import {ageLabel, ageReading, istClock, istDateKey} from '@/lib/ist-format';
// T-398 Live chart: pure view model (no DOM, no network) so every rule is unit-tested.
// Sources: the chart view GET {server}/zerodha/chart/view[/mine] (candles, the pair's underlying, the ideas on the
//          chart, your fills; ./use-chart-view), trades GET {tracker}/api/trades/personal/positions?status=all
//          session  config/session_schedule.yaml + market_calendar.json (read on the server, never hard-coded here)
// Read-only research display: nothing here places, changes or suggests an order.
import { TIMEFRAMES, aggregateWeeks, serverInterval } from '@/lib/chart-history';
import { dayLabel, dayStatus, eraFor, hmText, nearestSession } from '@/lib/market-calendar';
import { sessionTimes } from '@/lib/session-phase';
import { chartColor } from '@/lib/chart-palette';
import { kiteDisplayName } from '@/lib/personal-trades';
import { contractWords } from '@/components/trades/trades-words';
import { traderName } from '@/lib/indices';
import { ALL_INDICES, CHAIN_INDEX_SYMBOLS, isIndexSymbol } from './quick-contract';

// T-1697: the index list lives in the light ./quick-contract.js (Trades reads it without this model)
export {CHAIN_INDEX_SYMBOLS, isIndexSymbol};
// T-4281: the candle clock (interval, end, trading candles) lives in lib/chart-candle-time.js
import {INTERVAL_SECONDS, candleEnd, inSessionCandles, isIntraday} from '@/lib/chart-candle-time';
export {INTERVAL_SECONDS, candleEnd, inSessionCandles, isIntraday};

export const num = v => (v === null || v === undefined || v === '' || !Number.isFinite(Number(v)) ? null : Number(v));
export const fmtQty = v => (num(v) === null ? '—' : Math.abs(Number(v)).toLocaleString('en-IN'));
export const istHM = sec => { const d = Number.isFinite(Number(sec)) ? new Date(Number(sec) * 1000) : null; return d ? (istClock(d) || null) : null; };
export const istHMS = sec => { const d = Number.isFinite(Number(sec)) ? new Date(Number(sec) * 1000) : null; return d ? (istClock(d, true) || null) : null; };
export const istDate = sec => { const d = Number.isFinite(Number(sec)) ? new Date(Number(sec) * 1000) : null; return d ? istDateKey(d) : null; };
const midnightIst = iso => Math.floor(Date.parse(`${iso}T00:00:00+05:30`) / 1000);

// ── a contract's name and what the chart shows for a selection ─────────────────────────────────────────────────

/** "NIFTY 13 Oct 25200 Call · exp Tue 13 Oct": the contract's one wording (trades-words contractWords, the Trades page's)
 *  plus the expiry, never a bare strike. T-4225 (live 19 Nov: Charts 'NIFTY NOV 25400 CE' beside Trades 'NIFTY Nov 25400 Call'). */
export function contractLabel(p) {
  const base = traderName(contractWords(p?.display_name || p?.name || (p?.tradingsymbol && kiteDisplayName({ tradingsymbol: p.tradingsymbol, underlying: p.underlying || undefined })) || '—'));   // T-3994: never the bare code, an index root said as the index's name
  const exp = typeof p?.expiry === 'string' && /^\d{4}-\d{2}-\d{2}/.test(p.expiry) ? p.expiry.slice(0, 10) : null;
  return exp && (p.kind === 'OPTION' || p.kind === 'FUTURE' || p.option_type) ? `${base} · exp ${dayLabel(exp)}` : base;
}

export const isOptionTrade = p => p?.kind === 'OPTION' || p?.option_type === 'CE' || p?.option_type === 'PE';

/**
 * What the chart shows for a selection. basis: 'premium' (an option leg) | 'contract' | 'spot'.
 * freezeKind: 'index' (published index, frozen in the auction) | 'cas' (stock: closing auction) | null (option
 * premium and futures keep trading). indexSeries: no volume and no VWAP on it, also as an option's underlying.
 * T-1510: a leg always opens on its own contract; its underlying is the other pane of the paired chart (pairing.js), so
 * the old Premium / Underlying switch is gone.
 */
export function resolveView(selection, positions) {
  const sel = selection || { kind: 'index', symbol: 'NIFTY' };
  if (sel.kind === 'trade') {
    const trade = (positions || []).find(p => p.id === sel.id) || null;
    if (trade) {
      const option = isOptionTrade(trade);
      const underlying = String(trade.underlying || '').toUpperCase();
      const equity = trade.kind === 'EQUITY' || (!option && trade.kind !== 'FUTURE');
      return { chartSymbol: trade.tradingsymbol, title: contractLabel(trade), trade, option, basis: option ? 'premium' : 'contract',
        indexSeries: false, freezeKind: equity ? 'cas' : null, ideasSymbol: equity ? trade.tradingsymbol : null, underlying,
        exchange: String(trade.exchange || '').toUpperCase() || null };
    }
  }
  const symbol = String(sel.symbol || 'NIFTY').toUpperCase();
  const idx = isIndexSymbol(symbol);
  const label = ALL_INDICES.find(i => i.symbol === symbol)?.label || (typeof sel.label === 'string' && sel.label.trim() ? sel.label.trim().slice(0, 120) : symbol);   // T-1510: a Desk row keeps its name
  // T-1475: a contract opened from the quick view keeps its exchange (an NFO / BFO option's candles need it); no CAS freeze
  const exchange = !idx && HISTORY_EXCHANGES.includes(String(sel.exchange || '').toUpperCase()) ? String(sel.exchange).toUpperCase() : null;
  // T-3994: a contract opened by its Kite code alone is named as Kite names it ('TITAN NOV 4950 CE'), never by the code
  if (exchange && exchange !== 'NSE') return { chartSymbol: symbol, title: label === symbol ? kiteDisplayName({ tradingsymbol: symbol }) || symbol : label, trade: null, option: false, basis: 'contract', indexSeries: false, freezeKind: null, ideasSymbol: symbol, exchange };
  return { chartSymbol: symbol, title: label, trade: null, option: false, basis: 'spot', indexSeries: idx, freezeKind: idx ? 'index' : 'cas', ideasSymbol: symbol };
}

/**
 * Query for GET {server}/zerodha/candles/history. The premium/contract view of a Tracker leg sends the leg's exchange
 * (NFO/BFO) so the server resolves the contract's token from Kite's instrument dump by tradingsymbol; other exchanges
 * (MCX, CDS) are not sent (the server rejects them) and spot/underlying views send none.
 */
export const HISTORY_EXCHANGES = ['NSE', 'BSE', 'NFO', 'BFO'];
/**
 * T-840 (owner 16 Oct: "Chart unavailable: timed out"): one candle-history read can need two Kite pages through Insight,
 * and Kite's historical API answered in 3-5 s each in session (measured 16 Oct), so the 8 s default timed out. The server's
 * own Kite call is bounded at 20 s; the browser waits a little longer than that.
 */
export const HISTORY_TIMEOUT_MS = 25_000;

export function historyQuery(view, { interval, range, before = null, days = null } = {}) {
  const q = { symbol: view?.chartSymbol || '', interval, range };
  if (before !== null && before !== undefined) q.before = String(before);
  if (days !== null && days !== undefined) q.days = String(days);
  if (HISTORY_EXCHANGES.includes(view?.exchange)) q.exchange = view.exchange;
  return new URLSearchParams(q).toString();
}

/**
 * T-1510 root cause 1 (owner 23 Oct 22:10: "timeframe not getting synced"): the paired pane sent the toolbar timeframe
 * as the interval, so 1W asked the server for interval=week (a 422: Kite has no week candles; the main chart reads day
 * candles and builds the weeks) and the option pane stayed empty. Every chart read of a timeframe goes through here.
 * `identity`: {symbol | chartSymbol, exchange}.
 */
export function historyRequest(identity, { timeframe, range, before = null, days = null } = {}) {
  return historyQuery({ chartSymbol: identity?.chartSymbol || identity?.symbol || '', exchange: identity?.exchange },
    { interval: serverInterval(timeframe), range, before, days });
}

// ── timeframes ─────────────────────────────────────────────────────────────────────────────────────────────

export const timeframeLabel = id => (id === 'week' ? '1W (built from daily)' : TIMEFRAMES.find(t => t.id === id)?.label || id);

// ── forming vs closed (must-fix 4) ────────────────────────────────────────────────────────────────────────────

/**
 * Splits off the candle Kite is still building. Intraday: forming while now < candle start + interval. Day: today's
 * IST candle until the official close is known (`closeKnownMin`, from the schedule; unknown = still forming).
 */
// T-1124 root cause: the main chart's full paint (LiveChart setData of `closed`) took bars straight from here, so one bar
// with a null/NaN price crashed lightweight-charts ('Value is null'). Only complete bars pass, for every paint.
export const completeBar = c => Boolean(c) && Number.isFinite(c.time) && [c.open, c.high, c.low, c.close].every(v => v !== null && Number.isFinite(Number(v)));

export function splitForming(candles, timeframe, nowSec, { closeKnownMin = null, schedule = null, freezeKind = null } = {}) {
  const list = (Array.isArray(candles) ? candles : []).filter(completeBar);
  if (!list.length) return { closed: [], forming: null, formingEnd: null };
  const last = list[list.length - 1];
  let forming = false, formingEnd = null;
  if (isIntraday(timeframe)) {
    formingEnd = candleEnd(last.time, timeframe, schedule, freezeKind);   // T-4281: the day's last candle ends at the close, not a full interval later
    forming = nowSec < formingEnd;
  } else {
    const today = istDate(nowSec);
    if (istDate(last.time) === today) {
      const nowMin = (nowSec - midnightIst(today)) / 60;
      forming = closeKnownMin === null ? true : nowMin < closeKnownMin;
      formingEnd = closeKnownMin === null ? null : midnightIst(today) + closeKnownMin * 60;
    }
  }
  return forming ? { closed: list.slice(0, -1), forming: last, formingEnd } : { closed: list, forming: null, formingEnd: null };
}

/** The minute of the IST day the official close is known for a series of this freeze kind (index | cas | F&O). */
export function closeKnownMinFor(freezeKind, times) {
  const t = times || {};
  return (freezeKind === 'index' ? t.indexCloseKnown : freezeKind === 'cas' ? t.cmCloseKnown : t.foCloseKnown) ?? null;
}

/**
 * T-1510: the closed candles of one chart at one timeframe, the same rule for every pane of a pair: the forming bar split
 * off (day candles by the close time of the series' own market), and 1W built from the closed day candles in the browser.
 * {closed, forming, formingEnd}.
 */
// T-3990 (live 17 Nov 11:48: 'last closed week of Mon 16 Nov · this week's candle forming' on Tue 17 Nov): the week was
// built from the closed days only, so this week's days so far passed for a closed week. The week of `nowSec` is the
// forming one while a day of it is still to trade: a day candle is forming, today is a session with no bar yet, or the
// next session (the schedule's session days, lib/market-calendar) falls in the same week. Without a schedule: the first only.
const istDayNumber = sec => Math.floor((sec + 19_800) / 86400);
const mondayOf = sec => { const day = istDayNumber(sec); return day - ((day + 3) % 7); };   // day 0 (1 Jan 1970) was a Thursday
function weekStillForming(week, split, nowSec, schedule) {
  if (!week || mondayOf(week.time) !== mondayOf(nowSec)) return false;
  if (split.forming) return true;
  if (!schedule) return false;
  const today = istDate(nowSec), lastDay = split.closed.length ? istDate(split.closed[split.closed.length - 1].time) : '';
  if (dayStatus(schedule, today).state === 'OPEN' && lastDay < today) return true;
  const next = nearestSession(schedule, today, 1);
  return Boolean(next) && mondayOf(midnightIst(next)) === mondayOf(nowSec);
}

export function closedCandles(raw, timeframe, nowSec, { closeKnownMin = null, schedule = null, freezeKind = null } = {}) {
  const weekly = timeframe === 'week';
  const split = splitForming(inSessionCandles(raw, timeframe, schedule, freezeKind), weekly ? 'day' : timeframe, nowSec, { closeKnownMin, schedule, freezeKind });
  if (!weekly) return split;
  const weeks = aggregateWeeks(split.forming ? [...split.closed, split.forming] : split.closed);
  return weekStillForming(weeks.at(-1), split, nowSec, schedule) ? { closed: weeks.slice(0, -1), forming: weeks.at(-1), formingEnd: null }
    : { closed: weeks, forming: null, formingEnd: null };
}

/**
 * T-3886 / T-3988 (live 17 Nov: Range 1D on 15m candles drew '108 candles · Wed 11 Nov to Tue 17 Nov'): the first bar a
 * range shows. 1D: the newest session in the candles; the server adds the sessions before it so the indicators start
 * warm, and they stay loaded to the left as context. Other ranges: the server's range_start. Null when unknown. Pure.
 */
export function shownFrom(range, candles, rangeStart = null) {
  const list = (Array.isArray(candles) ? candles : []).filter(c => Number.isFinite(Number(c?.time)));
  if (range === '1D' && list.length) {
    const day = istDate(list[list.length - 1].time);
    return Number(list.find(c => istDate(c.time) === day).time);
  }
  return rangeStart === null || rangeStart === undefined || !Number.isFinite(Number(rangeStart)) ? null : Number(rangeStart);
}

// T-3990: a span of day or week candles longer than this, or across a new year, names the year on its dates
const YEAR_WORTHY_S = 300 * 86400;

/** "last closed 11:40 · 11:40–11:45 forming, not drawn · 74 candles · 09:15–11:40 IST"; `shownFrom`: what the range shows. */
export function legendLine({ closed = [], forming = null, formingEnd = null, timeframe, weekly = false, shownFrom: from = null, schedule = null, freezeKind = null }) {
  const parts = [];
  const intraday = isIntraday(timeframe);
  const inRange = Number.isFinite(from) ? closed.filter(c => c.time >= from) : closed;
  const shown = inRange.length ? inRange : closed;
  const earlier = closed.length - shown.length;
  const first = shown[0], last = closed[closed.length - 1];
  const year = sec => istDate(sec).slice(0, 4);
  const withYear = Boolean(first && last) && (last.time - first.time > YEAR_WORTHY_S || year(first.time) !== year(last.time));
  const day = sec => `${dayLabel(istDate(sec))}${withYear ? ` ${year(sec)}` : ''}`;
  if (last) parts.push(intraday ? `last closed ${istHM(candleEnd(last.time, timeframe, schedule, freezeKind))}` : `last closed ${weekly ? 'week of ' : ''}${day(last.time)}`);
  if (forming) parts.push(intraday ? `${istHM(forming.time)}–${istHM(formingEnd)} forming, not drawn` : `${weekly ? 'this week’s' : 'today’s'} candle forming, not drawn`);
  parts.push(`${shown.length} candle${shown.length === 1 ? '' : 's'}`);
  if (shown.length) {
    parts.push(intraday && istDate(first.time) === istDate(last.time) ? `${istHM(first.time)}–${istHM(candleEnd(last.time, timeframe, schedule, freezeKind))} IST`
      : `${day(first.time)} to ${day(last.time)}`);
  }
  if (earlier) parts.push(`${earlier} earlier candle${earlier === 1 ? '' : 's'} loaded to the left for context`);
  return parts.join(' · ');
}

/** T-3990 (live: 'last candle 00:00 · 16 Nov ago' on day candles): the chart corner's words for the newest closed candle. */
export function lastCandleText(lastTime, timeframe, nowSec, {today = null, waiting = false, schedule = null, freezeKind = null} = {}) {
  if (!Number.isFinite(lastTime)) return '';
  if (!isIntraday(timeframe)) return `last candle ${timeframe === 'week' ? 'week of ' : ''}${dayLabel(istDate(lastTime))}`;
  const end = candleEnd(lastTime, timeframe, schedule, freezeKind);
  // T-4169 (live 19 Nov 08:33-09:19: 'last candle 15:30 · 17 h 49 min ago'): a candle of an earlier session is named by its
  // day, not by hours; `today` = the IST date, `waiting` = the session is open and today's first candle has not closed
  if (today && istDate(lastTime) < today) return `last candle ${dayLabel(istDate(lastTime))} ${istHM(end)}${waiting ? ' · today’s first candle is not in yet' : ''}`;
  const age = Number.isFinite(nowSec) ? ageLabel(nowSec - end, nowSec * 1000) : '';
  return `last candle ${istHM(end)}${age ? ` · ${age}${nowSec - end < 86400 ? ' ago' : ''}` : ''}`;
}

// ── the closing-auction freeze (must-fix 2) ───────────────────────────────────────────────────────────────────

/** The [start, end) minutes of the freeze for one IST date from the schedule era (null in an era without one). */
export function freezeWindow(schedule, iso, kind) {
  if (!kind) return null;
  const t = sessionTimes(eraFor(schedule, iso));
  return (kind === 'index' ? t.indexFrozen : t.auction) || null;
}

/**
 * Freeze zones for every IST session in the candles: [start, min(end, now)). `officialKnown` once now >= end.
 * Applies to index, CAS stock and option-underlying views (all F&O stocks are CM_CAS, session_schedule.yaml).
 */
export function freezeZones(candles, schedule, kind, nowSec) {
  if (!kind || !schedule) return [];
  const dates = [...new Set((candles || []).map(c => istDate(c.time)))];
  const out = [];
  for (const iso of dates) {
    const w = freezeWindow(schedule, iso, kind);
    if (!w) continue;
    const start = midnightIst(iso) + w[0] * 60, fullEnd = midnightIst(iso) + w[1] * 60;
    if (nowSec < start) continue;
    out.push({ kind, date: iso, start, fullEnd, end: Math.min(fullEnd, nowSec), endsAtNow: nowSec < fullEnd, officialKnown: nowSec >= fullEnd,
      startText: hmText(w[0]), endText: hmText(w[1]) });
  }
  return out;
}

export const inFreeze = (c, zones) => (zones || []).some(z => c.time >= z.start && c.time < z.fullEnd);

/** After the auction: the last continuous print (candle ending at the freeze start) and the official close. */
export function closeMarks(closed, zones, timeframe) {
  if (!isIntraday(timeframe)) return [];
  const step = INTERVAL_SECONDS[timeframe];
  const out = [];
  // T-1051: only the latest session's close marks (5D drew two lines per day on the price axis)
  for (const z of (zones || []).filter(x => x.officialKnown).slice(-1)) {
    const day = (closed || []).filter(c => istDate(c.time) === z.date);
    const cont = day.filter(c => c.time + step <= z.start).at(-1);
    const after = day.filter(c => c.time >= z.start).at(-1);
    if (cont) out.push({ id: `close:cont:${z.date}`, group: 'prev', title: `LAST CONTINUOUS ${z.startText} ${fixed(cont.close)}`, price: cont.close, color: chartColor('muted'), lineStyle: 2, lineWidth: 1 });
    if (after) out.push({ id: `close:off:${z.date}`, group: 'prev', title: `OFFICIAL CLOSE ${z.endText} ${fixed(after.close)}`, price: after.close, color: chartColor('info'), lineStyle: 0, lineWidth: 1 });
  }
  return out;
}

// ── indicators per series (must-fix 5) ────────────────────────────────────────────────────────────────────────

export function indicatorRules({ indexSeries, timeframe }) {
  const weekly = timeframe === 'week';
  const intraday = isIntraday(timeframe);
  const rule = (ok, reason = '') => ({ ok, reason });
  const weeklyReason = 'Weekly candles are built from daily: indicators are drawn on 1D only.';
  return {
    volume: indexSeries ? rule(false, 'Volume: an index has no traded volume.') : rule(true),
    vwap: indexSeries ? rule(false, 'VWAP: UNAVAILABLE for an index (no traded volume), also in an index option’s underlying view.')
      : !intraday ? rule(false, 'VWAP is intraday only (it restarts each IST session); not drawn on day or week candles.') : rule(true),
    other: weekly ? rule(false, weeklyReason) : rule(true),
  };
}

// ── the last-price age (must-fix 4) ───────────────────────────────────────────────────────────────────────────

/** When the latest print was true: the fetch time when Kite answered, else the end of the last cached candle. */
export function dataAsOf(payload, receivedSec, timeframe) {
  if (!payload?.candles?.length) return null;
  if (String(payload.source || '').includes('kite')) return receivedSec;
  const last = payload.candles[payload.candles.length - 1];
  return Math.min(receivedSec, last.time + (INTERVAL_SECONDS[timeframe] || 0));
}

/** LIVE / STALE (amber at quote_stale_seconds) / FROZEN (in the auction, never STALE) / CLOSED. */
export function ageState(asOfSec, nowSec, staleSeconds, { frozen = false, closed = false } = {}) {
  if (asOfSec === null || asOfSec === undefined) return { tone: 'UNAVAILABLE', text: 'Last price is not available' };
  const reading = ageReading(nowSec - asOfSec);
  if (reading.seconds === null) return { tone: 'UNAVAILABLE', text: 'Last price is not available' };
  const secs = Math.floor(reading.seconds);
  const skew = reading.title ? {title: reading.title} : {};
  const age = ageLabel(secs, nowSec * 1000);
  const at = `as of ${istHMS(asOfSec)} · ${age}${secs < 86400 ? ' ago' : ''}`;
  if (frozen) return { tone: 'FROZEN', text: `FROZEN (closing auction) · ${at}`, secs, ...skew };
  if (closed) return { tone: 'CLOSED', text: `market closed · ${at}`, secs, ...skew };
  if (Number.isFinite(staleSeconds) && secs >= staleSeconds) return { tone: 'STALE', text: `STALE · ${at} (over ${staleSeconds} s)`, secs, ...skew };
  return { tone: 'LIVE', text: `LIVE · ${at}`, secs, ...skew };
}

// ── honest empty states ───────────────────────────────────────────────────────────────────────────────────────

const KITE_WORDS = /(not connected|expired|reconnect|log ?in|logged|access token|session)/i;
/** "Reconnect Zerodha" only when Kite is the reason (not on a holiday, not for a missing instrument). */
export const isKiteReason = text => /zerodha|kite/i.test(String(text || '')) && KITE_WORDS.test(String(text || '')) && !/instrument token/i.test(String(text || ''));

export function historyRetryDelay(failures, normalPollMs = 60_000) {
  return [5000, 10000, 20000][failures] ?? normalPollMs;
}

// T-3097 (a closed bar could take about two polls to appear: the 60 s poll ran at any second of the minute, and a read
// right after a close answers before the server's background top-up is done). Every bar of every session ends on a whole
// minute, so an intraday poll runs a few seconds after each whole minute instead: the same one read a minute, now always
// just after a close. Only when the answer says the top-up is still running and the bar that just closed is missing is
// there ONE more read, soon after. Technical bounds, no trading value (the top-up is one market-data call).
export const CANDLE_POLL_MS = 60_000;
export const DAY_CANDLE_POLL_MS = 3_600_000;
export const READ_AFTER_CLOSE_MS = 5_000;

/**
 * The wait before the next candle read. `phase`: lib/poll-cadence marketPhase ('off' = nothing can close, the plain
 * poll). `candles` and `tailPending` (the server's `tail_pending`): the last answer. Pure.
 */
export function nextCandleReadMs(timeframe, { nowMs, phase = 'unknown', candles = [], tailPending = false } = {}) {
  if (!isIntraday(timeframe)) return DAY_CANDLE_POLL_MS;
  if (phase === 'off' || !Number.isFinite(nowMs)) return CANDLE_POLL_MS;
  const toMark = CANDLE_POLL_MS - ((nowMs - READ_AFTER_CLOSE_MS) % CANDLE_POLL_MS);
  const next = toMark < 1_000 ? toMark + CANDLE_POLL_MS : toMark;   // a read just before the mark is that minute's read
  const last = Number(candles?.at?.(-1)?.time);
  if (!tailPending || !Number.isFinite(last)) return next;
  const barMs = INTERVAL_SECONDS[timeframe] * 1000;
  const lastMs = last * 1000;
  const closedAt = lastMs + Math.floor((nowMs - lastMs) / barMs) * barMs;
  const missing = lastMs < closedAt - barMs;
  return missing && nowMs - closedAt < 2 * READ_AFTER_CLOSE_MS ? Math.min(READ_AFTER_CLOSE_MS, next) : next;
}

export function emptyState({ retrySeconds = null, error = '', count = 0, phase = null, symbol = '' } = {}) {
  if (error) {
    if (isKiteReason(error)) return { kind: 'kite', reconnect: true, text: `${error} Reconnect Zerodha in Settings.` };
    // T-2564: `text` keeps the old one-line form (aria, logs); the face shows `message` and the raw error only as `detail`
    return { kind: 'error', reconnect: false, retry: true, text: `Chart unavailable: ${error}${retrySeconds === null ? '' : ` · retrying in ${retrySeconds} s`}`,
      message: retrySeconds === null ? '' : `Trying again in ${retrySeconds} s.`, detail: error };
  }
  if (count > 0) return null;
  const next = phase?.next ? dayLabel(phase.next) : null;
  const nextText = next ? `Next session ${next}.` : 'Next session UNAVAILABLE (holiday calendar).';
  switch (phase?.id) {
    case 'HOLIDAY': return { kind: 'holiday', reconnect: false, text: `No candles: ${dayLabel(phase.date)} is an NSE trading holiday. ${nextText}` };
    case 'WEEKEND': return { kind: 'weekend', reconnect: false, text: `No candles: the market is closed at the weekend (${dayLabel(phase.date)}). ${nextText}` };
    case 'EARLY': case 'PREOPEN': return { kind: 'early', reconnect: false, text: `No candles yet today: continuous trading starts at ${hmText(phase.times?.open)}.` };
    case 'UNVERIFIED': return { kind: 'unverified', reconnect: false, text: `No candles, and the session schedule is unverified (${phase.reason}).` };
    default: return { kind: 'none', reconnect: false, text: `No candles in this window for ${symbol}. Try a longer range.` };
  }
}

/** Banner when the market is shut today but the chart shows the last session. */
export function closedDayNote(phase) {
  if (phase?.id !== 'HOLIDAY' && phase?.id !== 'WEEKEND') return '';
  const why = phase.id === 'HOLIDAY' ? 'NSE trading holiday' : 'weekend';
  return `${dayLabel(phase.date)} is a ${why}: showing the last session. Next session ${phase.next ? dayLabel(phase.next) : 'UNAVAILABLE (holiday calendar)'}.`;
}

// ── text alternative (must-fix 6) ─────────────────────────────────────────────────────────────────────────────

export function readoutText(c, timeframe, { index = false } = {}) {
  if (!c) return '';
  const when = isIntraday(timeframe) ? `${dayLabel(istDate(c.time))} ${istHM(c.time)}` : dayLabel(istDate(c.time));
  const vol = index ? 'V n/a (index)' : `V ${fmtQty(c.volume)}`;
  return `${when} · O ${fixed(c.open)} H ${fixed(c.high)} L ${fixed(c.low)} C ${fixed(c.close)} · ${vol}`;
}

export function lastCandlesRows(closed, n = 20) {
  return (closed || []).slice(-n).reverse();
}

export function chartAriaLabel(title, timeframe, lines) {
  const lv = (lines || []).map(l => l.title).filter(Boolean);
  return `Candlestick chart, ${title}, ${timeframeLabel(timeframe)} candles. ${lv.length ? `Levels: ${lv.join('; ')}.` : 'No levels drawn.'} Focus it and use the arrow keys to read candles.`;
}

export const UNDERLYING_FROZEN_NOTE = (start, end) => `Underlying frozen: trigger/stop not checkable ${start}–${end}.`;
