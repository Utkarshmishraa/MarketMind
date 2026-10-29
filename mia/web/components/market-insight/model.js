import {ageLabel, istClock as formatIstClock, istDateKey} from '@/lib/ist-format';
import {previousSessionDay} from '@/components/dashboard/schedule';
// T-392 Market insight ("context first, then questions"): pure functions behind the band, the five questions and
// the request plan. No React, no fetch. Every number is Kite-derived (Insight data :8004) and never counts as
// independent confirmation of Kite. Nothing here approves, sizes or places anything.
import { DASH, isNum, lakhs, price, signed, strike as fmtStrike } from './lib/format';
import { BUILDUP_KEYS, OI_ANALYTICS_PCR_WINDOW, buildupLabel, dataState, pcrWindowLabel } from './lib/labels';

// ── structure ───────────────────────────────────────────────────────────────────────────────────────────────────────
// T-608: `short` is the visible tab label (every question fits as a button, no sideways rail); the full question stays
// in the accessible name and the tooltip.
export const QUESTIONS = [
  { id: 'q1', title: 'Where is open interest concentrated?', short: 'OI concentration', sub: 'largest OI per side, by strike' },
  { id: 'q2', title: 'Who is building positions?', short: 'Who is building', sub: 'build-up near the money, flow' },
  { id: 'q3', title: 'Is it liquid, and what does it cost?', short: 'Liquidity & cost', sub: 'bid/ask, spread per lot, lots' },
  { id: 'q5', title: 'How is the index moving?', short: 'Index move', sub: 'numbers first; chart on request' },
  // T-895: "What do the rules read?" (q4) merged into Reference: unvalidated rule readings are reference, not a main answer
  { id: 'ref', title: 'What do the rules read? Reference', short: 'Rules · Reference', sub: 'rule readings (unvalidated), radar, flow' },
];
export const QUESTION_IDS = QUESTIONS.map(q => q.id);
const QUESTION_ALIAS = { q4: 'ref' };   // old deep links to the rules question land on Reference

/** Chart drawers: nothing inside is created, and no chart / candle request is made, until the drawer is opened. */
export const DRAWERS = {
  oi: { q: 'q1', short: 'OI timeline', icon: '▤', title: 'Intraday OI timeline and strike OI chart', from: 'Call vs put OI analytics',
    desc: 'Put OI, call OI and spot through the day, and OI by strike. Drawn from the OI payload already loaded; not drawn until you open it.' },
  oiTable: { q: 'q1', short: 'OI table', icon: '▦', title: 'Open interest by strike (table)', from: 'Call vs put OI analytics, Option chain matrix', label: 'Open table',
    desc: 'OI and ΔOI per strike in lakh units and lots, ATM ±4 / ±10 / ±20. Drawn from the OI payload already loaded.' },
  lab: { q: 'q2', short: 'Build-up lab', icon: '◎', title: 'Strike build-up lab', from: 'Strike buildup lab', desc: 'OI change % vs price change % per strike, with play. Loaded only when opened.' },
  smartOi: { q: 'q2', short: 'Smart OI trends', icon: '▤', title: 'Smart OI trends', from: 'Smart OI trends', desc: 'OHLC with the Smart OI flow, OI change and PCR through the day. Loaded only when opened.' },
  pvo: { q: 'q3', short: 'Price vs OI', icon: '▤', title: 'Price vs OI for a strike', from: 'Price vs OI matrix', desc: 'CE and PE price vs OI, straddle and strike PCR through the day. Loaded only when opened.' },
  optionChart: { q: 'q3', short: 'Option chart', icon: '▤', title: '5-minute option chart', from: 'Option chart', desc: 'Option candles with OTT and ADX/DMI. Loaded only when opened.' },
  matrix: { q: 'ref', short: 'ATM ±2 matrix', icon: '▦', title: 'Full ATM ±2 signals matrix', from: 'Live ATM ± 2 signals & matrix', desc: 'Every strike, filters and the 5-minute chart buttons. Opened on request.' },
  indexChart: { q: 'q5', short: 'Index chart', icon: '▤', title: 'Index chart', from: 'Index chart', desc: 'Index candles at 1/3/5/15 minutes. Loaded only when opened.' },
  // T-608: the two wide reference tables open as drawers, so the question panel never scrolls sideways
  chain: { q: 'q3', short: 'Full chain', icon: '▦', title: 'Full option chain', from: 'Option chain matrix', label: 'Open table',
    desc: 'Every strike of the loaded chain, calls and puts. Drawn from the chain payload already loaded; opened on request.' },
  confluence: { q: 'ref', short: 'Confluence', icon: '▦', title: 'Option confluence (ATM ±2)', from: 'Option confluence (ATM ± 2)', label: 'Open table',
    desc: 'Per-strike confluence matrix and the corridor summary (uncalibrated). Loaded only when opened.' },
};

/** Endpoints that draw a chart (candles or a time series): never requested before their drawer is open. */
export const CHART_ENDPOINTS = ['smart-oi/trend', 'smart-oi/dates', 'option-chart/candles', 'option-chart/active-strikes',
  'buildup-lab/strikes', 'buildup-lab/timeline', 'buildup-lab/dates', 'price-vs-oi/data', 'price-vs-oi/dates'];

// T-1394 (spec 6.4): every question is a card on the one screen (Liquidity and cost, Rules · Reference included), so the
// data those cards draw is read with the band; before, it was read only while its question tab was open and the cards
// stayed on "Loading option chain…" / without decision data
const BAND = ['market/session', 'oi/analytics', 'signals/atm-signals', 'signals/smart-money', 'context-config', 'market/option-chain', 'signals/decision'];
const BY_QUESTION = { q1: [], q2: [], q3: [], q5: [], ref: [] };
const BY_DRAWER = {
  oi: [], oiTable: [], matrix: [],
  lab: ['buildup-lab/dates', 'buildup-lab/strikes', 'buildup-lab/timeline'],
  smartOi: ['smart-oi/dates', 'smart-oi/trend'],
  pvo: ['price-vs-oi/dates', 'price-vs-oi/data'],
  optionChart: ['option-chart/active-strikes', 'option-chart/candles'],
  indexChart: ['smart-oi/trend'],
  chain: ['market/option-chain'],
  confluence: ['confluence'],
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
  const okIndex = ['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY'].includes(index) ? index : null;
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

// ── dates, holidays, expiry ─────────────────────────────────────────────────────────────────────────────────────────
const DAY = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const isIso = v => typeof v === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(v);
const utc = iso => new Date(`${iso}T00:00:00Z`);
export const addDays = (iso, n) => { const d = utc(iso); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10); };
export const dayLabel = iso => (isIso(iso) ? `${DAY[utc(iso).getUTCDay()]} ${utc(iso).getUTCDate()} ${MON[utc(iso).getUTCMonth()]}` : DASH);
export const shortDate = iso => (isIso(iso) ? `${String(utc(iso).getUTCDate()).padStart(2, '0')} ${MON[utc(iso).getUTCMonth()]}` : DASH);
// T-1652: whether a day is a session is the server schedule reader's answer (`days`: ISO date -> OPEN | WEEKEND |
// HOLIDAY | SPECIAL_PENDING, config/session_days.json written by mia/market_schedule.py), so a served special session
// (Muhurat Sun 8 Nov 2026) is a session and this file holds no weekday / holiday rule. A day the map does not cover is
// unknown: the walk stops and the count is null (shown as n/a), never a guess.
const dayState = (days, iso) => (days && typeof days === 'object' && typeof days[iso] === 'string' ? days[iso] : null);
export const isTradingDay = (iso, days) => isIso(iso) && dayState(days, iso) === 'OPEN';

/** IST calendar date of an ISO stamp. */
export function istDate(stamp) {
  return istDateKey(stamp);
}

/** The shared schedule walk: Market Insight uses the server's session-day answers, never a weekday guess. */
export const previousTradingDay = previousSessionDay;

/** Trading sessions from `from` to `to`, both included (today counts while it is a trading day); null when the
 *  reader's day answers do not cover every day of the span. */
export function tradingSessions(from, to, days) {
  if (!isIso(from) || !isIso(to) || !days || to < from) return null;
  let n = 0;
  for (let d = from, i = 0; d <= to && i < 400; d = addDays(d, 1), i += 1) {
    const state = dayState(days, d);
    if (state === null) return null;
    if (state === 'OPEN') n += 1;
  }
  return n;
}

/**
 * Expiry as Kite lists it (the contract's real date; never inferred from a weekday rule, instruments.yaml) with the
 * holiday it was moved for: when the next calendar day is an exchange holiday (the reader's HOLIDAY: a weekday that is
 * not a session), the series expires on the previous trading day (NSE/FAOP/68747, design section 16: Mon 19 Oct
 * because 20 Oct is a holiday). `sessionDays`: the reader's day answers (config route `session_days`).
 */
export function expiryInfo({ expiry, today, sessionDays, nextExpiry = null }) {
  if (!isIso(expiry)) return { known: false, reason: 'expiry not in the Insight payload' };
  const covered = dayState(sessionDays, expiry) !== null;
  const next = addDays(expiry, 1);
  const shift = covered && dayState(sessionDays, next) === 'HOLIDAY' ? { holiday: next, label: dayLabel(next) } : null;
  const sessionsLeft = covered && isIso(today) ? tradingSessions(today, expiry, sessionDays) : null;
  return {
    known: true, date: expiry, label: dayLabel(expiry), isExpiryDay: today === expiry, shift, sessionsLeft,
    holidaysKnown: covered,
    holidaysReason: !covered ? `the verified session calendar does not cover ${expiry} (session_days.json)`
      : sessionsLeft === null && isIso(today) ? `the verified session calendar does not cover every day from ${today}`
        : sessionsLeft === null ? "today's date is not known" : '',
    next: isIso(nextExpiry) ? { date: nextExpiry, label: dayLabel(nextExpiry) } : null,
  };
}

/** The next listed expiry after `expiry`, from any loaded payload that lists expiries (never invented). */
export function nextListedExpiry(expiry, ...lists) {
  const all = lists.flat().filter(isIso).sort();
  return all.find(d => d > expiry) || null;
}

// ── session, freshness, source ──────────────────────────────────────────────────────────────────────────────────────
/** Spot frozen 15:15-15:35 (closing auction): the service's session flag, the times from session_schedule.yaml. */
export function frozenInfo(session, schedule) {
  const frozen = Boolean(session?.index_frozen);
  const f = schedule?.index_frozen, fo = schedule?.fo_continuous, instant = schedule?.expiry_instant;
  const parts = [`Index spot is frozen${f ? ` from ${f[0]} to ${f[1]}` : ''} (closing auction).`, 'Spot-based values are not available during this window.'];
  if (instant || fo) parts.push(`The expiring series settles on the ${instant || 'official'} index close${fo ? `; options trade to ${fo[1]}` : ''}.`);
  return { frozen, text: parts.join(' '), since: f ? f[0] : null };
}

const DEMO = /DEMO|SIMULAT|REPLAY|MOCK|TEST|FIXTURE/i;
export const isDemoSource = src => Boolean(src && DEMO.test(String(src)));

/** The panel verdict with the ONE shared stale limit (null = limit not loaded: never shown as LIVE). */
export function cardState(q, { session, now, staleAfter }) {
  return dataState({ data: q?.data, error: q?.error, loading: q?.loading, session, now, staleAfter: staleAfter ?? null });
}

/**
 * T-2233 (live 29 Oct: "NIFTY today" read "TIME UNKNOWN · source time not reported"): the index feed carries its source
 * time per index row (`timestamp`) and in the Orchestrator's `orchestrator.observed_at`, never at the top level where the
 * shared data state looks (snapshot_last / timestamp). Lift the shown index's own row time (else the observation time)
 * to the top so the card states its age; a payload that already has a top-level stamp is left as it is.
 */
export function indicesWithSourceTime(query, symbol) {
  const d = query?.data;
  if (!d || typeof d !== 'object' || d.snapshot_last || d.timestamp) return query;
  const row = (d.indices || []).find(r => r?.symbol === symbol);
  const stamp = row?.timestamp || d.orchestrator?.observed_at || null;
  return stamp ? { ...query, data: { ...d, timestamp: stamp } } : query;
}

/** The age beside a state pill: "30 s", or a clear source-time note for an unstamped live payload. */
export function ageText(st) {
  if (!st) return '';
  if (isNum(st.age)) return fmtAge(st.age);
  return st.kind === 'LIVE' ? 'time not reported by source' : '';
}

/** 42 -> "42 s", 600 -> "10 min", 30734 -> "8 h 32 min". */
export function fmtAge(sec) {
  return isNum(sec) ? ageLabel(sec) : DASH;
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
  const age = st && isNum(st.age) ? fmtAge(st.age) : '';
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
  if (st.kind === 'STALE') return chip('STALE', '⏸', st.label === 'Not live' ? 'NOT LIVE' : 'STALE', age);
  if (st.kind === 'CLOSED') {
    const clock = istClock(data?.snapshot_last || data?.timestamp);
    return chip('CLOSED', '◷', 'CLOSED', clock ? `· as of ${clock}` : '· time n/a');
  }
  if (st.kind === 'UNCHECKED') return chip('UNCHECKED', '?', 'UNCHECKED', age);
  if (st.kind === 'UNAVAILABLE') return chip('UNAVAILABLE', '✕', 'UNAVAILABLE');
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
  };
}

/** The largest put and call OI strikes, with runner-up, margin, WEAK (the service's flag) and the distance from spot. */
export function wallsSummary(oi, { spot, nearWallPct = null, frozen = false } = {}) {
  const w = oi?.walls;
  if (!w) return null;
  const side = (k, type) => {
    const strike = w[`${k}_strike`];
    if (!isNum(strike)) return null;
    const distance = !frozen && isNum(spot) ? Math.round((strike - spot) * 100) / 100 : null;
    const pctAway = distance !== null && spot ? Math.abs(distance) / spot * 100 : null;
    return {
      type, strike, oi: w[`${k}_oi`], runnerUp: w[`${k}_runner_up_strike`], margin: w[`${k}_margin_pct`],
      strength: w[`${k}_strength`] || null, weak: String(w[`${k}_strength`] || '').toUpperCase() === 'WEAK',
      distance, near: pctAway !== null && isNum(nearWallPct) ? pctAway <= nearWallPct : null,
    };
  };
  return { put: side('support', 'PE'), call: side('resistance', 'CE'), rangePts: w.wall_range_pts ?? null, caveat: w.caveat || null };
}

/** T-895: one glyph per build-up class (shape, not colour), with its word in the legend and the cell. */
export const BUILDUP_GLYPH = { LONG_BUILDUP: '◆', SHORT_BUILDUP: '▼', SHORT_COVERING: '◇', LONG_UNWINDING: '△', UNCLASSIFIED: '□' };
export const BUILDUP_WORD = { LONG_BUILDUP: 'Long build-up', SHORT_BUILDUP: 'Short build-up', SHORT_COVERING: 'Short covering', LONG_UNWINDING: 'Long unwinding', UNCLASSIFIED: 'Unclassified' };

const SHORT = { LONG_BUILDUP: 'LB', SHORT_BUILDUP: 'SB', SHORT_COVERING: 'SC', LONG_UNWINDING: 'LU', UNCLASSIFIED: 'UN' };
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

export function countsShort(side) {
  return BUILDUP_ORDER.filter(k => side[k].length).map(k => `${SHORT[k]} ${side[k].length}`).join(' · ') || 'none';
}
export function countsWords(side) {
  return BUILDUP_ORDER.filter(k => side[k].length)
    .map(k => `${side[k].length} ${(k === 'UNCLASSIFIED' ? 'unclassified' : buildupLabel(k).name.toLowerCase())} (${side[k].map(fmtStrike).join(', ')})`).join(', ') || 'none';
}

// ── Q3 liquidity ────────────────────────────────────────────────────────────────────────────────────────────────────
export function chainLeg(chain, strike, type) {
  const row = (chain?.strikes || []).find(r => r?.strikePrice === strike);
  return row ? row[type] || null : null;
}

/** ATM ±2 for CE and PE from the chain, plus a deep-linked contract outside that window (should-fix 1). */
export function pickerContracts(chain, extra) {
  const rows = Array.isArray(chain?.strikes) ? chain.strikes : [];
  const atm = chain?.atm_strike;
  const i = rows.findIndex(r => r.strikePrice === atm);
  const near = i < 0 ? [] : rows.slice(Math.max(0, i - 2), i + 3).map(r => r.strikePrice);
  const list = [];
  for (const type of ['CE', 'PE']) for (const k of near) list.push({ strike: k, type, atm: k === atm, linked: false });
  if (extra && !list.some(c => c.strike === extra.strike && c.type === extra.type)) list.push({ ...extra, atm: extra.strike === atm, linked: true });
  return list;
}

export function liquidity(leg, { lotSize, maxSpreadPct }) {
  if (!leg) return null;
  const ltp = isNum(leg.lastPrice) ? leg.lastPrice : null;
  const bid = isNum(leg.bidprice) ? leg.bidprice : isNum(leg.bid) ? leg.bid : null;
  const ask = isNum(leg.askPrice) ? leg.askPrice : isNum(leg.ask) ? leg.ask : null;
  const spread = bid !== null && ask !== null && ask >= bid ? Math.round((ask - bid) * 100) / 100 : null;
  const mid = bid !== null && ask !== null ? (bid + ask) / 2 : ltp;
  const spreadPct = spread !== null && mid ? Math.round((spread / mid) * 10000) / 100 : null;
  return {
    ltp, bid, ask, spread, spreadPct,
    spreadLot: spread !== null && isNum(lotSize) ? Math.round(spread * lotSize * 100) / 100 : null,
    spreadOk: spreadPct !== null && isNum(maxSpreadPct) ? spreadPct <= maxSpreadPct : null,
    volume: isNum(leg.totalTradedVolume) ? leg.totalTradedVolume : null, oi: isNum(leg.openInterest) ? leg.openInterest : null,
    oiChange: isNum(leg.changeinOpenInterest) ? leg.changeinOpenInterest : null,
    iv: isNum(leg.impliedVolatility) ? leg.impliedVolatility : null,
    costLot: ltp !== null && isNum(lotSize) ? Math.round(ltp * lotSize * 100) / 100 : null,
    buildup: leg.buildup ?? null,
  };
}

/**
 * T-608 liquidity checks for one contract, from the loaded chain leg and risk.yaml option_quality. Same rules as the
 * Orchestrator: spread % of the bid/ask mid <= max_bid_ask_spread_percent, and volume / OI converted to LOTS (units ÷ lot
 * size) >= min_option_volume / min_option_oi (orchestrator/ideas/risk_gate.py PASS/FAIL; orchestrator/ideas/liquidity.py
 * reads the same limits as lots and calls a miss THIN). A missing input or limit is UNAVAILABLE with its reason, never a
 * pass. `verdict` mirrors liquidity.py on this snapshot: OK, THIN or NO QUOTE. Display only: nothing here gates.
 */
export function liquidityChecks(leg, { lotSize, limits } = {}) {
  const lim = limits || {};
  const maxSpread = isNum(lim.max_bid_ask_spread_percent) ? lim.max_bid_ask_spread_percent : null;
  const minVol = isNum(lim.min_option_volume) ? lim.min_option_volume : null;
  const minOi = isNum(lim.min_option_oi) ? lim.min_option_oi : null;
  const lot = isNum(lotSize) && lotSize > 0 ? lotSize : null;
  const liq = liquidity(leg, { lotSize: lot, maxSpreadPct: maxSpread });
  if (!liq) return null;
  const twoSided = liq.bid !== null && liq.ask !== null && liq.bid > 0 && liq.ask >= liq.bid;
  const spreadPct = twoSided ? Math.round(((liq.ask - liq.bid) / ((liq.ask + liq.bid) / 2)) * 10000) / 100 : null;
  const unavailable = reason => ({ status: 'UNAVAILABLE', reason });
  const spread = maxSpread === null ? { ...unavailable('risk.yaml option_quality.max_bid_ask_spread_percent missing'), value: spreadPct, limit: null }
    : !twoSided ? { ...unavailable(liq.bid === null || liq.ask === null ? 'no bid/ask in this snapshot' : 'no two-sided bid/ask in this snapshot'), value: null, limit: maxSpread }
      : { status: spreadPct <= maxSpread ? 'PASS' : 'FAIL', value: spreadPct, limit: maxSpread };
  const floor = (units, limit, key, word) => {
    const lots = units !== null && lot ? Math.round((units / lot) * 100) / 100 : null;
    if (limit === null) return { ...unavailable(`risk.yaml option_quality.${key} missing`), value: lots, limit: null };
    if (units === null) return { ...unavailable(`${word} missing from this snapshot`), value: null, limit };
    if (!lot) return { ...unavailable('lot size not reported, so units cannot be converted to lots'), value: null, limit };
    return { status: lots >= limit ? 'PASS' : 'FAIL', value: lots, limit };
  };
  const volume = floor(liq.volume, minVol, 'min_option_volume', 'volume');
  const oi = floor(liq.oi, minOi, 'min_option_oi', 'open interest');
  const checks = [spread, volume, oi];
  const verdict = checks.some(c => c.status === 'UNAVAILABLE') ? 'NO QUOTE' : checks.some(c => c.status === 'FAIL') ? 'THIN' : 'OK';
  const atLtp = liq.ltp !== null && lot ? Math.round(liq.ltp * lot * 100) / 100 : null;
  const atAsk = liq.ask !== null && lot ? Math.round(liq.ask * lot * 100) / 100 : null;
  return {
    liq, lotSize: lot, spread, volume, oi, verdict,
    cost: { atLtp, atAsk, askAbove: atLtp !== null && atAsk !== null && atAsk > atLtp ? Math.round((atAsk - atLtp) * 100) / 100 : 0 },
  };
}

/** The largest same-side OI strike relative to a contract (CE: the largest call OI, PE: the largest put OI) and its distance
 * in points beyond the strike. T-898: a fact about where OI sits, never a barrier "in the way". */
export function wallInTheWay(walls, contract) {
  if (!walls || !contract) return null;
  const w = contract.type === 'CE' ? walls.call : walls.put;
  if (!w) return null;
  const pts = contract.type === 'CE' ? w.strike - contract.strike : contract.strike - w.strike;
  return { ...w, pts, ahead: pts >= 0 };
}

// ── answers (facts only, one or two sentences) ──────────────────────────────────────────────────────────────────────
const wallText = w => (w ? `${fmtStrike(w.strike)} (${lakhs(w.oi)}${isNum(w.margin) ? `, margin ${w.margin}% over ${fmtStrike(w.runnerUp)}` : ''}${w.weak ? ': WEAK, it can flip' : ''})` : 'not reported');

export function answerQ1(walls, oi) {
  if (!walls) return 'The Insight data service sent no OI concentration for this index.';
  const parts = [`Put OI is largest at ${wallText(walls.put)} and call OI at ${wallText(walls.call)}.`];
  const rel = (w, name) => (w && w.distance !== null ? `${Math.abs(w.distance)} points ${w.distance >= 0 ? 'under' : 'over'} the ${name} concentration` : null);
  const r = [rel(walls.call, 'call'), rel(walls.put, 'put')].filter(Boolean);
  if (r.length) parts.push(`Spot is ${r.join(' and ')}.`);
  if (isNum(oi?.max_pain)) parts.push(`Max pain ${fmtStrike(oi.max_pain)} (descriptive).`);
  return parts.join(' ');
}

/** T-898 (audit M18): `window` names the same-day window ("since 09:15 today"), never "vs previous session". */
export function answerQ2(counts, window) {
  if (!counts?.strikes) return 'No ATM ±2 build-up rows yet for this index.';
  return `Near the money ${window}: calls ${countsWords(counts.ce)}; puts ${countsWords(counts.pe)}. Consistent with, not proof of, who traded.`;
}

export function answerQ3(symbol, contract, liq) {
  if (!contract) return 'Pick a contract to read its quote.';
  const name = `${symbol} ${fmtStrike(contract.strike)} ${contract.type}`;
  if (!liq) return `${name}: not in the loaded option chain.`;
  const spread = liq.spread === null ? 'spread UNAVAILABLE (no bid/ask in this snapshot)' : `spread ₹${liq.spread.toFixed(2)} (${liq.spreadPct}% of the bid/ask mid)`;
  return `${name}: premium ${liq.ltp === null ? DASH : `₹${price(liq.ltp)}`}, ${spread}, 1 lot ${liq.costLot === null ? 'cost n/a' : `₹${price(liq.costLot)}`}.`;
}

export function answerQ4(entry, decision) {
  const rows = Array.isArray(entry?.strikes_matrix) ? entry.strikes_matrix : [];
  const met = rows.filter(r => r?.signal?.action && r.signal.action !== 'NEUTRAL');
  const ai = isNum(decision?.agreement_index) ? `${Math.round(decision.agreement_index)} / 100` : DASH;
  return `${met.length} of ${rows.length} ATM ±2 strikes show a rule pattern (unproven rules, cut-offs not yet tested on past data). Rule agreement index ${ai}: not a probability. No rule here has a measured edge.`;
}

export function answerQ5(symbol, row, walls, vix, frozen) {
  if (!row) return `No index level for ${symbol} from the Insight data service.`;
  const head = frozen ? `${symbol} spot is FROZEN at ${price(row.last)} (closing auction)` : `${symbol} is ${signed(row.change)} (${signed(row.percent_change, 2, '%')}) vs the previous close`;
  const between = walls?.put && walls?.call ? `, between the largest OI strikes ${fmtStrike(walls.put.strike)} and ${fmtStrike(walls.call.strike)}` : '';
  const v = isNum(vix?.current) ? `; India VIX ${vix.current.toFixed(2)} (${signed(vix.percent_change, 2, '%')}), context only` : '';
  return `${head}${between}${v}.`;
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
