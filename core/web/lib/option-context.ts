// T-2322 (owner 29 Oct): the ONE option-chain context module. It reads market-data's own /api/oi/analytics/{symbol}
// answer (through the web app's read-only Insight relay, hooks/useMarketInsight INSIGHT_QUERIES.oi; insight_data/options.py
// computes every figure: walls = wall_summary, max_pain, pcr = the ALL_RECORDED window) and derives, once, what the pages
// say about it: the put and call walls with today's change, max pain, PCR, the expiry, and how old the chain is (stale /
// last session). The Options page, the chart's OI lines (components/chart/oi-levels.js) and the Desk's option-card line
// all read this module; none computes a figure of its own. It is context, never a signal: no idea,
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
import {istDate as dayText} from './ist-format.js';   // R11-30: the one IST day ("4 Nov")

// T-2323 (30 Oct study, docs/reviews/2026-10-30-oi-wall-study.md): on our first 10 recorded sessions a wall held no more
// often than an ordinary strike at the same distance (42% vs 46%), so no page calls a wall support or resistance
// A served JSON body: its fields are read as the server sends them.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Served = Record<string, any>;
export const NOT_TESTED = 'on our first 10 sessions walls held no more often than ordinary strikes';
export const CONTEXT_NOTE = `context, not a signal · ${NOT_TESTED}`;
export const OI_NO_CHAIN = 'option chain built for indices only';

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
const SIDE_WORD: Record<string, [string]> = {CE: ['Calls'], PE: ['Puts']};
const POSITION_WORDS: Record<string, (side: [string]) => string> = {
  SHORT_BUILDUP: ([many]) => `${many} being written`,
  LONG_BUILDUP: ([many]) => `${many} being bought`,
  SHORT_COVERING: ([many]) => `${many} being bought back`,
  LONG_UNWINDING: ([many]) => `${many} being sold off`,
};
/** "Calls being written", "Puts being bought", ... for one leg (CE / PE) and the service's build-up class; null when the
 *  leg or the class is unknown (never guessed from a price change). */
export function positionWords(leg: unknown, buildup: unknown): string | null {
  const side = SIDE_WORD[String(leg || '').toUpperCase()];
  const words = POSITION_WORDS[String(buildup || '').toUpperCase()];
  return side && words ? words(side) : null;
}
/** One near-price signal in words: "Calls being written at 24,500"; null when positionWords is. */
export function strikeSignalText(leg: unknown, buildup: unknown, strike: unknown): string | null {
  const words = positionWords(leg, buildup);
  const k = num(strike);
  return words ? (k === null ? words : `${words} at ${level(k)}`) : null;
}

const CLOSED_SOURCES = new Set(['KITE_CLOSED', 'KITE_LAST_SESSION']);
export const num = (v: unknown): number | null => (v === null || v === undefined || v === '' ? null : Number.isFinite(Number(v)) ? Number(v) : null);
const level = (v: number): string => numberText(Math.round(v));

/**
 * T-2507 wave 1 (audit M9): THE reader of the walls block of one /api/oi/analytics answer (insight_data/options.py
 * wall_summary): the strike with the most put OI (`put`, the service's support_*) and with the most call OI (`call`,
 * resistance_*), each with its OI, runner-up, margin to it and the service's strength word (WEAK = its own flag); the range
 * between them and the service's caveat. -> {put, call, rangePts, caveat}; a side is null when its strike is missing.
 */
export type Wall = {type: string; strike: number; oi: number | null; runnerUp: number | null; margin: number | null; strength: unknown; weak: boolean};
export type ChainWalls = {put: Wall | null; call: Wall | null; rangePts: number | null; caveat: unknown};
export function chainWalls(body: Served | null | undefined): ChainWalls {
  const w: Served = body?.walls && typeof body.walls === 'object' ? body.walls : {};
  const side = (key: string, type: string): Wall | null => {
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
export function wallsSummary(body: Served | null | undefined, {spot, nearWallPct = null, frozen = false}: {spot?: unknown; nearWallPct?: number | null; frozen?: boolean} = {}) {
  if (!body?.walls) return null;
  const w = chainWalls(body);
  const s = num(spot);
  const placed = (side: Wall | null) => {
    if (!side) return null;
    const distance = !frozen && s !== null ? Math.round((side.strike - s) * 100) / 100 : null;
    const pctAway = distance !== null && s ? Math.abs(distance) / s * 100 : null;
    return {...side, distance, near: pctAway !== null && num(nearWallPct) !== null ? pctAway <= (nearWallPct as number) : null};
  };
  return {put: placed(w.put), call: placed(w.call), rangePts: w.rangePts, caveat: w.caveat};
}

/**
 * Everything the pages say about one /api/oi/analytics answer. `nowMs`: the page clock; `staleAfterS`: the quote stale
 * limit (config staleSeconds). A chain the service marks stale (KITE_STALE) or older than the limit in session is stale,
 * with its age; off-market (KITE_CLOSED / KITE_LAST_SESSION) it is the last session's chain, labelled so.
 * -> {stale, closed, asOf, when, label, facts: {support, resist, maxPain, pcr, expiry}}; null without an answer.
 */
type Fact = {strike: number; oi: number | null; change: number | null; weak: boolean};
export type ChainFacts = {support: Fact | null; resist: Fact | null; maxPain: number | null; pcr: number | null; expiry: unknown};
export function chainContext(body: Served | null | undefined, {nowMs = Date.now(), staleAfterS = null}: {nowMs?: number; staleAfterS?: number | null} = {}) {
  if (!body || typeof body !== 'object') return null;
  const source = String(body.source || '').toUpperCase();
  const closed = CLOSED_SOURCES.has(source);
  const at = Date.parse(body.timestamp || '');
  const known = Number.isFinite(at);
  const age = ageOf({asOf: known ? at : null, now: nowMs, staleAfterS, closed, stale: source === 'KITE_STALE'} as Parameters<typeof ageOf>[0]);
  const stale = age.state === 'stale';
  const asOfText = known ? ist(at) : 'an unknown time';
  const when = closed ? `last session, as of ${asOfText} on ${known ? dayText(at) : '?'}`
    : stale ? `as of ${asOfText}, ${age.seconds === null ? 'STALE' : `STALE ${durationText(age.seconds)}`}` : `as of ${asOfText}`;
  const walls = chainWalls(body);
  const rows: Served[] = Array.isArray(body.strike_comparison) ? body.strike_comparison : [];
  const side = (wall: Wall | null, chgKey: string): Fact | null => {
    if (!wall) return null;
    const row = rows.find((r: Served) => num(r?.strike) === wall.strike) || null;
    return {strike: wall.strike, oi: wall.oi, change: num(row?.[chgKey]), weak: wall.weak};
  };
  const facts: ChainFacts = {support: side(walls.put, 'pe_oi_chg'), resist: side(walls.call, 'ce_oi_chg'),
    maxPain: num(body.max_pain), pcr: num(body.pcr), expiry: body.expiry || null};
  return {stale, closed, asOf: known ? at : null, when, label: `from the option chain, ${when}`, facts};
}

const putWall = (s: {strike: number}): string => `today's ${level(s.strike)} put wall (most put OI)`;
const callWall = (r: {strike: number}): string => `today's ${level(r.strike)} call wall (most call OI)`;

/** Where a level sits against today's walls, in words ("above today's 25,300 call wall (resistance)"); null when no
 *  wall is known or the level is not a number. */
export type WallPlace = {where: string; wall: string; text: string};
export function wallPlacement(value: unknown, facts: Partial<ChainFacts> | null | undefined): WallPlace | null {
  const v = num(value);
  const s = facts?.support || null, r = facts?.resist || null;
  if (v === null || (!s && !r)) return null;
  if (r && v > r.strike) return {where: 'above', wall: 'call', text: `above ${callWall(r)}`};
  if (s && v < s.strike) return {where: 'under', wall: 'put', text: `under ${putWall(s)}`};
  if (r && v === r.strike) return {where: 'at', wall: 'call', text: `at ${callWall(r)}`};
  if (s && v === s.strike) return {where: 'at', wall: 'put', text: `at ${putWall(s)}`};
  if (s && r) return {where: 'between', wall: 'both', text: `between ${putWall(s)} and ${callWall(r).replace(/^today's /, '')}`};
  return r ? {where: 'under', wall: 'call', text: `under ${callWall(r)}`} : {where: 'above', wall: 'put', text: `above ${putWall(s as {strike: number})}`};
}

