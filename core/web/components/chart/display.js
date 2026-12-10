// T-521 Live chart readability (user 9 Oct 2026: "too crowded with all the marking ... text appears twice").
// The "Show:" toggles on the toolbar decide which drawn groups reach the canvas. They are display preferences only
// (T-2340: kept per viewer by the toolbar, toolbar-model.js); turning a group off removes its series data / price lines without refetching anything.
import { chartColor } from '@/lib/chart-palette';
import { alertBarTime, linkTimeframe } from '@/lib/alert-chart-link';
import { dayWords, istClock, istDateWeekday } from '@/lib/ist-format';
import { provenanceLabel } from '@/lib/ui-core/provenance.js';   // T-2642 Part 8: the one vocabulary
import { INDEX_ROOTS, indexEntry } from '@/lib/indices';

/**
 * UI WP-2 (spec CH3, owner review 16 Nov: the Levels list read PDH, PDL, ORH, 20D H/L, 52W H/L, SWING H): a market
 * level's plain name for the Levels list. The canvas keeps the short code (its line label must stay short); the list
 * shows the name, with the code in the row's tooltip. A title with no known code is shown as it is.
 */
const LEVEL_WORDS = Object.freeze([
  ['PDH', 'Yesterday high'], ['PDL', 'Yesterday low'], ['PDC', 'Yesterday close'], ['DAY H', 'Session high'], ['DAY L', 'Session low'],
  ['ORH', 'Opening range high'], ['ORL', 'Opening range low'], ['20D H', '20-day high before today'], ['20D L', '20-day low before today'],
  ['52W H', '52-week high before today'], ['52W L', '52-week low before today'], ['SWING H', 'Swing high'], ['SWING L', 'Swing low'],
  ['RNG H', 'Shown range high'], ['RNG L', 'Shown range low'],
]);
export function levelName(title) {
  const t = String(title ?? '').trim();
  const hit = LEVEL_WORDS.find(([code]) => t === code || t.startsWith(`${code} `));
  return hit ? { name: hit[1], code: hit[0] } : { name: t, code: null };
}

// T-1510 (owner 23 Oct 22:30: "simplify the selectors and other indicators on chart", no duplicate controls): the old
// master switches "Levels" and "Indicators" duplicated the per-group and per-indicator switches and are gone. core levels
// (ideas), Your levels (mine), Labels and Sessions are toolbar switches (T-2340: the More menu is gone).
export const SHOW_GROUPS = [
  { id: 'labels', label: 'Labels', title: 'Text on the price lines and fill markers (the price box on the axis stays)' },
  // T-1147 (owner 20 Oct: "when we scroll the chart, it fills up with session ... can we have button to turn it off")
  { id: 'sessions', label: 'Sessions', title: 'A SESSION marker at the first candle of each earlier day (scrolling back adds one per day)' },
];
export const SHOW_DEFAULT = Object.freeze({ ideas: true, mine: true, labels: true, sessions: true });

/**
 * The lines that reach the canvas. T-1510: "core levels" (show.ideas) switches core's lines, the idea levels and your leg's
 * rule stop / targets; "Your levels" (show.mine) your fills, own stop and GTT; a market level follows its own group.
 */
export function drawnLines(lines, show = SHOW_DEFAULT) {
  return (lines || []).filter(l => (l.group === 'mine' ? (l.owner === 'mia' ? show.ideas : show.mine) : l.group === 'idea' ? show.ideas : true));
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
  return { key: date, text: dayWords(date) || date };   // UI WP-2 (spec CH4): "Wed 11 Nov", never ISO (the one day format)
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
    if (prev !== null && k.key !== prev) out.push({ time: c.time, position: 'aboveBar', color: chartColor('faint'), shape: 'square', text: show.labels === false ? '' : k.text });
    prev = k.key;
  });
  return out;
}
// T-1051 (owner 18 Oct: labels "hide the chart itself and become too crowded"): every level used to carry an axis label
// and a long title on the canvas. Now only idea / my-trade lines and the AXIS_LABELS levels nearest the last price get an
// axis label, and only idea / my-trade lines carry a title; the Levels list names the rest.
export const AXIS_LABELS = 3;
// T-4311 item 3 (live 10 Dec: SWING H three times over): two levels this close would draw their axis tags on top of each
// other, so only the nearer one is tagged (a drawing distance, a share of the price; the Levels list names every one)
export const TAG_GAP = 0.001;
// T-2320: the option chain's OI lines (group 'oi') are few and named, so they keep their title and axis label too
const PERSONAL = new Set(['mine', 'idea', 'oi']);
// T-3991 (17 Nov: 3 'Idea stop 25,337.6 · 25350 CE' boxes, PUT OI and CALL OI drew wide boxes over the newest candles, at 390 px
// over half the chart): past TITLE_ROOM titled lines each carries a short tag (the words before the first ' · ', its price
// dropped: the axis label has it); the Levels list keeps the full name
export const TITLE_ROOM = 3;
export const shortTitle = title => String(title ?? '').split(' · ')[0].replace(/\s+[\d,.]+$/, '');
export function priceLineOptions(l, show = SHOW_DEFAULT, labelled = true, crowded = false) {
  return { price: l.price, color: l.color, lineWidth: l.lineWidth, lineStyle: l.lineStyle, axisLabelVisible: labelled,
    title: show.labels && PERSONAL.has(l.group) ? (crowded ? shortTitle(l.title) : l.title) : '' };
}
/** T-4311 (live 10 Dec: 'DAY L 25,832.65' and 'ORL 25,832.65' side by side on the underlying pane): one axis tag per
 *  price. Lines at the same price (to the paisa) keep one tag that names them all; the others are drawn untagged. */
export function oneTagPerPrice(lines) {
  const key = l => Number(l.price).toFixed(2);
  const names = new Map();
  lines.forEach(l => names.set(key(l), [...(names.get(key(l)) || []), l.title || '']));
  const seen = new Set();
  return lines.map(l => {
    if (seen.has(key(l))) return {...l, title: '', tagged: false};
    seen.add(key(l));
    const others = [...new Set(names.get(key(l)).slice(1).map(shortTitle))].filter(n => n && n !== shortTitle(l.title));
    return {...l, title: [...others, l.title || ''].filter(Boolean).join(' · '), tagged: true};
  });
}

/** Ids of the lines that keep an axis label: personal lines always, plus the nearest AXIS_LABELS others to `last`. */
export function labelledLineIds(lines, last) {
  const personal = lines.filter(l => PERSONAL.has(l.group));
  const keep = new Set(personal.map(l => l.id ?? l.title));
  if (!Number.isFinite(Number(last))) return keep;
  const tagged = personal.map(l => Number(l.price));
  const nearest = lines.filter(l => !PERSONAL.has(l.group)).sort((a, b) => Math.abs(a.price - last) - Math.abs(b.price - last));
  let room = AXIS_LABELS;
  for (const l of nearest) {
    const price = Number(l.price);
    if (room === 0) break;
    if (tagged.some(t => Math.abs(t - price) <= Math.abs(price) * TAG_GAP)) continue;
    tagged.push(price);
    keep.add(l.id ?? l.title);
    room -= 1;
  }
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
  const crowded = drawn.filter(l => PERSONAL.has(l.group)).length > TITLE_ROOM;
  return drawn.map(l => series.createPriceLine(priceLineOptions(l, show, keep.has(l.id ?? l.title), crowded)));
}

// ── T-1055 / Part 9: an alert or idea moment opened from the Desk, Review or Backtest (lib/alert-chart-link.js, the one
// link and its reader: symbol, contract, timeframe, signal day, alert time, levels) ──────────────────────────────────────
const SYMBOL = /^[A-Z0-9&_.-]{1,30}$/;
/** The ALERT mark on the candle that holds the alert time (null when the loaded candles do not reach it). */
export function alertMarker(link, bars) {
  const time = link ? alertBarTime(bars, link.at) : null;
  if (time === null) return null;
  const hhmm = new Date((link.at + 19800) * 1000).toISOString().slice(11, 16);
  return { time, position: 'aboveBar', shape: 'arrowDown', color: chartColor('crit'), text: `${String(link.what).toUpperCase().replace(/_/g, ' ')} ${hhmm}` };
}
/**
 * T-1475: the Contract quick view's "Open full chart" link: /charts?trade=<Tracker leg id> opens that leg (its fills and
 * levels), /charts?symbol=<Kite symbol>[&exchange=NFO|BFO|BSE] that symbol (an index by its name). Null for anything else
 * (and for an alert link, which lib/alert-chart-link.js parseAlertChartLink reads).
 */
export function parseChartLink(search) {
  const q = new URLSearchParams(search || '');
  if (q.get('at')) return null;
  const trade = String(q.get('trade') || '').trim();
  if (trade && /^[A-Za-z0-9:_.|-]{1,120}$/.test(trade)) return { kind: 'trade', id: trade };
  const symbol = String(q.get('symbol') || '').toUpperCase();
  if (!SYMBOL.test(symbol)) return null;
  const exchange = String(q.get('exchange') || '').toUpperCase();
  if (INDEX_ROOTS.includes(symbol)) return { kind: 'index', symbol };   // T-3660: every recorded index
  return { kind: 'stock', symbol, ...(['NFO', 'BFO', 'BSE'].includes(exchange) ? { exchange } : {}) };
}
/** T-3998: the address of a chosen chart, the inverse of parseChartLink ('?symbol=BANKNIFTY', '?trade=<id>'; '' when none). */
export function chartLinkSearch(selection) {
  if (selection?.kind === 'trade') return /^[A-Za-z0-9:_.|-]{1,120}$/.test(String(selection.id || '')) ? `?trade=${encodeURIComponent(selection.id)}` : '';
  const symbol = String(selection?.symbol || '').toUpperCase();
  if (!SYMBOL.test(symbol)) return '';
  const exchange = String(selection.exchange || '').toUpperCase();
  return `?symbol=${encodeURIComponent(symbol)}${['NFO', 'BFO', 'BSE'].includes(exchange) ? `&exchange=${exchange}` : ''}`;
}
/** T-3998: an index chart's link to its Option chain ({href, label}), null for anything without a chain. */
export function chainLink(view) {
  const index = view?.indexSeries && !view?.trade ? indexEntry(view.chartSymbol) : null;
  return index?.chain ? { href: `/option-chain?index=${encodeURIComponent(index.symbol)}`, label: `${index.label} option chain ›` } : null;
}
/**
 * T-2907 (live 5 Nov 12:03: /charts?symbol=NIFTY&tf=5minute opened on 15 minutes): the timeframe a plain Charts link asks
 * for (?tf=, read by the one link reader's words: 5minute, 5m, 15, 1h, day), or null when it names none the chart draws.
 * An alert link carries its own (parseAlertChartLink).
 */
export function chartLinkTimeframe(search) {
  const q = new URLSearchParams(search || '');
  return q.get('at') ? null : linkTimeframe(q.get('tf'));
}
/** The replayed idea's levels as idea-group lines, titled REPLAY so they never pass for a live idea. */
export function replayLines(link) {
  if (!link) return [];
  return [['entry', 'REPLAY ENTRY', 'dec', 0], ['stop', 'REPLAY STOP', 'crit', 2], ['t1', 'REPLAY T1', 'ok', 2], ['t2', 'REPLAY T2', 'ok', 2]]
    .filter(([k]) => link[k] !== null).map(([k, title, tone, style]) => ({ id: `replay:${k}`, group: 'idea', title: `${title} ${link[k]}`, price: link[k], color: chartColor(tone), lineWidth: 1, lineStyle: style }));
}
export function replayNote(link) {
  const when = `${istDateWeekday(link.at * 1000)}, ${istClock(link.at * 1000)}`;   // the one IST format: "Wed 4 Nov, 10:22"
  const what = String(link.what).toLowerCase().replace(/_/g, ' ');
  const contract = link.contract ? `${link.contract}${link.strike !== null ? ` (strike ${link.strike}${link.optionType ? ` ${link.optionType}` : ''}${link.expiry ? `, expiry ${link.expiry}` : ''})` : ''} on ${link.symbol}` : link.symbol;
  return `${provenanceLabel("REPLAY", "market")} · ${contract} ${what} at ${when} IST (the chart is centred there and the candle is marked; dashed REPLAY lines are the idea's levels)`;
}
