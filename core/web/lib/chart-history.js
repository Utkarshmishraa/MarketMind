// Live chart history helpers (6 Oct 2026 feedback): range / timeframe combinations, key-level groups and scroll-back
// paging. Pure functions (no DOM, no network) so they are unit-tested. Display only: nothing here approves a trade.

import { chartColor } from './chart-palette';
import { istDate, istDateKey } from './ist-format';

// Calendar days each range spans; MAX is "as far back as Kite has" (day candles).
export const RANGES = [
  { id: '1D', label: '1D' }, { id: '5D', label: '5D' }, { id: '1M', label: '1M' }, { id: '3M', label: '3M' },
  { id: '6M', label: '6M' }, { id: '1Y', label: '1Y' }, { id: '5Y', label: '5Y' }, { id: 'MAX', label: 'MAX' },
];
export const TIMEFRAMES = [
  { id: 'minute', label: '1m' }, { id: '5minute', label: '5m' }, { id: '15minute', label: '15m' },
  { id: '60minute', label: '1h' }, { id: 'day', label: '1D' }, { id: 'week', label: '1W' },
];
// Valid combinations: Kite serves minute candles for roughly the last 2 years only and caps each request
// (minute 60 days, 5/15 minute 100, hour 400, day 2000), so long ranges are offered on coarser candles. The server
// pages those requests; this table only decides which buttons are enabled. 1W is built from day candles in the browser.
export const RANGE_TIMEFRAMES = {
  '1D': ['minute', '5minute', '15minute', '60minute'],
  '5D': ['minute', '5minute', '15minute', '60minute', 'day'],
  '1M': ['minute', '5minute', '15minute', '60minute', 'day'],   // T-3987: minute candles reach 60 days back
  '3M': ['15minute', '60minute', 'day', 'week'],
  '6M': ['60minute', 'day', 'week'],
  '1Y': ['60minute', 'day', 'week'],
  '5Y': ['day', 'week'],
  MAX: ['day', 'week'],
};
// T-1947 (owner 26 Oct): the Charts page opens on 15-minute candles of the day (1D); 1D's own default is the same.
export const CHART_DEFAULT = { range: '1D', timeframe: '15minute' };
export const DEFAULT_TIMEFRAME = { '1D': CHART_DEFAULT.timeframe, '5D': '15minute', '1M': '60minute', '3M': 'day', '6M': 'day', '1Y': 'day', '5Y': 'week', MAX: 'week' };
// Calendar days fetched per scroll-back page (inside Kite's per-request limits).
export const PAGE_DAYS = { minute: 10, '5minute': 30, '15minute': 60, '60minute': 180, day: 730, week: 1825 };

export const allowedTimeframes = range => RANGE_TIMEFRAMES[range] || RANGE_TIMEFRAMES['1D'];
export const isValidCombo = (range, timeframe) => allowedTimeframes(range).includes(timeframe);
// Keep the user's timeframe when the new range allows it, otherwise the range's default.
export const timeframeForRange = (range, current) => (isValidCombo(range, current) ? current : DEFAULT_TIMEFRAME[range] || CHART_DEFAULT.timeframe);
// T-1510: the timeframe is the one switch on the toolbar: keep the range when it offers that timeframe, else the
// shortest range that does (1D candles -> 5D, 1W -> 3M).
export const rangeForTimeframe = (timeframe, current) => (isValidCombo(current, timeframe) ? current
  : RANGES.map(r => r.id).find(id => isValidCombo(id, timeframe)) || current);
// T-3987 (live 17 Nov: Candle 1m then Range 1M turned the candle into 1h with no word): a choice that the other select
// cannot keep changes it AND says so, next to the selects. Returns {range, timeframe, note}; note '' when nothing else
// changed. Pure.
const tfWords = id => TIMEFRAMES.find(t => t.id === id)?.label || id;
export function chooseRange(range, timeframe) {
  const next = timeframeForRange(range, timeframe);
  return {range, timeframe: next, note: next === timeframe ? ''
    : `Candle ${tfWords(timeframe)} is not offered with Range ${range}, so the candle is now ${tfWords(next)}.`};
}
export function chooseTimeframe(timeframe, range) {
  const next = rangeForTimeframe(timeframe, range);
  return {range: next, timeframe, note: next === range ? ''
    : `Range ${range} is not offered with Candle ${tfWords(timeframe)}, so the range is now ${next}.`};
}
// The server speaks Kite intervals; a week is aggregated from day candles here.
export const serverInterval = timeframe => (timeframe === 'week' ? 'day' : timeframe);

const IST_OFFSET = 5.5 * 3600;
export function aggregateWeeks(candles) {
  const out = [];
  let key = null;
  for (const c of candles || []) {
    const ist = new Date((c.time + IST_OFFSET) * 1000);
    const monday = Math.floor((c.time + IST_OFFSET) / 86400) - ((ist.getUTCDay() + 6) % 7);
    if (monday !== key) { out.push({ ...c }); key = monday; continue; }
    const w = out[out.length - 1];
    w.high = Math.max(w.high, c.high); w.low = Math.min(w.low, c.low); w.close = c.close; w.volume = (w.volume || 0) + (c.volume || 0);
  }
  return out;
}

// Merge two candle lists by time (newer rows win), oldest first.
export function mergeCandles(older, current) {
  const byTime = new Map();
  [...(older || []), ...(current || [])].forEach(c => byTime.set(c.time, c));
  return [...byTime.values()].sort((a, b) => a.time - b.time);
}

// Scroll-back trigger: ask for older candles when fewer than `threshold` bars remain to the left of the view.
export function needsOlder(logicalRange, { threshold = 20, loading = false, exhausted = false } = {}) {
  return !!logicalRange && !loading && !exhausted && logicalRange.from < threshold;
}

// ---- level groups -----------------------------------------------------------------------------------------------
// Line styles follow lightweight-charts LineStyle: 0 solid, 1 dotted, 2 dashed, 3 large dashed, 4 sparse dotted.
export const LEVEL_GROUPS = [
  { id: 'prev', label: 'Previous day (PDH / PDL / PDC)', defaultOn: true },
  { id: 'day', label: "Shown session's high / low (the next day's levels to watch)", defaultOn: true },   // T-1947
  { id: 'orb', label: 'Opening range (first 15 min)', defaultOn: true },
  { id: 'swing', label: 'Swing highs / lows', defaultOn: true },
  { id: 'trend', label: 'Trend lines (through the last two swings)', defaultOn: true },   // T-1029
  { id: 'long', label: '20-day and 52-week high / low', defaultOn: true },
  { id: 'range', label: 'Visible range high / low', defaultOn: false },
  { id: 'idea', label: 'Idea / pick levels (entry, stop, targets)', defaultOn: true },
];
export const LEVEL_GROUPS_DEFAULT = Object.fromEntries(LEVEL_GROUPS.map(g => [g.id, g.defaultOn]));
// T-1486 (dataviz review 23 Oct, section 8): market levels are ONE neutral tone told apart by dash pattern and name
// (six hues could not be told apart under deuteranopia); idea levels keep their status tones, dashed. Tones are token
// names, resolved by lib/chart-palette.chartColor for the current theme. lineStyle: 0 solid, 1 dotted, 2 dashed,
// 3 large dashed, 4 sparse dotted.
const STYLE = {
  PDH: { tone: 'lineStrong', lineStyle: 0, lineWidth: 1 }, PDL: { tone: 'lineStrong', lineStyle: 0, lineWidth: 1 },
  PDC: { tone: 'lineStrong', lineStyle: 0, lineWidth: 1 },
  // T-1947: the shown session's high / low, solid and heavier than PDH / PDL (all five dash patterns are taken)
  'DAY H': { tone: 'lineStrong', lineStyle: 0, lineWidth: 2 }, 'DAY L': { tone: 'lineStrong', lineStyle: 0, lineWidth: 2 },
  ORH: { tone: 'lineStrong', lineStyle: 2, lineWidth: 1 }, ORL: { tone: 'lineStrong', lineStyle: 2, lineWidth: 1 },
  SH: { tone: 'lineStrong', lineStyle: 1, lineWidth: 1 }, SL: { tone: 'lineStrong', lineStyle: 1, lineWidth: 1 },
  '20D H': { tone: 'lineStrong', lineStyle: 3, lineWidth: 1 }, '20D L': { tone: 'lineStrong', lineStyle: 3, lineWidth: 1 },
  '52W H': { tone: 'lineStrong', lineStyle: 3, lineWidth: 1 }, '52W L': { tone: 'lineStrong', lineStyle: 3, lineWidth: 1 },
  'RNG H': { tone: 'lineStrong', lineStyle: 4, lineWidth: 1 }, 'RNG L': { tone: 'lineStrong', lineStyle: 4, lineWidth: 1 },
  ENTRY: { tone: 'dec', lineStyle: 2, lineWidth: 1 }, SL_IDEA: { tone: 'crit', lineStyle: 2, lineWidth: 1 },
  TARGET: { tone: 'ok', lineStyle: 2, lineWidth: 1 },
};
const num = v => (Number.isFinite(Number(v)) && v !== null && v !== '' ? Number(v) : null);
const price = v => Number(v).toLocaleString('en-IN', { maximumFractionDigits: 2 });

function add(out, group, key, title, value, extra = {}) {
  const p = num(value);
  if (p === null) return;
  const { tone, ...style } = STYLE[extra.styleKey || key] || STYLE.PDH;
  out.push({ id: `${group}:${key}:${p}`, group, title, price: p, color: chartColor(tone), ...style, ...extra });
}

/** An option idea's contract in words: `tag` the short name on the chart line ('24500 CE'), `name` the full one. */
export function ideaContractWords(idea) {
  const c = idea?.contract || {};
  const name = String(c.display_name || c.label || c.tradingsymbol || '');
  const strike = c.strike_display ?? c.strike;
  return {name, tag: strike != null && c.option_type ? `${strike} ${c.option_type}` : name};
}

/** T-4283 (live review 20 Nov 2026: 'Ideas on this chart' of an option listed other contracts of the same index): a contract chart
 *  lists only the ideas on THAT contract; an index or stock chart lists them all. */
export function ideasOnChart(items, view) {
  const list = Array.isArray(items) ? items : [];
  if (!view?.option) return list;
  const symbol = String(view.chartSymbol || '').toUpperCase();
  return list.filter(i => String(i?.contract?.tradingsymbol || '').toUpperCase() === symbol);
}

// T-3080: the one rule for "is this idea still live": from its post (or its watchlist notice) until it ends. The server's
// words: ideas/service.py ENTRY_PENDING_STATUSES + ACTIVE. Anything else, or no status at all, is not live (fails closed).
const LIVE_IDEA_STATUSES = new Set(['WATCH', 'WATCH_ONLY', 'PENDING', 'APPROACHING', 'ACTIVE']);
export const ideaIsLive = idea => LIVE_IDEA_STATUSES.has(String(idea?.status || '').toUpperCase());

// Idea / pick levels for one symbol, from the Orchestrator ideas API ({entry, stop, targets, symbol, status, side}).
// T-3080 (a closed BANKNIFTY idea's stop stayed on the chart): only a live idea draws its levels. `recordId` names the one
// ended idea the screen was opened on, to show its own record: its lines stay, and each says it has ended.
export function ideaLevelsFor(symbol, ideas, { recordId = null } = {}) {
  const want = String(symbol || '').toUpperCase().replace(/^NSE:/, '');
  const out = [];
  for (const idea of Array.isArray(ideas) ? ideas : []) {
    const sym = String(idea?.symbol || idea?.underlying || '').toUpperCase().replace(/^NSE:/, '');
    const kind = idea.kind === 'OPTION' ? 'opt' : 'stk';
    const premium = kind === 'opt' && String(idea.contract?.tradingsymbol || '').toUpperCase() === want;
    if (!sym || (sym !== want && !premium)) continue;
    const live = ideaIsLive(idea);
    const lineId = idea.idea_id ?? idea.id;   // T-3096: the API sends idea_id; two ideas on one symbol keep their own lines
    if (!live && (recordId === null || recordId === '' || String(lineId) !== String(recordId))) continue;
    const ended = live ? '' : ' · ended';
    const whose = live ? 'not your trade' : 'this idea has ended; not your trade';
    // Option ideas price the contract, not the underlying: their premium levels would be wrong on a spot chart.
    if (kind === 'opt' && !premium) {
      // Owner 6 Nov ("there is text saying invalidation"): plain words, and the contract tells two ideas' lines apart;
      // the server field keeps its name. `source` is the line's tooltip and its small print in the Trade levels list.
      const {tag: contract, name} = ideaContractWords(idea);
      const inv = num(idea.underlying_invalidation);
      if (inv !== null) add(out, 'idea', `inv${lineId ?? name}`, `Idea stop ${price(inv)}${contract ? ` · ${contract}` : ''}${ended}`, inv,
        { styleKey: 'SL_IDEA', lineStyle: 2, source: `Stop on ${sym} for idea ${name || 'with no contract named'}; ${whose}` });
      // T-1510: the underlying price when the option idea triggered (the server's underlying_at_entry, ideas/router.py)
      const opened = Array.isArray(idea.events) && idea.events[0]?.detail ? idea.events[0].detail : {};
      const at = num(idea.evidence?.underlying_price ?? idea.underlying_price ?? opened.evidence?.underlying_price);
      if (at !== null) add(out, 'idea', `trg${lineId ?? name}`, `Idea trigger ${price(at)}${contract ? ` · ${contract}` : ''}${ended}`, at,
        { styleKey: 'ENTRY', lineStyle: 2, source: `${sym} when idea ${name || 'with no contract named'} triggered; ${whose}` });
      continue;
    }
    const tag = idea.side ? `${String(idea.side).toUpperCase()} ` : '';
    add(out, 'idea', `e${lineId}`, `${tag}ENTRY ${price(idea.entry)}${ended}`, idea.entry, { styleKey: 'ENTRY' });
    add(out, 'idea', `s${lineId}`, `STOP ${price(idea.stop)}${ended}`, idea.stop, { styleKey: 'SL_IDEA' });
    (Array.isArray(idea.targets) ? idea.targets : []).slice(0, 3).forEach((t, i) =>
      add(out, 'idea', `t${i}${lineId}`, `T${i + 1} ${price(t)}${ended}`, t, { styleKey: 'TARGET' }));
  }
  return out;
}

/**
 * T-1947: the high and low of one session from the chart's own closed candles: the server's `levels.session` (the last
 * session of the read), else the IST date of the newest candle. Null without candles of that session. Pure.
 */
export function sessionHighLow(candles, session = null) {
  const list = Array.isArray(candles) ? candles.filter(c => Number.isFinite(Number(c?.time))) : [];
  if (!list.length) return null;
  const want = session || istDateKey(Number(list[list.length - 1].time) * 1000);
  const own = list.filter(c => istDateKey(Number(c.time) * 1000) === want && Number.isFinite(Number(c.high)) && Number.isFinite(Number(c.low)));
  if (!own.length) return null;
  return { session: want, high: Math.max(...own.map(c => Number(c.high))), low: Math.min(...own.map(c => Number(c.low))) };
}

// All labelled lines: server levels (PDH.. 52W), swings and range high/low recomputed for the visible time range.
export function buildLevelLines(levels, { candles = [], visible = null, ideas = [], symbol = '', swingsPerSide = 3 } = {}) {
  const out = [];
  const lv = levels || {};
  // T-1947: every market level says where it comes from and for which session (the Levels card shows it)
  const prevFrom = { source: `previous session${lv.prev_session ? ` ${istDate(`${lv.prev_session}T12:00:00+05:30`)}` : ''} · chart candles` };
  [['PDH', lv.pdh], ['PDL', lv.pdl], ['PDC', lv.pdc]].forEach(([k, v]) => add(out, 'prev', k, `${k} ${v == null ? '' : price(v)}`, v, prevFrom));
  const day = sessionHighLow(candles, lv.session);
  if (day) {
    const from = { source: `session ${istDate(`${day.session}T12:00:00+05:30`)} · closed candles · watch next session` };
    add(out, 'day', 'DAY H', `DAY H ${price(day.high)}`, day.high, from); add(out, 'day', 'DAY L', `DAY L ${price(day.low)}`, day.low, from);
  }
  [['ORH', lv.or_high], ['ORL', lv.or_low]].forEach(([k, v]) => add(out, 'orb', k, `${k} ${v == null ? '' : price(v)}`, v));
  [['20D H', lv.high_20d], ['20D L', lv.low_20d], ['52W H', lv.high_52w], ['52W L', lv.low_52w]]
    .forEach(([k, v]) => add(out, 'long', k, `${k} ${v == null ? '' : price(v)}`, v));
  const inView = t => !visible || (t >= /** @type {any} */ (visible).from && t <= /** @type {any} */ (visible).to);
  const swings = (lv.swings || []).filter(s => inView(s.time));
  for (const kind of ['swing_high', 'swing_low']) {
    swings.filter(s => s.kind === kind).slice(-swingsPerSide).forEach(s => {
      const k = kind === 'swing_high' ? 'SH' : 'SL';
      // T-845 (owner 16 Oct: "not loading with correct levels"): 'SL 193.9' read as a stop-loss next to the real
      // 'MY STOP AT ENTRY'; the label says swing, the style key is unchanged.
      const label = kind === 'swing_high' ? 'SWING H' : 'SWING L';
      add(out, 'swing', `${k}${s.time}`, `${label} ${price(s.price)}`, s.price, { styleKey: k });
    });
  }
  const seen = (candles || []).filter(c => inView(c.time));
  if (seen.length) {
    const hi = Math.max(...seen.map(c => c.high)), lo = Math.min(...seen.map(c => c.low));
    add(out, 'range', 'RNG H', `RNG H ${price(hi)}`, hi); add(out, 'range', 'RNG L', `RNG L ${price(lo)}`, lo);
  }
  out.push(...ideaLevelsFor(symbol, ideas));
  return out;
}

// The overlay / pane catalogue shown as toggles. kind: overlay (main pane) | pane (own pane under the price).
// T-1486: `tone` is a token name (indicatorColor resolves it per theme): the price is the point, the lines are quiet
// context, 1 px, at most three tones (act, dec, muted) plus neutral greys on the main pane.
// T-1637 (owner 30 Oct 07:05): `on` is THE default of every chart in the app: VWAP and EMA 20 only; every other line and
// pane starts off and the trader turns it on (a saved choice still wins: components/chart/toolbar-model.js).
export const INDICATORS = [
  { id: 'ema9', label: 'EMA 9', kind: 'overlay', tone: 'muted', on: false },
  { id: 'ema20', label: 'EMA 20', kind: 'overlay', tone: 'dec', on: true },
  { id: 'ema50', label: 'EMA 50', kind: 'overlay', tone: 'lineStrong', on: false },
  { id: 'ema200', label: 'EMA 200', kind: 'overlay', tone: 'faint', on: false },
  { id: 'vwap', label: 'VWAP', kind: 'overlay', tone: 'act', on: true },
  { id: 'bb', label: 'Bollinger 20,2', kind: 'overlay', tone: 'faint', on: false },
  { id: 'volume', label: 'Volume', kind: 'overlay', tone: 'lineStrong', on: false },
  { id: 'rsi14', label: 'RSI 14', kind: 'pane', tone: 'dec', on: false },
  { id: 'atr14', label: 'ATR 14', kind: 'pane', tone: 'act', on: false },
  { id: 'adx14', label: 'ADX 14', kind: 'pane', tone: 'muted', on: false },
];
/** An indicator's colour in the current theme. */
export const indicatorColor = def => chartColor(def?.tone);

// Series points from a server indicator array aligned to the candles (null = undefined, skipped).
export function seriesPoints(candles, values) {
  const out = [];
  (values || []).forEach((v, i) => { if (v !== null && v !== undefined && candles[i]) out.push({ time: candles[i].time, value: v }); });
  return out;
}

// T-1029 (owner 18 Oct): trend lines drawn through the server's confirmed swing points (the same swings the Levels
// panel lists; one source). Support = the line through the lowest swing low of each half of the view, resistance = the
// line through the highest swing high of each half, each extended to the latest closed candle and named by its slope. T-1051 (owner 18 Oct:
// "trendline button does not draw anything"): both are always drawn when two swings exist; the earlier rule drew only a
// rising support or a falling resistance, so a range or a pullback drew nothing. A drawing aid, never a signal.
export const TREND_BREAK_TOLERANCE = 0.0005;

// Owner 6 Nov (Bank NIFTY zoomed out: trend lines lost among the Supertrend's steps, which are solid and blue / orange):
// a trend line is the neutral text tone and never solid, so it reads apart from the Supertrend and the grey levels at any
// zoom. lineStyle (lightweight-charts): 2 dashed, 3 large dashed; the pattern is in pixels, so bar spacing never closes it.
export const TREND_LINE_STYLE = {
  trend_support: {tone: 'text', lineWidth: 2, lineStyle: 2}, trend_resist: {tone: 'text', lineWidth: 2, lineStyle: 2},
  trend_main_support: {tone: 'text', lineWidth: 3, lineStyle: 3}, trend_main_resist: {tone: 'text', lineWidth: 3, lineStyle: 3},
};

// T-1123 (owner 19 Oct: "keep the short-term lines and also draw the session's main trend lines from bigger swings"):
// the main trend uses swings that stand above / below the MAIN_TREND_K candles on each side (25 minutes on 5-minute bars).
export const MAIN_TREND_K = 5;

function recentTrendLines(swings, candles, lastTime, prefix = 'trend', title = '', currentTime = null) {
  const lines = [];
  const istHM = t => new Date((t + 19_800) * 1000).toISOString().slice(11, 16);
  for (const [kind, id, noun] of [['swing_low', `${prefix}_support`, 'support (swing lows)'], ['swing_high', `${prefix}_resist`, 'resistance (swing highs)']]) {
    const pts = swings.filter(s => s.kind === kind).sort((a, b) => a.time - b.time);
    if (pts.length < 2) continue;
    const support = kind === 'swing_low';
    const b = pts[pts.length - 1];
    let a = null;
    for (let i = pts.length - 2; i >= 0 && !a; i -= 1) {   // nearest earlier anchor with no close through the line between them
      const cand = pts[i];
      const slope = (b.price - cand.price) / (b.time - cand.time);
      const crossed = candles.some(c => c.time > cand.time && c.time < b.time
        && (support ? Number(c.close) < cand.price + slope * (c.time - cand.time) : Number(c.close) > cand.price + slope * (c.time - cand.time)));
      if (!crossed) a = cand;
    }
    if (!a) continue;
    const slope = (b.price - a.price) / (b.time - a.time);
    const at = t => b.price + slope * (t - b.time);
    const broke = candles.find(c => c.time > b.time && (support ? Number(c.close) < at(c.time) * (1 - TREND_BREAK_TOLERANCE) : Number(c.close) > at(c.time) * (1 + TREND_BREAK_TOLERANCE)));
    const end = broke ? Number(broke.time) : lineEnd(lastTime, currentTime);
    const points = [{time: a.time, value: a.price}, {time: b.time, value: b.price}];
    if (end !== null && end > b.time) points.push({time: end, value: Number(at(end).toFixed(2))});
    const diff = b.price - a.price;
    const name = `${title}${diff > 0 ? (title ? 'rising' : 'Rising') : diff < 0 ? (title ? 'falling' : 'Falling') : (title ? 'flat' : 'Flat')} ${noun}`;
    const label = broke ? `${name} · broken ${istHM(Number(broke.time))}` : name;
    lines.push({id, kind, name, label, points, anchors: [a.time, b.time], broken: broke ? Number(broke.time) : null});
  }
  return lines;
}   // a close 0.05 % beyond the line counts as a break (ignores tick noise)
const istClock = t => new Date((t + 19_800) * 1000).toISOString().slice(11, 16);
// Owner 6 Nov ("I don't see the current trend line"): at 14:26 the 14:15 candle is forming, so a line that stopped at the
// last closed candle stopped short of the candle being watched. An unbroken line runs on to the forming bar too, as a
// labelled projection; a break still counts only on closed candles.
function lineEnd(lastTime, currentTime) {
  return Number.isFinite(currentTime) && (lastTime === null || currentTime > lastTime) ? currentTime : lastTime;
}

const NO_CURRENT_LINE = 'No current trend line yet: a line needs two confirmed swings of one kind that price has not closed through. One shows when two new swings confirm.';
/** The words under the chart: what each line is, where it is only a projection, and where price has gone through it. */
function trendWords(lines, lastTime, daily) {
  const day = t => new Date((t + 19_800) * 1000).toLocaleDateString('en-IN', {day: 'numeric', month: 'short', timeZone: 'UTC'});
  const when = t => (daily ? day(t) : lastTime !== null && day(t) !== day(lastTime) ? `${day(t)} ${istClock(t)}` : istClock(t));
  const notes = lines.map(l => {
    if (l.broken !== null) return `${l.name}: price ${l.kind === 'swing_low' ? 'below' : 'above'} this line since ${when(l.broken)}; the line ends there.`;
    const end = l.points.at(-1).time;
    return `${l.name}: through the swings at ${when(l.anchors[0])} and ${when(l.anchors[1])}${end > l.anchors[1] ? `, projected on to ${when(end)}` : ''}.`;
  });
  return {notes, reason: lines.some(l => l.broken === null) ? '' : NO_CURRENT_LINE};
}

/** A round mark where a broken line ends, so the end reads as a break and not as a line cut short. */
export function trendBreakMarkers(trend, {labels = true} = {}) {
  return (trend?.lines || []).filter(l => Number.isFinite(l.broken)).map(l => ({time: l.broken, position: 'atPriceMiddle', price: l.points.at(-1).value,
    shape: 'circle', color: chartColor(TREND_LINE_STYLE[l.id]?.tone), text: labels ? 'trend broke' : ''}));
}

/** T-1122: fractal swings from the candles (the server rule, chart_history_service.swing_points: a high above the k bars
 * on both sides, a low below them), so trend lines follow every newly closed candle instead of the history snapshot. */
export function swingPoints(candles, k = 2) {
  const out = [];
  for (let i = k; i < candles.length - k; i += 1) {
    const h = Number(candles[i].high), l = Number(candles[i].low);
    let hi = true, lo = true;
    for (let j = i - k; j <= i + k; j += 1) {
      if (j === i) continue;
      if (!(h > Number(candles[j].high))) hi = false;
      if (!(l < Number(candles[j].low))) lo = false;
    }
    if (hi) out.push({kind: 'swing_high', time: Number(candles[i].time), price: h});
    if (lo) out.push({kind: 'swing_low', time: Number(candles[i].time), price: l});
  }
  return out;
}

// Owner 6 Nov ("zoom in and out"): the lines come from everything loaded, never from the swings in view (T-1051), so their
// values are the same at every zoom. `currentTime`: the forming bar, when there is one; `daily`: bars without a time of day.
export function trendLines(swings, candles = [], {currentTime = null, daily = false} = {}) {
  const lastTime = candles.length ? Number(candles[candles.length - 1].time) : null;
  // T-1122 (owner 19 Oct: "trend line is totally wrong and not dynamic at all"): with OHLC candles the line runs through
  // the two most recent swings of its kind found in the candles themselves (recomputed on every closed candle), stepping
  // back to an earlier anchor while a candle between the anchors closed through the line. Without OHLC (old callers),
  // The server swings and the earlier rule are used.
  const ohlc = candles.length > 4 && candles.every(c => Number.isFinite(Number(c.high)) && Number.isFinite(Number(c.low)) && Number.isFinite(Number(c.close)));
  if (ohlc) {
    const short = recentTrendLines(swingPoints(candles), candles, lastTime, 'trend', '', currentTime);
    // a main line through the same two swings as the short line is one line, drawn and named once (6 Nov Bank NIFTY)
    const main = recentTrendLines(swingPoints(candles, MAIN_TREND_K), candles, lastTime, 'trend_main', 'Main ', currentTime)
      .filter(m => !short.some(l => l.kind === m.kind && l.anchors[0] === m.anchors[0] && l.anchors[1] === m.anchors[1]));
    const lines = [...short, ...main];
    return {lines, ...trendWords(lines, lastTime, daily)};
  }
  // T-1051 (live check 18 Oct): through the LAST two swings the lines were an hour-long stub at the right edge (invisible);
  // now through the most important swing of each half of the view: the lowest low (support) / highest high (resistance)
  // of the earlier half and of the later half, so a line spans what you are looking at
  const pick = kind => {
    const pts = (swings || []).filter(s => s && s.kind === kind && Number.isFinite(Number(s.price)) && Number.isFinite(Number(s.time)))
      .sort((a, b) => Number(a.time) - Number(b.time));
    if (pts.length < 2) return [];
    const mid = (Number(pts[0].time) + Number(pts[pts.length - 1].time)) / 2;
    const better = (a, b) => (kind === 'swing_low' ? Number(a.price) <= Number(b.price) : Number(a.price) >= Number(b.price)) ? a : b;
    const first = pts.filter(s => Number(s.time) <= mid), second = pts.filter(s => Number(s.time) > mid);
    if (!first.length || !second.length) return pts.slice(-2);
    return [first.reduce(better), second.reduce(better)];
  };
  const lines = [];
  // T-1118 (owner 19 Oct: "even when trend is changed trend line stays there"): a line was extended to the latest candle
  // whatever price did. Now the first closed candle that CLOSES through it (beyond TREND_BREAK_TOLERANCE) ends the line
  // there, labelled 'broken HH:MM'; when two newer swings exist after the break, the line is redrawn through them.
  const lineFrom = (a, b, noun) => {
    const slope = (Number(b.price) - Number(a.price)) / (Number(b.time) - Number(a.time));
    const at = t => Number(b.price) + slope * (t - Number(b.time));
    const diff = Number(b.price) - Number(a.price);
    const name = `${diff > 0 ? 'Rising' : diff < 0 ? 'Falling' : 'Flat'} ${noun}`;
    const points = [{time: Number(a.time), value: Number(a.price)}, {time: Number(b.time), value: Number(b.price)}];
    const support = noun.startsWith('support');
    const broke = candles.find(c => Number(c.time) > Number(b.time) && Number.isFinite(Number(c.close))
      && (support ? Number(c.close) < at(Number(c.time)) * (1 - TREND_BREAK_TOLERANCE) : Number(c.close) > at(Number(c.time)) * (1 + TREND_BREAK_TOLERANCE)));
    const end = broke ? Number(broke.time) : lineEnd(lastTime, currentTime);
    if (end !== null && end > Number(b.time)) points.push({time: end, value: Number(at(end).toFixed(2))});
    return {name, label: broke ? `${name} · broken ${istClock(Number(broke.time))}` : name, points, anchors: [Number(a.time), Number(b.time)], broken: broke ? Number(broke.time) : null};
  };
  const build = (kind, id, noun) => {
    const [a, b] = pick(kind);
    if (!a || !b || Number(b.time) <= Number(a.time)) return;
    let line = lineFrom(a, b, noun);
    if (line.broken !== null) {
      const after = (swings || []).filter(s => s && s.kind === kind && Number(s.time) >= /** @type {number} */ (line.broken))
        .sort((x, y) => Number(x.time) - Number(y.time)).slice(-2);
      if (after.length === 2 && Number(after[1].time) > Number(after[0].time)) line = lineFrom(after[0], after[1], noun);
    }
    lines.push({id, kind, ...line});
  };
  build('swing_low', 'trend_support', 'support (swing lows)');
  build('swing_high', 'trend_resist', 'resistance (swing highs)');
  return {lines, ...trendWords(lines, lastTime, daily)};
}

