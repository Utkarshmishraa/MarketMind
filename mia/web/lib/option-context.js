// T-2322 (owner 29 Oct): the ONE option-chain context module. It reads market-data's own /api/oi/analytics/{symbol}
// answer (through the web app's read-only Insight relay, hooks/useMarketInsight INSIGHT_QUERIES.oi; insight_data/options.py
// computes every figure: walls = wall_summary, max_pain, pcr = the ALL_RECORDED window) and derives, once, what the pages
// say about it: the put and call walls with today's change, max pain, PCR, the expiry, and how old the chain is (stale /
// last session). The chart's OI lines (components/chart/oi-levels.js), the Desk's option-card line and the Dashboard's
// all-indices card all read this module; none computes a figure of its own. It is context, never a signal: no idea,
// approval, lane or size reads it, and every place says "not yet tested" until the study T-2323 has measured it.
//
// Definitions (primary source, NSE):
// - Open interest: the number of derivatives contracts of an underlying that are not yet offset and closed out, with only
//   one side of each contract counted. National Stock Exchange of India, "Regulations (F&O Segment)", definitions,
//   https://nsearchives.nseindia.com/global/content/regulations/NSEFOregulations.pdf ; also NSE "OI Spurts", "Open
//   Interest is the total number of outstanding contracts that are held by market participants at the end of the day",
//   https://www.nseindia.com/market-data/oi-spurts . Retrieved 29 Oct 2026 (through a web search of nseindia.com: both
//   pages time out when fetched from this PC, so the wording was read from the search result of each page).
// - Call / put: "The option contract which gives a right to buy is called a Call Option and the option contract that
//   gives a right to sell is called a Put Option" (same NSE F&O Regulations, retrieved 29 Oct 2026 as above).
// - Put-call ratio (PCR): NSE publishes no definition of its own that we could find (search of nseindia.com, 29 Oct
//   2026). The figure shown is market-data's: total put OI / total call OI over the strikes the chain quotes (the
//   ALL_RECORDED window, about ATM +-20 strikes; insight_data/options.py `_window_pcr`), from the NSE OI definition above.
// - Max pain: market-data's definition (insight_data/options.py MAX_PAIN_DEFINITION, with its caveat: descriptive only).
// Pure: no DOM, no fetch.
import {ageOf, durationText, ist} from './ui-core/age.js';
import {numberText} from './ui-core/fact-format.js';
import {INDEX_SYMBOLS, isIndexSymbol} from '../components/chart/quick-contract.js';

// T-2323 (30 Oct study, docs/reviews/2026-10-30-oi-wall-study.md): on our first 10 recorded sessions a wall held no more
// often than an ordinary strike at the same distance (42% vs 46%), so no page calls a wall support or resistance
export const NOT_TESTED = 'on our first 10 sessions walls held no more often than ordinary strikes';
export const CONTEXT_NOTE = `context, not a signal · ${NOT_TESTED}`;
export const OI_NO_CHAIN = 'option chain built for indices only';
/** The indices market-data builds an option chain for (the Dashboard card shows each, side by side). */
export const CHAIN_INDICES = INDEX_SYMBOLS;

/** The teaching words (the shell's Learn mode), one per figure: the chart's switches, the Desk line and the Dashboard card. */
export const OI_LEARN = {
  support: 'Put OI "support": the strike with the most open put contracts in the option chain (open interest = contracts not yet closed out, '
    + 'counted once; NSE). Many traders read it as a floor because put writers there lose if price falls below it. The figure after it is '
    + 'today\'s change in that strike\'s put OI. Who holds the puts cannot be seen from OI, so this is context from the option chain, '
    + `not a signal: ${NOT_TESTED}.`,
  resist: 'Call OI "resistance": the strike with the most open call contracts in the option chain (NSE\'s open interest). Many traders read '
    + 'it as a ceiling because call writers there lose if price rises above it. The figure after it is today\'s change in that strike\'s '
    + `call OI. Context from the option chain, not a signal: ${NOT_TESTED}.`,
  maxPain: 'Max pain: the strike at which the summed intrinsic value of all the chain\'s calls and puts (open interest x payoff) at expiry '
    + 'would be smallest, so option holders would collect the least. It moves as OI changes; there is no evidence that it pulls an index '
    + `to it. Context, not a signal; not measured on our data yet.`,
  pcr: 'Put-call ratio (PCR): total put open interest divided by total call open interest over the strikes the chain quotes (about the '
    + 'at-the-money strike +-20). Above 1, more puts are open than calls; below 1, more calls. Context from the option chain, not a '
    + 'signal; not measured on our data yet.',
};

// T-2507 (design 8.3): the plain words for what the option positions at a strike are doing, one phrase per build-up class
// the service gives (insight_data/signals.py). Writing = selling an option to open (short build-up: OI up, price down);
// buying = long build-up (OI up, price up); covering / unwinding close positions (OI down). OI never shows who holds a
// contract (T-898 M6a), so the words name what happens to the contracts, never a "writer". The Options page and the Desk's
// strike line say these words; "build-up" and the class codes stay in the drawers.
const SIDE_WORD = {CE: ['Calls'], PE: ['Puts']};
const POSITION_WORDS = {
  SHORT_BUILDUP: ([many]) => `${many} being written`,
  LONG_BUILDUP: ([many]) => `${many} being bought`,
  SHORT_COVERING: ([many]) => `${many} being bought back`,
  LONG_UNWINDING: ([many]) => `${many} being sold off`,
};
/** "Calls being written", "Puts being bought", ... for one leg (CE / PE) and the service's build-up class; null when the
 *  leg or the class is unknown (never guessed from a price change). */
export function positionWords(leg, buildup) {
  const side = SIDE_WORD[String(leg || '').toUpperCase()];
  const words = POSITION_WORDS[String(buildup || '').toUpperCase()];
  return side && words ? words(side) : null;
}
/** One near-price signal in words: "Calls being written at 24,500"; null when positionWords is. */
export function strikeSignalText(leg, buildup, strike) {
  const words = positionWords(leg, buildup);
  const k = num(strike);
  return words ? (k === null ? words : `${words} at ${level(k)}`) : null;
}

const CLOSED_SOURCES = new Set(['KITE_CLOSED', 'KITE_LAST_SESSION']);
export const num = v => (v === null || v === undefined || v === '' ? null : Number.isFinite(Number(v)) ? Number(v) : null);
const dayText = ms => new Intl.DateTimeFormat('en-GB', {timeZone: 'Asia/Kolkata', day: 'numeric', month: 'short'}).format(ms);
const level = v => numberText(Math.round(v));

/**
 * T-2507 wave 1 (audit M9): THE reader of the walls block of one /api/oi/analytics answer (insight_data/options.py
 * wall_summary): the strike with the most put OI (`put`, the service's support_*) and with the most call OI (`call`,
 * resistance_*), each with its OI, runner-up, margin to it and the service's strength word (WEAK = its own flag); the range
 * between them and the service's caveat. -> {put, call, rangePts, caveat}; a side is null when its strike is missing.
 */
export function chainWalls(body) {
  const w = body?.walls && typeof body.walls === 'object' ? body.walls : {};
  const side = (key, type) => {
    const strike = num(w[`${key}_strike`]);
    if (strike === null) return null;
    const strength = w[`${key}_strength`] || null;
    return {type, strike, oi: num(w[`${key}_oi`]), runnerUp: num(w[`${key}_runner_up_strike`]), margin: num(w[`${key}_margin_pct`]),
      strength, weak: String(strength || '').toUpperCase() === 'WEAK'};
  };
  return {put: side('support', 'PE'), call: side('resistance', 'CE'), rangePts: num(w.wall_range_pts), caveat: w.caveat || null};
}

/** The walls with their distance from the spot (none while the spot is frozen) and whether it is near (within
 *  `nearWallPct` percent of the spot); null when the answer carries no walls block. */
export function wallsSummary(body, {spot, nearWallPct = null, frozen = false} = {}) {
  if (!body?.walls) return null;
  const w = chainWalls(body);
  const s = num(spot);
  const placed = side => {
    if (!side) return null;
    const distance = !frozen && s !== null ? Math.round((side.strike - s) * 100) / 100 : null;
    const pctAway = distance !== null && s ? Math.abs(distance) / s * 100 : null;
    return {...side, distance, near: pctAway !== null && num(nearWallPct) !== null ? pctAway <= nearWallPct : null};
  };
  return {put: placed(w.put), call: placed(w.call), rangePts: w.rangePts, caveat: w.caveat};
}

/**
 * Everything the pages say about one /api/oi/analytics answer. `nowMs`: the page clock; `staleAfterS`: the quote stale
 * limit (config staleSeconds). A chain the service marks stale (KITE_STALE) or older than the limit in session is stale,
 * with its age; off-market (KITE_CLOSED / KITE_LAST_SESSION) it is the last session's chain, labelled so.
 * -> {stale, closed, asOf, when, label, facts: {support, resist, maxPain, pcr, expiry}}; null without an answer.
 */
export function chainContext(body, {nowMs = Date.now(), staleAfterS = null} = {}) {
  if (!body || typeof body !== 'object') return null;
  const source = String(body.source || '').toUpperCase();
  const closed = CLOSED_SOURCES.has(source);
  const at = Date.parse(body.timestamp || '');
  const known = Number.isFinite(at);
  const age = ageOf({asOf: known ? at : null, now: nowMs, staleAfterS, closed, stale: source === 'KITE_STALE'});
  const stale = age.state === 'stale';
  const asOfText = known ? ist(at) : 'an unknown time';
  const when = closed ? `last session, as of ${asOfText} on ${known ? dayText(at) : '?'}`
    : stale ? `as of ${asOfText}, ${age.seconds === null ? 'STALE' : `STALE ${durationText(age.seconds)}`}` : `as of ${asOfText}`;
  const walls = chainWalls(body);
  const rows = Array.isArray(body.strike_comparison) ? body.strike_comparison : [];
  const side = (wall, chgKey) => {
    if (!wall) return null;
    const row = rows.find(r => num(r?.strike) === wall.strike) || null;
    return {strike: wall.strike, oi: wall.oi, change: num(row?.[chgKey]), weak: wall.weak};
  };
  const facts = {support: side(walls.put, 'pe_oi_chg'), resist: side(walls.call, 'ce_oi_chg'),
    maxPain: num(body.max_pain), pcr: num(body.pcr), expiry: body.expiry || null};
  return {stale, closed, asOf: known ? at : null, when, label: `from the option chain, ${when}`, facts};
}

const putWall = s => `today's ${level(s.strike)} put wall (most put OI)`;
const callWall = r => `today's ${level(r.strike)} call wall (most call OI)`;

/** Where a level sits against today's walls, in words ("above today's 25,300 call wall (resistance)"); null when no
 *  wall is known or the level is not a number. */
export function wallPlacement(value, facts) {
  const v = num(value);
  const s = facts?.support || null, r = facts?.resist || null;
  if (v === null || (!s && !r)) return null;
  if (r && v > r.strike) return {where: 'above', wall: 'call', text: `above ${callWall(r)}`};
  if (s && v < s.strike) return {where: 'under', wall: 'put', text: `under ${putWall(s)}`};
  if (r && v === r.strike) return {where: 'at', wall: 'call', text: `at ${callWall(r)}`};
  if (s && v === s.strike) return {where: 'at', wall: 'put', text: `at ${putWall(s)}`};
  if (s && r) return {where: 'between', wall: 'both', text: `between ${putWall(s)} and ${callWall(r).replace(/^today's /, '')}`};
  return r ? {where: 'under', wall: 'call', text: `under ${callWall(r)}`} : {where: 'above', wall: 'put', text: `above ${putWall(s)}`};
}

const readState = (ctx) => (ctx.closed ? 'closed' : ctx.stale ? 'stale' : 'ready');

/**
 * The Desk's one line for an option card: where the contract's strike (and the idea's underlying stop, when it has one)
 * sits against today's walls of its underlying's chain. `subject`: {underlying, strike, optionType, stop} (stop = the
 * underlying invalidation level, in index points; the card's premium stop and targets are option prices and cannot be
 * placed against strikes). Context only: it never changes a lane, a step or an approval.
 * -> {state: 'unavailable' | 'loading' | 'error' | 'missing' | 'ready' | 'stale' | 'closed', text, asOf} or null (no option).
 */
export function optionCardLine(subject, body, {nowMs = Date.now(), staleAfterS = null, loading = false, error = ''} = {}) {
  const strike = num(subject?.strike);
  const type = String(subject?.optionType || '').toUpperCase();
  if (strike === null || !['CE', 'PE'].includes(type)) return null;
  const sym = String(subject?.underlying || '').trim().toUpperCase();
  if (!isIndexSymbol(sym)) return {state: 'unavailable', asOf: null, text: `Option-chain walls: ${OI_NO_CHAIN}.`};
  const ctx = chainContext(body, {nowMs, staleAfterS});
  if (!ctx) {
    return error ? {state: 'error', asOf: null, text: `Option chain of ${sym} unavailable (${error}); no wall placement.`}
      : {state: loading ? 'loading' : 'unavailable', asOf: null, text: `Reading the ${sym} option chain…`};
  }
  const head = `${sym} option chain`;
  const at = wallPlacement(strike, ctx.facts);
  if (!at) return {state: 'missing', asOf: ctx.asOf, text: `${head}: no put or call wall in this answer · ${ctx.when} · ${CONTEXT_NOTE}`};
  const parts = [`${head}: your ${level(strike)} ${type} strike is ${at.text}`];
  const stop = wallPlacement(subject?.stop, ctx.facts);
  if (stop) parts.push(`underlying stop ${sym} ${level(num(subject.stop))} sits ${stop.text}`);
  parts.push(ctx.when, CONTEXT_NOTE);
  return {state: readState(ctx), asOf: ctx.asOf, text: parts.join(' · ')};
}

const changeText = c => (c === null ? '' : ` (${c > 0 ? '+' : c < 0 ? '−' : ''}${numberText(Math.abs(c))} today)`);

/**
 * One index's column of the Dashboard's "Option chain · all indices" card: PCR, put wall, call wall, max pain and the
 * time. An index without an answer says why (loading, the read failed, or the answer carries none of the figures).
 * -> {symbol, state, rows: [{key, label, value}], when, reason}
 */
export function indexChainSummary(symbol, body, {nowMs = Date.now(), staleAfterS = null, loading = false, error = ''} = {}) {
  const sym = String(symbol || '').toUpperCase();
  const ctx = chainContext(body, {nowMs, staleAfterS});
  if (!ctx) {
    return error ? {symbol: sym, state: 'unavailable', rows: [], when: '', reason: `chain read failed (${error})`}
      : {symbol: sym, state: 'loading', rows: [], when: '', reason: loading ? 'reading…' : 'not read yet'};
  }
  const f = ctx.facts;
  if (!f.support && !f.resist && f.pcr === null && f.maxPain === null) {
    return {symbol: sym, state: 'unavailable', rows: [], when: ctx.when,
      reason: ctx.closed ? 'the last session\'s chain carries no walls, PCR or max pain (no live Kite read off-market)' : 'this chain answer carries no walls, PCR or max pain'};
  }
  const na = 'n/a';
  const rows = [
    {key: 'pcr', label: 'PCR', value: f.pcr === null ? na : f.pcr.toFixed(2)},
    {key: 'support', label: 'Put wall (most put OI)', value: f.support ? `${level(f.support.strike)}${changeText(f.support.change)}${f.support.weak ? ' · weak' : ''}` : na},
    {key: 'resist', label: 'Call wall (most call OI)', value: f.resist ? `${level(f.resist.strike)}${changeText(f.resist.change)}${f.resist.weak ? ' · weak' : ''}` : na},
    {key: 'maxPain', label: 'Max pain', value: f.maxPain === null ? na : level(f.maxPain)},
  ];
  return {symbol: sym, state: readState(ctx), rows, when: ctx.when, expiry: f.expiry, reason: ''};
}
