import {ageLabel, dayWords, istClock as formatIstClock} from '@/lib/ist-format';
import {isIsoDay} from '@/lib/market-calendar';
// T-392 Market insight ("context first, then questions"): pure functions behind the band, the five questions and
// the request plan. No React, no fetch. Every number is Kite-derived (Insight data :8004) and never counts as
// independent confirmation of Kite. Nothing here approves, sizes or places anything.
import { DASH, isNum, strike as fmtStrike } from './lib/format';
import { BUILDUP_KEYS, OI_ANALYTICS_PCR_WINDOW, SYMBOLS, buildupLabel, dataState, pcrWindowLabel, windowWords } from './lib/labels';

// ── structure ───────────────────────────────────────────────────────────────────────────────────────────────────────
// T-608: `short` is the visible tab label (every question fits as a button, no sideways rail); the full question stays
// in the accessible name and the tooltip.
export const QUESTIONS = [
  { id: 'q1', title: 'Where is open interest concentrated?', short: 'OI concentration', sub: 'largest OI per side, by strike' },
  { id: 'q2', title: 'Who is building positions?', short: 'Who is building', sub: 'build-up near the money, flow' },
  { id: 'q3', title: 'What does it cost, and how volatile is it?', short: 'Premium & volatility', sub: 'premium, model IV by strike' },
  // T-895: "What do the rules read?" (q4) merged into Reference: unvalidated rule readings are reference, not a main answer
  { id: 'ref', title: 'What do the rules read? Reference', short: 'Rules · Reference', sub: 'rule readings (unvalidated), radar, flow' },
];
export const QUESTION_IDS = QUESTIONS.map(q => q.id);
const QUESTION_ALIAS = { q4: 'ref' };   // old deep links to the rules question land on Reference

/** Chart drawers: nothing inside is created, and no chart / candle request is made, until the drawer is opened. */
export const DRAWERS = {
  // T-2507 L (owner 31 Oct: a wall of 11 tool buttons, many in jargon): `short` is the plain button word on the face; the
  // title and description (the drawer) may use the terms. TOOLS below says which three are buttons and which sit in
  // "More tools". Retired: "OI table" (the Positions by strike drawer holds that table) and "Index chart" (Charts owns it).
  oi: { q: 'q1', short: 'Positions over time', icon: '▤', title: 'Intraday OI timeline and strike OI chart', from: 'Call vs put OI analytics',
    desc: 'Put OI, call OI and spot through the day, and OI by strike. Picked in the Option charts area.' },
  lab: { q: 'q2', short: 'Build-up by strike', icon: '◎', title: 'Strike build-up lab', from: 'Strike buildup lab', desc: 'OI change % vs price change % per strike, with play. Loaded only when opened.' },
  smartOi: { q: 'q2', short: 'Position flow through the day', icon: '▤', title: 'Smart OI trends', from: 'Smart OI trends', desc: 'OHLC with the Smart OI flow, OI change and PCR through the day. Loaded only when opened.' },
  pvo: { q: 'q3', short: 'Price vs positions', icon: '▤', title: 'Price vs OI for a strike', from: 'Price vs OI matrix', desc: 'CE and PE price vs OI, straddle and strike PCR through the day. Loaded only when opened.' },
  optionChart: { q: 'q3', short: 'Option chart', icon: '▤', title: '5-minute option chart', from: 'Option chart', desc: 'Option candles with OTT and ADX/DMI. Picked in the Option charts area.' },
  // T-2507 (design 8.2: Rules / reference leave the card grid): the rule readings, cut-offs and flow folds, on request
  rules: { q: 'ref', short: 'Rules and reference', icon: '?', title: 'Rules and reference', from: 'Rules · Reference',
    desc: 'Rule readings near the price, their untested cut-offs and the reference. Drawn when opened.' },
};

/** Owner 16 Nov 2026: the big tables are too much data for a popup and are never opened from a card: they sit in ONE
 *  fixed full-width section after every card of the page, always shown (InsightScreen TablesSection), in this order. */
export const BIG_TABLES = Object.freeze([
  Object.freeze({ id: 'chain', title: 'Option chain', from: 'Option chain matrix', desc: 'Calls left, strike in the middle, puts right; pick the strikes and the columns.',
    shape: Object.freeze({ cols: 7, textCols: 0 }) }),
  Object.freeze({ id: 'matrix', title: 'Every strike near the price', from: 'Live ATM ± 2 signals & matrix', desc: 'The five strikes near the price, their patterns and the 5-minute chart buttons.',
    shape: Object.freeze({ cols: 7, textCols: 3 }) }),
  Object.freeze({ id: 'confluence', title: 'Where readings agree', from: 'Option confluence (ATM ± 2)', desc: 'Per strike, where the readings agree, and the corridor summary (not yet tested on past data).',
    shape: Object.freeze({ cols: 5, textCols: 0 }) }),
]);

/** T-3681: `shape` = what each table draws in the section (columns, and how many hold running text), so packSpans
 *  gives it half or the full width: the chain shows one column group (at most 3 a side + strike), the near-price matrix
 *  has three text columns, the agreement table its compact 5 columns. */
/** T-3681 (owner 16 Nov 2026): the strikes the option chain table shows, ATM ± 2 by default; the viewer may widen it. */
export const STRIKE_WINDOWS = Object.freeze([[2, 'ATM ± 2'], [5, '± 5'], [10, '± 10'], ['ALL', 'All']]);
export const DEFAULT_STRIKE_WINDOW = 2;

/** T-3681: the option chain table's column groups, one shown at a time (calls mirrored left of the strike, puts right).
 *  `cols` = the columns of one side, listed from the strike outwards. */
export const COLUMN_GROUPS = Object.freeze([
  Object.freeze({ id: 'prices', label: 'Prices', cols: Object.freeze([['ltp', 'Price'], ['chg', 'Change %'], ['iv', 'Model IV']]) }),
  Object.freeze({ id: 'oi', label: 'Positions (OI)', cols: Object.freeze([['oi', 'OI'], ['oiChg', 'OI change'], ['oiChgPct', 'OI change %']]) }),
  Object.freeze({ id: 'flow', label: 'Flow', cols: Object.freeze([['vol', 'Volume'], ['buildup', 'Build-up']]) }),
]);
export const columnGroup = id => COLUMN_GROUPS.find(g => g.id === id) || COLUMN_GROUPS[0];

/**
 * T-3681 (owner 16 Nov 2026: "half width where the content fits, full width only when needed"): a table or chart takes
 * half the area when its content fits there, the full width when it needs the room. A table fits half when it has at
 * most HALF_FIT.cols columns and at most HALF_FIT.textCols columns of running text (a text column needs a card's width,
 * layout cardMinW). A chart says `wide` when it needs the room. A half item with no half partner takes the full width,
 * so no hole is left beside it. Returns 'half' | 'full' per item, in order.
 */
export const HALF_FIT = Object.freeze({ cols: 7, textCols: 1 });
export const fitsHalf = ({ cols = 0, textCols = 0, wide = false } = {}) => !wide && cols <= HALF_FIT.cols && textCols <= HALF_FIT.textCols;
export function packSpans(items) {
  const fits = (items || []).map(fitsHalf);
  const halves = fits.filter(Boolean).length;
  return fits.map(f => (f && halves >= 2 ? 'half' : 'full'));
}

/** The expiries the contract catalogue lists for a symbol (nearest first), or [] while it is unread. */
export function expiriesOf(catalogue, symbol) {
  const e = catalogue?.symbols?.[String(symbol || '').toUpperCase()]?.expiries;
  return Array.isArray(e) ? e.filter(x => typeof x === 'string' && isIsoDay(x)) : [];
}

/** T-3983: the expiries the served option chain lists (its `expiry_list`, sorted), only when it is this index's chain. */
export function servedExpiries(chain, symbol) {
  if (!chain || String(chain.symbol || '').toUpperCase() !== String(symbol || '').toUpperCase()) return [];
  const e = Array.isArray(chain.expiry_list) ? chain.expiry_list : [];
  return [...new Set(e.filter(x => typeof x === 'string' && isIsoDay(x)))].sort();
}

/** T-2507 L: the Find a contract card's tools: two buttons in plain words (these drawers), the rest
 *  behind one "More tools" menu (T-3663: the two charts left the tools for the chart area, CHART_ROWS). The big tables are not tools: they are the page's own section (BIG_TABLES). */
export const TOOLS = Object.freeze({ main: Object.freeze(['lab', 'pvo']),
  more: Object.freeze(['smartOi', 'rules']) });

/** T-3681 (owner 16 Nov 2026): the charts share ONE chart area, a full-width row after every card next to the Option
 *  tables section (layout.json grid.fullRow; components/ui/CardGrid FullRowCard), with a picker: the viewer shows one
 *  chart or several (side by side when they fit half, packSpans). Drawer id -> the area's card id. `CHARTS` = the
 *  picker's charts in order; `wide` when a chart needs the full width (the option chart's candles and strike list). */
export const CHART_AREA = 'option-chart';
export const CHART_ROWS = Object.freeze({ oi: CHART_AREA, optionChart: CHART_AREA });
export const CHARTS = Object.freeze([Object.freeze({ id: 'oi', wide: false }), Object.freeze({ id: 'optionChart', wide: true })]);
export const DEFAULT_CHARTS = Object.freeze(['oi']);
/** The picked charts after a press on `id` (in picker order). Pressing a picked chart unpicks it unless it is the last
 *  one: one chart is always shown. `only` = pick that chart (a strike's chart button asks for the option chart). */
export function toggleChart(picked, id, { only = false } = {}) {
  const cur = (picked || DEFAULT_CHARTS).filter(x => CHARTS.some(c => c.id === x));
  if (cur.includes(id)) return only || cur.length === 1 ? cur : cur.filter(x => x !== id);
  return CHARTS.map(c => c.id).filter(x => x === id || cur.includes(x));
}

// T-1394 (spec 6.4): every question is a card on the one screen (Liquidity and cost, Rules · Reference included), so the
// data those cards draw is read with the band; before, it was read only while its question tab was open and the cards
// stayed on "Loading option chain…" / without decision data
const BAND = ['market/session', 'oi/analytics', 'signals/atm-signals', 'signals/smart-money', 'context-config', 'market/option-chain', 'signals/decision'];
const BY_QUESTION = { q1: [], q2: [], q3: [], ref: [] };
const BY_DRAWER = {
  oi: [], rules: [],
  lab: ['buildup-lab/dates', 'buildup-lab/strikes', 'buildup-lab/timeline'],
  smartOi: ['smart-oi/dates', 'smart-oi/trend'],
  pvo: ['price-vs-oi/dates', 'price-vs-oi/data'],
  optionChart: ['option-chart/active-strikes', 'option-chart/candles'],
};

/** What the page polls for this question and drawer (the band always; question data only for the open question). */
export function requestPlan({ q, drawer, drawers = [] } = {}) {
  const set = new Set(BAND);
  for (const e of BY_QUESTION[QUESTION_ALIAS[q] || q] || []) set.add(e);
  for (const d of [drawer, ...drawers]) for (const e of (d && BY_DRAWER[d]) || []) set.add(e);   // T-1666: every open (stacked) drawer
  return set;
}

// ── deep link ───────────────────────────────────────────────────────────────────────────────────────────────────────
/** ?index=NIFTY&q=q3&strike=25200CE (the desk's "Open in Market insight" link, design section 8). */
export function parseDeepLink(params) {
  const get = k => (params && typeof params.get === 'function' ? params.get(k) : params?.[k]) || '';
  const index = String(get('index')).toUpperCase();
  const q = String(get('q')).toLowerCase();
  const m = /^(\d+(?:\.\d+)?)(CE|PE)$/i.exec(String(get('strike')).trim());
  const okIndex = SYMBOLS.includes(index) ? index : null;   // T-3799: every index of the one list, not four
  // T-1062: an alert's moment in Price vs OI (view=pvo&index=&date=YYYY-MM-DD&strike=23150[CE]&at=HH:MM)
  const date = String(get('date')), at = String(get('at')), k = /^(\d+(?:\.\d+)?)/.exec(String(get('strike')).trim());
  const pvo = String(get('view')).toLowerCase() === 'pvo' && okIndex
    ? { date: /^\d{4}-\d{2}-\d{2}$/.test(date) ? date : null, at: /^\d{2}:\d{2}$/.test(at) ? at : null, strike: k ? Number(k[1]) : null }
    : null;
  return {
    index: okIndex,
    q: QUESTION_IDS.includes(q) ? q : QUESTION_ALIAS[q] || null,
    strike: m ? { strike: Number(m[1]), type: m[2].toUpperCase() } : null,
    pvo,
  };
}

// ── dates ───────────────────────────────────────────────────────────────────────────────────────────────────────────
// T-2507 wave 1 (audit M3): the calendar (session days, expiry, trading sessions) is lib/market-calendar.js; only this
// page's short date words stay here.
const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
export const shortDate = iso => (isIsoDay(iso) ? `${iso.slice(8, 10)} ${MON[Number(iso.slice(5, 7)) - 1]}` : DASH);
/** UI WP-2 (spec OC10): an expiry as its day, "Tue 17 Nov" (the one day format, lib/ist-format dayWords; never
 *  2026-11-17); the raw value when it is not a day. */
export const expiryDay = iso => (iso ? dayWords(iso) || String(iso) : DASH);

const DEMO = /DEMO|SIMULAT|REPLAY|MOCK|TEST|FIXTURE/i;
export const isDemoSource = src => Boolean(src && DEMO.test(String(src)));

/** The panel verdict with the ONE shared stale limit (null = limit not loaded: never shown as LIVE). */
export function cardState(q, { session, now, staleAfter }) {
  return dataState({ data: q?.data, error: q?.error, loading: q?.loading, session, now, staleAfter: staleAfter ?? null });
}

/** HH:MM IST of an ISO stamp (null when the stamp is missing or unreadable). */
export function istClock(stamp) {
  return formatIstClock(stamp) || null;
}

/**
 * T-895 freshness chip: a glyph, a word and the age, so a block never reads fresh or stale from colour alone. Built from the
 * shared data state (labels.js dataState, the ONE stale limit). CLOSED names the payload's own stamp ("as of 10:04"), never a
 * constant close time (audit P3). `ageing` (more than half the stale limit) is presentation only, not a trading rule.
 */
export function freshChip(st, data, { staleAfter = null } = {}) {
  const age = st && isNum(st.age) ? ageLabel(st.age) : '';
  const title = st ? (st.title || [st.label, st.detail].filter(Boolean).join(' · ')) : '';
  const chip = (state, glyph, word, tail = '') => ({ state, title, text: `${glyph} ${word}${tail ? ` ${tail}` : ''}` });
  if (!st || st.kind === 'LOADING') return chip('LOADING', '◌', 'LOADING');
  if (st.kind === 'LIVE') {
    if (!isNum(st.age)) {
      // T-1992: only the indices answer that carries breadth must not label a missing breadth timestamp LIVE.
      // Other question cards keep their source state: their data can be live even when this API has no age field.
      if (data && typeof data === 'object' && data.breadth != null) return chip('UNCHECKED', '?', 'TIME UNKNOWN', '· source time not reported');
      return chip('LIVE', '●', 'LIVE');
    }
    return { ...chip('LIVE', '●', 'LIVE', age), ageing: isNum(staleAfter) && st.age > staleAfter / 2 };
  }
  // owner 16 Nov 2026 (one icon set): the freshness glyphs are one geometric set (● live, ◐ stale, ◷ closed, ○ unavailable)
  if (st.kind === 'STALE') return chip('STALE', '◐', st.label === 'Not live' ? 'NOT LIVE' : 'STALE', age);
  if (st.kind === 'CLOSED') {
    const clock = istClock(data?.snapshot_last || data?.timestamp);
    return chip('CLOSED', '◷', 'CLOSED', clock ? `· as of ${clock}` : '· last session’s values');
  }
  if (st.kind === 'UNCHECKED') return chip('UNCHECKED', '?', 'UNCHECKED', age);
  if (st.kind === 'UNAVAILABLE') return chip('UNAVAILABLE', '○', 'UNAVAILABLE');
  return chip('NA', '◌', 'N/A');
}

// ── units ───────────────────────────────────────────────────────────────────────────────────────────────────────────
/** OI / volume in UNITS (Kite) -> lots (units ÷ lot size, NSE contract = lot). null when the lot size is unknown. */
export function toLots(units, lotSize) {
  return isNum(units) && isNum(lotSize) && lotSize > 0 ? Math.round(units / lotSize) : null;
}
export const lotsText = (units, lotSize) => { const l = toLots(units, lotSize); return l === null ? 'lots n/a' : `${l.toLocaleString('en-IN')} lots`; };

export function atmEntry(atm, symbol) {
  const list = Array.isArray(atm?.data) ? atm.data : [];
  return list.find(e => e?.symbol === symbol) || null;
}

export function lotSizeOf({ entry, chain, decision, catalogue, symbol }) {
  const listed = catalogue?.symbols?.[symbol];
  if (listed?.state === 'FRESH' && isNum(listed.lot_size) && listed.lot_size > 0) return listed.lot_size;
  for (const v of [entry?.lot_size, chain?.lot_size, decision?.lot_size]) if (isNum(v) && v > 0) return v;
  return null;
}

// ── band ────────────────────────────────────────────────────────────────────────────────────────────────────────────
export function pcrWindows(entry, oi) {
  const c = entry?.atm_corridor_summary || {};
  const key = c.corridor_pcr_window ? String(c.corridor_pcr_window).replace(' strikes', '') : null;
  return {
    corridor: isNum(c.corridor_pcr) ? c.corridor_pcr : null,
    corridorWindow: key ? `${pcrWindowLabel(key)} corridor` : 'corridor window not reported',
    recorded: isNum(oi?.pcr) ? oi.pcr : null,
    recordedWindow: OI_ANALYTICS_PCR_WINDOW,
    // T-2857: the same two windows in plain words (the KPI drawer)
    corridorWords: windowWords(key), recordedWords: windowWords('ALL_RECORDED'),
  };
}

/** T-895: one glyph per build-up class (shape, not colour), with its word in the legend and the cell. */
export const BUILDUP_GLYPH = { LONG_BUILDUP: '◆', SHORT_BUILDUP: '▼', SHORT_COVERING: '◇', LONG_UNWINDING: '△', UNCLASSIFIED: '□' };
export const BUILDUP_WORD = { LONG_BUILDUP: 'Long build-up', SHORT_BUILDUP: 'Short build-up', SHORT_COVERING: 'Short covering', LONG_UNWINDING: 'Long unwinding', UNCLASSIFIED: 'Unclassified' };

export const BUILDUP_ORDER = [...BUILDUP_KEYS, 'UNCLASSIFIED'];

/** Build-up counts per side over the ATM ±2 matrix, as the service classed them (no cherry-picking, must-fix 4). */
export function buildupCounts(entry) {
  const rows = (Array.isArray(entry?.strikes_matrix) ? [...entry.strikes_matrix] : []).sort((a, b) => a.strike - b.strike);
  const blank = () => Object.fromEntries(BUILDUP_ORDER.map(k => [k, []]));
  const ce = blank(), pe = blank();
  for (const r of rows) {
    const c = BUILDUP_KEYS.includes(r?.call?.buildup) ? r.call.buildup : 'UNCLASSIFIED';
    const p = BUILDUP_KEYS.includes(r?.put?.buildup) ? r.put.buildup : 'UNCLASSIFIED';
    ce[c].push(r.strike); pe[p].push(r.strike);
  }
  return { ce, pe, strikes: rows.length };
}

export function countsWords(side) {
  return BUILDUP_ORDER.filter(k => side[k].length)
    .map(k => `${side[k].length} ${(k === 'UNCLASSIFIED' ? 'unclassified' : buildupLabel(k).name.toLowerCase())} (${side[k].map(fmtStrike).join(', ')})`).join(', ') || 'none';
}

// ── Q3 the contract's chain leg ────────────────────────────────────────────────────────────────────────────────────────────────────
export function chainLeg(chain, strike, type) {
  const row = (chain?.strikes || []).find(r => r?.strikePrice === strike);
  return row ? row[type] || null : null;
}


/**
 * T-1139 (owner 20 Oct: "insight page has lot of flicker issues"): the same rule for the other panels. A refresh whose
 * main list (OI strikes, ATM signal rows, option-chain strikes) comes back empty keeps the last good payload of the SAME
 * key (symbol), marked with refresh_gap, instead of collapsing the panel until the next good refresh.
 */
export function keepLastList(prev, next, listKey) {
  if (!next || typeof next !== 'object' || !prev || typeof prev !== 'object') return next;
  const had = Array.isArray(prev[listKey]) && prev[listKey].length > 0;
  const has = Array.isArray(next[listKey]) && next[listKey].length > 0;
  return had && !has ? { ...prev, refresh_gap: `${listKey} came back empty: last values kept` } : next;
}
