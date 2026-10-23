// T-521 Live chart readability (user 9 Oct 2026: "too crowded with all the marking ... text appears twice").
// The "Show:" toggles on the toolbar decide which drawn groups reach the canvas. They are display preferences only
// (remembered per browser); turning a group off removes its series data / price lines without refetching anything.

export const SHOW_KEY = 'mia.chart.v2.show';
export const SHOW_GROUPS = [
  { id: 'levels', label: 'Levels', title: 'Level lines: previous day, opening range, swing and 20-day / 52-week highs and lows, idea levels' },
  { id: 'indicators', label: 'Indicators', title: 'Indicator overlays and panes (EMA, VWAP, Supertrend, Bollinger, volume average, RSI, ATR, ADX)' },
  { id: 'labels', label: 'Labels', title: 'Text on the price lines and fill markers (the price box on the axis stays)' },
  // T-1147 (owner 20 Oct: "when we scroll the chart, it fills up with session ... can we have button to turn it off")
  { id: 'sessions', label: 'Sessions', title: 'A SESSION marker at the first candle of each earlier day (scrolling back adds one per day)' },
];
export const SHOW_DEFAULT = Object.freeze({ levels: true, ideas: true, mine: true, indicators: true, labels: true, sessions: true });

/** Reads the remembered choice; anything missing or unreadable falls back to the default (all on). */
export function loadShow(storage) {
  try {
    const raw = JSON.parse((storage ?? window.localStorage).getItem(SHOW_KEY) || '{}');
    const out = { ...SHOW_DEFAULT };
    for (const k of Object.keys(SHOW_DEFAULT)) if (typeof raw?.[k] === 'boolean') out[k] = raw[k];
    return out;
  } catch { return { ...SHOW_DEFAULT }; }
}
export function saveShow(show, storage) {
  try { (storage ?? window.localStorage).setItem(SHOW_KEY, JSON.stringify(show)); } catch { /* preference only */ }
}

/**
 * The lines that reach the canvas. T-1510: "MIA levels" (show.ideas) switches MIA's lines, the idea levels and your leg's
 * rule stop / targets; "Your levels" (show.mine) your fills, own stop and GTT; "Levels" the market levels.
 */
export function drawnLines(lines, show = SHOW_DEFAULT) {
  return (lines || []).filter(l => (l.group === 'mine' ? (l.owner === 'mia' ? show.ideas : show.mine) : l.group === 'idea' ? show.ideas : show.levels));
}
/** Fill markers follow "My trades"; "Labels" off keeps the arrow and drops its text. */
export function drawnMarkers(markers, show = SHOW_DEFAULT) {
  if (!show.mine) return [];
  return show.labels ? (markers || []) : (markers || []).map(m => ({ ...m, text: '' }));
}
// T-1147 (owner 20 Oct: "when we scroll the chart, it fills up with session", then "session should be dynamic like
// whichever time frame is bigger apply that session"): the divider unit is the larger of what the timeframe needs and
// what the loaded span needs, so scrolling back turns day markers into week, then month, then year markers instead of
// stacking one per day. "Sessions" off draws none; "Labels" off keeps the marker without its text.
const UNITS = ['day', 'week', 'month', 'year'];
const TIMEFRAME_UNIT = { minute: 'day', '3minute': 'day', '5minute': 'day', '10minute': 'day', '15minute': 'day', '30minute': 'day', '60minute': 'day', day: 'month', week: 'year' };
const MONTHS = ['JAN', 'FEB', 'MAR', 'APR', 'MAY', 'JUN', 'JUL', 'AUG', 'SEP', 'OCT', 'NOV', 'DEC'];
/** The unit for a span of `days` IST trading dates at `timeframe`. Pure. */
export function dividerUnit(days, timeframe) {
  const bySpan = days <= 10 ? 'day' : days <= 60 ? 'week' : days <= 400 ? 'month' : 'year';
  const byTf = TIMEFRAME_UNIT[timeframe] || 'day';
  return UNITS[Math.max(UNITS.indexOf(bySpan), UNITS.indexOf(byTf))];
}
function unitKey(date, unit) {   // date: 'YYYY-MM-DD' (IST)
  const [y, m, d] = date.split('-').map(Number);
  if (unit === 'year') return { key: String(y), text: String(y) };
  if (unit === 'month') return { key: `${y}-${m}`, text: `${MONTHS[m - 1]} ${y}` };
  if (unit === 'week') {
    const t = Date.UTC(y, m - 1, d), monday = new Date(t - ((new Date(t).getUTCDay() + 6) % 7) * 86400000);
    return { key: monday.toISOString().slice(0, 10), text: `WEEK ${monday.getUTCDate()} ${MONTHS[monday.getUTCMonth()]}` };
  }
  return { key: date, text: `SESSION ${date}` };
}
/** One marker at the first candle of each new day / week / month / year in the candles. Pure. */
export function sessionDividers(closed, dateOf, show = SHOW_DEFAULT, timeframe = '5minute') {
  if (show.sessions === false || !closed?.length) return [];
  const dates = closed.map(c => dateOf(c.time));
  const unit = dividerUnit(new Set(dates).size, timeframe);
  const out = [];
  let prev = null;
  closed.forEach((c, i) => {
    const k = unitKey(dates[i], unit);
    if (prev !== null && k.key !== prev) out.push({ time: c.time, position: 'aboveBar', color: '#79b8ff', shape: 'square', text: show.labels === false ? '' : k.text });
    prev = k.key;
  });
  return out;
}
/** "Indicators" off switches every indicator off for painting, without touching the per-indicator choices. */
export function effectiveIndicators(indOn, show = SHOW_DEFAULT) {
  return show.indicators ? indOn : Object.fromEntries(Object.keys(indOn || {}).map(k => [k, false]));
}
// T-1051 (owner 18 Oct: labels "hide the chart itself and become too crowded"): every level used to carry an axis label
// and a long title on the canvas. Now only idea / my-trade lines and the AXIS_LABELS levels nearest the last price get an
// axis label, and only idea / my-trade lines carry a title; the Levels list names the rest.
export const AXIS_LABELS = 3;
const PERSONAL = new Set(['mine', 'idea']);
export function priceLineOptions(l, show = SHOW_DEFAULT, labelled = true) {
  return { price: l.price, color: l.color, lineWidth: l.lineWidth, lineStyle: l.lineStyle, axisLabelVisible: labelled,
    title: show.labels && PERSONAL.has(l.group) ? l.title : '' };
}
/** Ids of the lines that keep an axis label: personal lines always, plus the nearest AXIS_LABELS others to `last`. */
export function labelledLineIds(lines, last) {
  const keep = new Set(lines.filter(l => PERSONAL.has(l.group)).map(l => l.id ?? l.title));
  if (!Number.isFinite(Number(last))) return keep;
  lines.filter(l => !PERSONAL.has(l.group)).sort((a, b) => Math.abs(a.price - last) - Math.abs(b.price - last))
    .slice(0, AXIS_LABELS).forEach(l => keep.add(l.id ?? l.title));
  return keep;
}

/**
 * Replaces the price lines on `series`: removes every line created last time, then creates one per drawn line. Returns
 * the new handles, which the caller keeps for the next call, so lines never accumulate across polls or re-renders.
 */
export function paintPriceLines(series, previous, lines, show = SHOW_DEFAULT, last = null) {
  (previous || []).forEach(h => { try { series.removePriceLine(h); } catch { /* already gone */ } });
  const drawn = drawnLines(lines, show);
  const keep = labelledLineIds(drawn, last);
  return drawn.map(l => series.createPriceLine(priceLineOptions(l, show, keep.has(l.id ?? l.title))));
}

// ── T-1055: a replayed alert opened from the Backtest page (/chart?symbol=&kind=&at=&entry=&stop=&t1=&t2=&replay=) ──────
const SYMBOL = /^[A-Z0-9&_.-]{1,30}$/;
const num = v => (v === null || v === undefined || v === '' || !Number.isFinite(Number(v)) ? null : Number(v));
/** The link's fields, or null when it is not a replay link (bad symbol or time: ignored, the chart opens as usual). */
export function parseReplayLink(search) {
  const q = new URLSearchParams(search || '');
  const symbol = String(q.get('symbol') || '').toUpperCase();
  const at = Date.parse(q.get('at') || '');
  if (!SYMBOL.test(symbol) || !Number.isFinite(at)) return null;
  return { symbol, kind: q.get('kind') === 'index' ? 'index' : 'stock', at: Math.floor(at / 1000), what: String(q.get('replay') || 'alert').slice(0, 40),
    entry: num(q.get('entry')), stop: num(q.get('stop')), t1: num(q.get('t1')), t2: num(q.get('t2')) };
}
/**
 * T-1475: the Contract quick view's "Open full chart" link: /chart?trade=<Tracker leg id> opens that leg (its fills and
 * levels), /chart?symbol=<Kite symbol>[&exchange=NFO|BFO|BSE] that symbol (an index by its name). Null for anything else
 * (and for a replay link, which parseReplayLink reads).
 */
export function parseChartLink(search) {
  const q = new URLSearchParams(search || '');
  if (q.get('at')) return null;
  const trade = String(q.get('trade') || '').trim();
  if (trade && /^[A-Za-z0-9:_.|-]{1,120}$/.test(trade)) return { kind: 'trade', id: trade };
  const symbol = String(q.get('symbol') || '').toUpperCase();
  if (!SYMBOL.test(symbol)) return null;
  const exchange = String(q.get('exchange') || '').toUpperCase();
  if (['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY'].includes(symbol)) return { kind: 'index', symbol };
  return { kind: 'stock', symbol, ...(['NFO', 'BFO', 'BSE'].includes(exchange) ? { exchange } : {}) };
}
/** The replayed idea's levels as idea-group lines, titled REPLAY so they never pass for a live idea. */
export function replayLines(link) {
  if (!link) return [];
  return [['entry', 'REPLAY ENTRY', '#c9b3ff', 0], ['stop', 'REPLAY STOP', '#ff8a80', 2], ['t1', 'REPLAY T1', '#79b8ff', 2], ['t2', 'REPLAY T2', '#79b8ff', 2]]
    .filter(([k]) => link[k] !== null).map(([k, title, color, style]) => ({ id: `replay:${k}`, group: 'idea', title: `${title} ${link[k]}`, price: link[k], color, lineWidth: 1, lineStyle: style }));
}
export function replayNote(link) {
  const when = new Date(link.at * 1000).toLocaleString('en-IN', { timeZone: 'Asia/Kolkata', weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false });
  return `REPLAY · ${link.symbol} ${String(link.what).toLowerCase().replace(/_/g, ' ')} at ${when} IST (the chart is scrolled there; the dashed REPLAY lines are the replayed idea's levels)`;
}
