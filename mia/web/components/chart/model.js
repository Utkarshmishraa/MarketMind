import {ageLabel, ageReading, istClock, istDateKey, istDateTimeLong} from '@/lib/ist-format';
// T-398 Live chart: pure view model (no DOM, no network) so every rule is unit-tested.
// Sources: candles  GET {server}/zerodha/candles/history (Kite, cached by the server)
//          trades   GET {tracker}/api/tracker/personal/positions?status=all (legs on the FILLS_FIFO_V1 basis)
//          fills    GET {server}/broker/kite/trade-journal (the Kite fills the Tracker builds those legs from)
//          ideas    GET {orchestrator}/api/orchestrator/ideas?mode=live
//          session  config/session_schedule.yaml + market_calendar.json (read on the server, never hard-coded here)
// Read-only research display: nothing here places, changes or suggests an order.
import { RANGE_TIMEFRAMES, TIMEFRAMES, RANGES, aggregateWeeks, ideaLevelsFor, serverInterval } from '@/lib/chart-history';
import { eraFor, sessionTimes, hmText, dayLabel } from '@/components/dashboard/schedule';

export const INDEX_SYMBOLS = ['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY'];
// The rail's indices (Fin NIFTY kept from today's page, review should-fix).
export const INDICES = [
  { symbol: 'NIFTY', label: 'NIFTY 50' },
  { symbol: 'BANKNIFTY', label: 'Bank NIFTY' },
  { symbol: 'FINNIFTY', label: 'Fin NIFTY' },
  { symbol: 'MIDCPNIFTY', label: 'Midcap NIFTY' },
];
export const INTERVAL_SECONDS = { minute: 60, '5minute': 300, '15minute': 900, '60minute': 3600 };
export const isIntraday = tf => tf in INTERVAL_SECONDS;
export const isIndexSymbol = s => INDEX_SYMBOLS.includes(String(s || '').trim().toUpperCase().replace(/^NSE:/, ''));

const num = v => (v === null || v === undefined || v === '' || !Number.isFinite(Number(v)) ? null : Number(v));
export const fmtPrice = v => (num(v) === null ? '—' : Number(v).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 }));
export const fmtQty = v => (num(v) === null ? '—' : Math.abs(Number(v)).toLocaleString('en-IN'));
export const istHM = sec => { const d = Number.isFinite(Number(sec)) ? new Date(Number(sec) * 1000) : null; return d ? (istClock(d) || null) : null; };
export const istHMS = sec => { const d = Number.isFinite(Number(sec)) ? new Date(Number(sec) * 1000) : null; return d ? (istClock(d, true) || null) : null; };
export const istDate = sec => { const d = Number.isFinite(Number(sec)) ? new Date(Number(sec) * 1000) : null; return d ? istDateKey(d) : null; };
const toSec = v => { const t = typeof v === 'number' ? v : Date.parse(v); return Number.isFinite(t) ? Math.floor(t / (typeof v === 'number' && v < 1e11 ? 1 : 1000)) : null; };
const midnightIst = iso => Math.floor(Date.parse(`${iso}T00:00:00+05:30`) / 1000);
const ideaTimeText = (label, sec) => `${label} ${sec === null ? 'time unavailable' : `${istDateTimeLong(sec * 1000)} IST`}`;

function ideaWhen(idea, status) {
  const events = (Array.isArray(idea?.events) ? idea.events : []).filter(e => e && !e.void_reason);
  const typeOf = event => String(event?.type || '').toUpperCase();
  let event = null, label = 'Updated';
  const fired = events.find(e => ['ACTIVATED', 'NEW_IDEA'].includes(typeOf(e)));
  if (fired || status === 'ACTIVE' || ['T1_HIT', 'T2_HIT', 'T3_HIT', 'STOP_HIT', 'EXPIRED', 'INVALID_CONTRACT'].includes(status)) {
    event = fired;
    label = 'Triggered';
  } else if (status === 'APPROACHING') {
    event = [...events].reverse().find(e => typeOf(e) === 'APPROACHING');
    label = 'Approaching since';
  } else if (['WATCH', 'WATCH_ONLY', 'WATCHLIST', 'PLAN'].includes(status)) {
    event = events.find(e => /^(WATCHLIST|WATCH|WATCH_ONLY|PLAN)$/.test(typeOf(e)));
    label = 'Watching since';
  } else if (status === 'PENDING') {
    event = events.find(e => typeOf(e) === 'IDEA');
    label = 'Trigger set';
  } else event = events.at(-1) || null;
  const raw = event?.at || (status === 'ACTIVE' || ['T1_HIT', 'T2_HIT', 'T3_HIT', 'STOP_HIT', 'EXPIRED', 'INVALID_CONTRACT'].includes(status) ? idea?.entry_at : ['WATCH', 'WATCH_ONLY', 'WATCHLIST', 'PLAN'].includes(status) ? idea?.first_seen || idea?.created_at : null);
  const sec = raw === undefined || raw === null || raw === '' ? null : toSec(raw);
  return { sortAt: sec ?? Number.NEGATIVE_INFINITY, text: ideaTimeText(label, sec) };
}

function ideaGroup(status) {
  if (status === 'ACTIVE') return 'active';
  if (status === 'APPROACHING') return 'approaching';
  if (['WATCH', 'WATCH_ONLY', 'WATCHLIST', 'PLAN'].includes(status)) return 'watch';
  return 'other';
}

// ── the rail: indices first, then collapsible ideas and personal trades ─────────────────────────────────────────

/** "NIFTY 13th w OCT 25200 CE · exp Tue 13 Oct": the Zerodha display name plus the expiry, never a bare strike. */
export function contractLabel(p) {
  const base = p?.display_name || p?.name || p?.tradingsymbol || '—';
  const exp = typeof p?.expiry === 'string' && /^\d{4}-\d{2}-\d{2}/.test(p.expiry) ? p.expiry.slice(0, 10) : null;
  return exp && (p.kind === 'OPTION' || p.kind === 'FUTURE' || p.option_type) ? `${base} · exp ${dayLabel(exp)}` : base;
}

export const isOptionTrade = p => p?.kind === 'OPTION' || p?.option_type === 'CE' || p?.option_type === 'PE';

function pnlText(p) {
  const v = num(p.status === 'OPEN' ? p.pnl : (p.realised ?? p.leg_pnl));
  if (v === null) return 'P&L unknown';
  const sign = v > 0 ? '+' : v < 0 ? '−' : '';
  return `${sign}₹${Math.abs(v).toLocaleString('en-IN', { maximumFractionDigits: 2 })} gross, before charges`;
}

const TERMINAL_IDEA = new Set(['CANCELLED', 'WITHDRAWN', 'EXPIRED', 'CLOSED', 'LAPSED', 'INVALIDATED', 'REJECTED', 'DONE', 'STOPPED']);

export function railModel({ positions = [], ideas = [] } = {}) {
  const items = Array.isArray(positions) ? positions : [];
  const open = items.filter(p => p.status === 'OPEN').sort((a, b) => String(b.opened_at || '').localeCompare(String(a.opened_at || '')));
  const closed = items.filter(p => p.status === 'CLOSED').sort((a, b) => String(b.closed_at || '').localeCompare(String(a.closed_at || '')));
  const trades = [...open, ...closed].map(p => ({
    key: `trade:${p.id}`, kind: 'trade', id: p.id, label: contractLabel(p),
    sub: `${p.side || ''} ${fmtQty(p.quantity)} · ${p.status === 'OPEN' ? 'open' : 'closed today'}`.trim(),
    pnl: pnlText(p), status: p.status,
  }));
  const seen = new Set();
  const ideaRows = [];
  // The Orchestrator sends `contract` as an object ({display_name, label, tradingsymbol, ...}); never print it raw.
  const ideaContractText = idea => {
    const c = idea.contract && typeof idea.contract === 'object' ? idea.contract : {};
    const text = [idea.contract_display, c.display_name, c.label, idea.tradingsymbol, c.tradingsymbol,
      typeof idea.contract === 'string' ? idea.contract : null].find(v => typeof v === 'string' && v.trim());
    return text || 'option';
  };
  for (const idea of Array.isArray(ideas) ? ideas : []) {
    const status = String(idea?.status || 'UNKNOWN').toUpperCase();
    if (TERMINAL_IDEA.has(status)) continue;
    const symbol = String(idea?.underlying || idea?.symbol || '').toUpperCase().replace(/^NSE:/, '');
    if (!symbol) continue;
    // The Orchestrator's live wire contract calls this idea_id. Accept `id` too
    // for older fixtures, but never collapse separate contracts to the first row.
    const id = idea.id ?? idea.idea_id;
    const key = `idea:${id ?? symbol}`;
    if (seen.has(key)) continue;
    seen.add(key);
    const contract = idea.kind === 'OPTION' ? ideaContractText(idea) : 'stock';
    const when = ideaWhen(idea, status);
    ideaRows.push({ key, kind: 'idea', id, symbol, label: symbol, status, group: ideaGroup(status), sortAt: when.sortAt,
      timeText: when.text, sub: `${contract} · ${status.toLowerCase()}`.trim() });
  }
  ideaRows.sort((a, b) => b.sortAt - a.sortAt || a.symbol.localeCompare(b.symbol) || String(a.id).localeCompare(String(b.id)));
  const ideaGroups = [
    {id: 'active', title: 'Active', items: ideaRows.filter(i => i.group === 'active')},
    {id: 'approaching', title: 'Approaching', items: ideaRows.filter(i => i.group === 'approaching')},
    {id: 'watch', title: 'Watch only', items: ideaRows.filter(i => i.group === 'watch')},
    {id: 'other', title: 'Other live', items: ideaRows.filter(i => i.group === 'other')},
  ];
  return [
    { id: 'indices', title: 'Indices', items: INDICES.map(i => ({ key: `index:${i.symbol}`, kind: 'index', symbol: i.symbol, label: i.label })) },
    { id: 'ideas', title: 'Ideas', items: ideaRows, groups: ideaGroups, empty: 'No open ideas.' },
    { id: 'trades', title: 'My trades', items: trades, empty: 'No personal trades today (Trade Tracker).' },
  ];
}

/** Q2 (review): open on the most recent open trade, else NIFTY. */
export function defaultSelection(positions) {
  const open = (Array.isArray(positions) ? positions : []).filter(p => p.status === 'OPEN')
    .sort((a, b) => String(b.opened_at || '').localeCompare(String(a.opened_at || '')));
  return open.length ? { kind: 'trade', id: open[0].id } : { kind: 'index', symbol: 'NIFTY' };
}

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
  const label = INDICES.find(i => i.symbol === symbol)?.label || symbol;
  // T-1475: a contract opened from the quick view keeps its exchange (an NFO / BFO option's candles need it); no CAS freeze
  const exchange = !idx && HISTORY_EXCHANGES.includes(String(sel.exchange || '').toUpperCase()) ? String(sel.exchange).toUpperCase() : null;
  if (exchange && exchange !== 'NSE') return { chartSymbol: symbol, title: label, trade: null, option: false, basis: 'contract', indexSeries: false, freezeKind: null, ideasSymbol: symbol, exchange };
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

// ── timeframes (review must-fix 3): the code's matrix, the reason as visible text ─────────────────────────────────

const RANGE_LABEL = Object.fromEntries(RANGES.map(r => [r.id, r.label]));
const WHY_NOT = {
  minute: 'Kite limits intraday history per request', '5minute': 'Kite limits intraday history per request',
  '15minute': 'Kite limits intraday history per request', '60minute': 'Kite limits intraday history per request',
  day: 'a 1D range is a single day candle', week: 'weekly candles are built from day candles over longer ranges',
};
export const timeframeLabel = id => (id === 'week' ? '1W (built from daily)' : TIMEFRAMES.find(t => t.id === id)?.label || id);

export function timeframeButtons(range) {
  const allowed = RANGE_TIMEFRAMES[range] || RANGE_TIMEFRAMES['1D'];
  return TIMEFRAMES.map(t => {
    const ok = allowed.includes(t.id);
    const offered = Object.keys(RANGE_TIMEFRAMES).filter(r => RANGE_TIMEFRAMES[r].includes(t.id)).map(r => RANGE_LABEL[r] || r);
    return { id: t.id, label: timeframeLabel(t.id), ok,
      reason: ok ? '' : `${timeframeLabel(t.id)} not offered for ${RANGE_LABEL[range] || range}: ${WHY_NOT[t.id]}; offered for ${offered.join(', ')}.` };
  });
}
export const TIMEFRAME_FOOTNOTE = '3m, 10m and 30m candles exist in Kite but are not offered here.';

// ── forming vs closed (must-fix 4) ────────────────────────────────────────────────────────────────────────────

/**
 * Splits off the candle Kite is still building. Intraday: forming while now < candle start + interval. Day: today's
 * IST candle until the official close is known (`closeKnownMin`, from the schedule; unknown = still forming).
 */
// T-1124 root cause: the main chart's full paint (LiveChart setData of `closed`) took bars straight from here, so one bar
// with a null/NaN price crashed lightweight-charts ('Value is null'). Only complete bars pass, for every paint.
export const completeBar = c => Boolean(c) && Number.isFinite(c.time) && [c.open, c.high, c.low, c.close].every(v => v !== null && Number.isFinite(Number(v)));

export function splitForming(candles, timeframe, nowSec, { closeKnownMin = null } = {}) {
  const list = (Array.isArray(candles) ? candles : []).filter(completeBar);
  if (!list.length) return { closed: [], forming: null, formingEnd: null };
  const last = list[list.length - 1];
  let forming = false, formingEnd = null;
  if (isIntraday(timeframe)) {
    formingEnd = last.time + INTERVAL_SECONDS[timeframe];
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
export function closedCandles(raw, timeframe, nowSec, { closeKnownMin = null } = {}) {
  const weekly = timeframe === 'week';
  const split = splitForming(raw, weekly ? 'day' : timeframe, nowSec, { closeKnownMin });
  return { ...split, closed: weekly ? aggregateWeeks(split.closed) : split.closed };
}

/** "last closed 11:40 · 11:40–11:45 forming, not drawn · 74 candles · 09:15–11:40 IST" */
export function legendLine({ closed = [], forming = null, formingEnd = null, timeframe, weekly = false }) {
  const parts = [];
  const intraday = isIntraday(timeframe);
  const at = sec => (intraday ? istHM(sec) : dayLabel(istDate(sec)));
  const last = closed[closed.length - 1];
  if (last) parts.push(intraday ? `last closed ${istHM(last.time + INTERVAL_SECONDS[timeframe])}` : `last closed ${weekly ? 'week of ' : ''}${at(last.time)}`);
  if (forming) parts.push(intraday ? `${istHM(forming.time)}–${istHM(formingEnd)} forming, not drawn` : `${weekly ? 'this week’s' : 'today’s'} candle forming, not drawn`);
  parts.push(`${closed.length} candle${closed.length === 1 ? '' : 's'}`);
  if (closed.length) {
    const first = closed[0];
    parts.push(intraday && istDate(first.time) === istDate(last.time) ? `${istHM(first.time)}–${istHM(last.time + INTERVAL_SECONDS[timeframe])} IST`
      : `${dayLabel(istDate(first.time))} to ${dayLabel(istDate(last.time))}`);
  }
  return parts.join(' · ');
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
    out.push({ date: iso, start, fullEnd, end: Math.min(fullEnd, nowSec), endsAtNow: nowSec < fullEnd, officialKnown: nowSec >= fullEnd,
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
    if (cont) out.push({ id: `close:cont:${z.date}`, group: 'prev', title: `LAST CONTINUOUS ${z.startText} ${fmtPrice(cont.close)}`, price: cont.close, color: '#a9b2bf', lineStyle: 2, lineWidth: 1 });
    if (after) out.push({ id: `close:off:${z.date}`, group: 'prev', title: `OFFICIAL CLOSE ${z.endText} ${fmtPrice(after.close)}`, price: after.close, color: '#f2b544', lineStyle: 0, lineWidth: 1 });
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
    volume: indexSeries ? rule(false, 'Volume: an index has no traded volume (T-364).') : rule(true),
    vwap: indexSeries ? rule(false, 'VWAP: UNAVAILABLE for an index (no traded volume, T-364), also in an index option’s underlying view.')
      : !intraday ? rule(false, 'VWAP is intraday only (it restarts each IST session); not drawn on day or week candles.') : rule(true),
    other: weekly ? rule(false, weeklyReason) : rule(true),
  };
}

// ── my trade lines and fills (must-fix 1) ─────────────────────────────────────────────────────────────────────

const MINE = {
  avg: { color: '#cdd5df', lineStyle: 0, lineWidth: 2 }, first: { color: '#cdd5df', lineStyle: 1, lineWidth: 1 },
  exit: { color: '#a9b2bf', lineStyle: 2, lineWidth: 1 }, stopEntry: { color: '#ff8a80', lineStyle: 0, lineWidth: 2 },
  stopNow: { color: '#ff8a80', lineStyle: 2, lineWidth: 2 }, ownStop: { color: '#ff8a80', lineStyle: 4, lineWidth: 1 },
  target: { color: '#7fd8b4', lineStyle: 0, lineWidth: 1 }, inv: { color: '#ff8a80', lineStyle: 3, lineWidth: 2 },
};
export const MINE_STYLES = MINE;

/** The fills of one Tracker leg from the trade journal (same contract and product, inside the leg's time window). */
export function fillsForTrade(journalItems, trade) {
  if (!trade || !Array.isArray(journalItems)) return [];
  const from = trade.opened_at_basis === 'CARRIED_FROM_EARLIER_SESSION' ? null : toSec(trade.opened_at);
  const to = trade.status === 'CLOSED' ? toSec(trade.closed_at) : null;
  return journalItems.filter(f => f && f.symbol === trade.tradingsymbol
      && (!trade.exchange || !f.exchange || f.exchange === trade.exchange)
      && (!trade.product || !f.product || f.product === trade.product))
    .map(f => ({ ...f, sec: toSec(f.at) }))
    .filter(f => f.sec !== null && (from === null || f.sec >= from) && (to === null || f.sec <= to))
    .sort((a, b) => a.sec - b.sec);
}

/** Markers at each fill (side, quantity, price, Kite fill time). On the underlying view they sit above/below the bar. */
export function fillMarkers(fills, candles, trade, { priced = true } = {}) {
  const list = candles || [];
  if (!list.length) return [];
  // T-521: several fills of one side inside one candle used to give one marker each at (almost) the same point, so
  // their texts were drawn on top of each other and read as doubled text. They are now one marker per candle and side:
  // total quantity, quantity-weighted average price, fill count and first-last fill time.
  const groups = new Map();
  for (const f of fills || []) {
    let bar = null;
    for (const c of list) { if (c.time <= f.sec) bar = c; else break; }
    if (!bar) continue;
    const k = `${bar.time}|${f.side}`;
    const g = groups.get(k) || { bar, side: f.side, qty: 0, value: 0, n: 0, first: f.sec, last: f.sec };
    const q = Number(f.quantity) || 0;
    g.qty += q; g.value += q * Number(f.price); g.n += 1;
    g.first = Math.min(g.first, f.sec); g.last = Math.max(g.last, f.sec);
    g.price = g.qty > 0 ? g.value / g.qty : Number(f.price);
    groups.set(k, g);
  }
  const out = [];
  for (const { bar, side, qty, n, first, last, price } of groups.values()) {
    const opening = trade ? side === trade.side : true;
    const when = n > 1 && last !== first ? `${istHMS(first)}–${istHMS(last)}` : istHMS(first);
    const text = `${opening ? '' : 'exit '}${side} ${fmtQty(qty)} @ ${n > 1 ? 'avg ' : ''}${fmtPrice(price)}${n > 1 ? ` (${n} fills)` : ''} ${when}`;
    const buy = side === 'BUY';
    const f = { price };
    out.push(priced
      ? { time: bar.time, position: 'atPriceMiddle', price: Number(f.price), shape: buy ? 'arrowUp' : 'arrowDown', color: buy ? '#79b8ff' : '#f0883e', text }
      : { time: bar.time, position: buy ? 'belowBar' : 'aboveBar', shape: buy ? 'arrowUp' : 'arrowDown', color: buy ? '#79b8ff' : '#f0883e', text: `${text} (premium)` });
  }
  return out.sort((a, b) => a.time - b.time);
}

/**
 * Read-only lines for my trade. Every line comes from a Tracker field; a missing field is not drawn and a note says
 * so (never invented). `basis` 'underlying' draws only the invalidation in underlying points.
 */
export function tradeLines(trade, fills, { basis = 'premium', journalOk = true } = {}) {
  const lines = [], notes = [];
  if (!trade) return { lines, notes };
  const lv = trade.levels || {};
  const atEntry = trade.levels_at_entry || {};
  // T-1510 (live f314c097: "MY T1 229.25 / MY STOP AT ENTRY 145.85" where Trades says "MIA's rule stop"): the Tracker's
  // rule levels (stop, targets, underlying invalidation) are MIA's in every payload; only your fills, your own stop and
  // your broker GTT are YOUR. Each line says whose it is (owner 'mia' | 'yours'), so the Show menu can switch them apart.
  const add = (key, title, price, style) => { const p = num(price); if (p !== null) lines.push({ id: `mine:${key}:${p}`, group: 'mine', owner: /^YOUR\b/.test(title) ? 'yours' : 'mia', title, price: p, ...style }); };
  if (basis === 'underlying') {
    const inv = num(lv.underlying_invalidation ?? atEntry.underlying_invalidation);
    if (inv !== null) add('inv', `MIA INVALIDATION ${fmtPrice(inv)} (underlying points)`, inv, MINE.inv);
    else notes.push('No underlying invalidation in the Tracker data for this trade: not drawn.');
    notes.push('Entry, stop and target lines are premium prices: they are drawn on the contract chart.');
    return { lines, notes };
  }
  const carried = trade.opened_at_basis === 'CARRIED_FROM_EARLIER_SESSION';
  const carriedTag = carried ? ' · carried · price derived' : '';
  const opening = (fills || []).filter(f => f.side === trade.side).length;
  const fillText = journalOk ? `${opening} fill${opening === 1 ? '' : 's'}${carried ? ' today + carried' : ''}` : 'fill count unavailable';
  const avg = num(trade.avg_price), first = num(trade.anchor_entry);
  if (trade.status === 'OPEN') {
    if (avg !== null) add('avg', `YOUR OPEN AVG ${fmtPrice(avg)} (${fillText})${carriedTag}`, avg, MINE.avg);
    else notes.push('Open average unknown (fills and Kite disagree, or the carried price cannot be derived): not drawn.');
  } else {
    const entryAvg = num(trade.entry_price ?? trade.avg_price);
    if (entryAvg !== null) add('entry', `YOUR ENTRY AVG ${fmtPrice(entryAvg)} (${fillText})${carriedTag}`, entryAvg, MINE.avg);
    if (num(trade.exit_price) !== null) add('exit', `YOUR EXIT AVG ${fmtPrice(trade.exit_price)}`, trade.exit_price, MINE.exit);
  }
  if (first !== null && first !== avg) add('first', `YOUR FIRST ENTRY ${fmtPrice(first)}${carriedTag}`, first, MINE.first);
  else if (first === null) notes.push('First entry price not in the Tracker data: anchor not drawn.');
  // T-1311 (owner 22 Oct: "system should keep its own sl and mine for reference"): the rule's stop and targets are MIA's;
  // the broker GTT triggers and your own stop are YOUR (level_sources when the Tracker sends it, else the leg's levels).
  const src = trade.level_sources && typeof trade.level_sources === 'object' ? trade.level_sources : null;
  const mia = src?.mia || null, yours = src?.yours || null;
  const owner = 'MIA';
  const stopEntry = num(atEntry.stop ?? (mia ? mia.initial_stop : null) ?? (lv.status === 'AVAILABLE' ? lv.stop : null));
  if (stopEntry !== null) add('stopEntry', `${owner} STOP AT ENTRY ${fmtPrice(stopEntry)}`, stopEntry, MINE.stopEntry);
  else notes.push('No stop recorded at entry in the Tracker data: not drawn.');
  const stopNow = num(mia ? mia.stop : lv.current_stop);
  if (stopNow !== null && stopNow !== stopEntry) add('stopNow', `${owner} STOP NOW ${fmtPrice(stopNow)}${mia?.trailed ? ' (trailed)' : ''}`, stopNow, MINE.stopNow);
  else if (stopNow === null && trade.status === 'OPEN') notes.push('No current stop in the Tracker data: not drawn.');
  const own = num(yours ? yours.own_stop : trade.user_plan?.stop);
  if (own !== null) add('own', `YOUR OWN STOP ${fmtPrice(own)} (your plan)`, own, MINE.ownStop);
  const targets = mia ? mia.targets : lv.targets;
  (Array.isArray(targets) ? targets : []).slice(0, 3).forEach((t, i) => add(`t${i}`, `${owner} T${i + 1} ${fmtPrice(t)}`, t, MINE.target));
  if (yours) {
    const gs = num(yours.gtt_stop), gt = num(yours.gtt_target);
    if (gs !== null) add('gttStop', `YOUR GTT STOP ${fmtPrice(gs)}`, gs, MINE.ownStop);
    if (gt !== null) add('gttTarget', `YOUR GTT TARGET ${fmtPrice(gt)}`, gt, { ...MINE.target, lineStyle: 4 });
  }
  return { lines, notes };
}

export function fillsAsOf(journal) {
  if (!journal) return 'fills: not loaded';
  if (journal.status !== 'AVAILABLE') return `fills unavailable (trade journal ${String(journal.status || 'UNAVAILABLE').toLowerCase()})`;
  const t = toSec(journal.as_of);
  return t === null ? 'fills: time unknown' : `fills as of ${istHM(t)}`;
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
  if (asOfSec === null || asOfSec === undefined) return { tone: 'UNAVAILABLE', text: 'last price UNAVAILABLE' };
  const reading = ageReading(nowSec - asOfSec);
  if (reading.seconds === null) return { tone: 'UNAVAILABLE', text: 'last price UNAVAILABLE' };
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

export function emptyState({ retrySeconds = null, error = '', count = 0, phase = null, symbol = '' } = {}) {
  if (error) {
    if (isKiteReason(error)) return { kind: 'kite', reconnect: true, text: `${error} Reconnect Zerodha in Settings.` };
    return { kind: 'error', reconnect: false, retry: true, text: `Chart unavailable: ${error}${retrySeconds === null ? '' : ` · retrying in ${retrySeconds} s`}` };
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
  return `${when} · O ${fmtPrice(c.open)} H ${fmtPrice(c.high)} L ${fmtPrice(c.low)} C ${fmtPrice(c.close)} · ${vol}`;
}

export function lastCandlesRows(closed, n = 20) {
  return (closed || []).slice(-n).reverse();
}

export function chartAriaLabel(title, timeframe, lines) {
  const lv = (lines || []).map(l => l.title).filter(Boolean);
  return `Candlestick chart, ${title}, ${timeframeLabel(timeframe)} candles. ${lv.length ? `Levels: ${lv.join('; ')}.` : 'No levels drawn.'} Focus it and use the arrow keys to read candles.`;
}

/** The idea / pick lines for the symbol shown (option ideas draw only their underlying invalidation). */
export const ideaLines = (symbol, ideas) => (symbol ? ideaLevelsFor(symbol, ideas) : []);

export const UNDERLYING_FROZEN_NOTE = (start, end) => `Underlying frozen: trigger/invalidation not checkable ${start}–${end}.`;
