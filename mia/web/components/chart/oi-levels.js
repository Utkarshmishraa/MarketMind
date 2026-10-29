// T-2320 (owner 29 Oct): option-chain context on the price chart, as toolbar switches (T-2340): the strike with the most
// put open interest (drawn as "support"), the strike with the most call open interest ("resistance"), each with today's
// change in its OI, max pain, and the put-call ratio. Every figure is market-data's own (GET /api/oi/analytics/{symbol}
// through the web app's read-only Insight relay, hooks/useMarketInsight INSIGHT_QUERIES.oi; insight_data/options.py
// computes them: walls = wall_summary, max_pain, pcr = the ALL_RECORDED window); this module only places and labels
// them, it computes nothing. It is context, never a signal: no idea, approval or size reads it, and the lines carry "not
// yet tested" until the study T-2323 has measured them on our recorded sessions.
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
import {ageOf, durationText, ist} from '@/lib/ui-core/age.js';
import {chartColor} from '@/lib/chart-palette';
import {INDEX_SYMBOLS, fmtQty} from './model';

export const NOT_TESTED = 'not yet tested';   // until the study T-2323 reports

/** Learn notes (the shell's Learn mode), one per switch. */
export const OI_LEARN = {
  support: 'Put OI "support": the strike with the most open put contracts in the option chain (open interest = contracts not yet closed out, '
    + 'counted once; NSE). Many traders read it as a floor because put writers there lose if price falls below it. The figure after it is '
    + 'today\'s change in that strike\'s put OI. Who holds the puts cannot be seen from OI, so this is context from the option chain, '
    + `not a signal, and ${NOT_TESTED} on our data.`,
  resist: 'Call OI "resistance": the strike with the most open call contracts in the option chain (NSE\'s open interest). Many traders read '
    + 'it as a ceiling because call writers there lose if price rises above it. The figure after it is today\'s change in that strike\'s '
    + `call OI. Context from the option chain, not a signal; ${NOT_TESTED} on our data.`,
  maxPain: 'Max pain: the strike at which the summed intrinsic value of all the chain\'s calls and puts (open interest x payoff) at expiry '
    + 'would be smallest, so option holders would collect the least. It moves as OI changes; there is no evidence that it pulls an index '
    + `to it. Context, not a signal; ${NOT_TESTED} on our data.`,
  pcr: 'Put-call ratio (PCR): total put open interest divided by total call open interest over the strikes the chain quotes (about the '
    + 'at-the-money strike +-20). Above 1, more puts are open than calls; below 1, more calls. Context from the option chain, not a '
    + `signal; ${NOT_TESTED} on our data.`,
};

/** The switches of the toolbar's "Option chain" group (kind 'oi'; all off until the viewer turns one on). */
export const OI_TOGGLES = [
  {kind: 'oi', id: 'support', label: 'Put OI support', title: 'The strike with the most put open interest, with today\'s change', learn: OI_LEARN.support},
  {kind: 'oi', id: 'resist', label: 'Call OI resistance', title: 'The strike with the most call open interest, with today\'s change', learn: OI_LEARN.resist},
  {kind: 'oi', id: 'maxPain', label: 'Max pain', title: 'The option chain\'s max-pain strike', learn: OI_LEARN.maxPain},
  {kind: 'oi', id: 'pcr', label: 'PCR', title: 'Put-call ratio of open interest', learn: OI_LEARN.pcr},
];
export const OI_DEFAULT = Object.freeze(Object.fromEntries(OI_TOGGLES.map(t => [t.id, false])));
export const OI_NO_CHAIN = 'option chain built for indices only';

const CLOSED_SOURCES = new Set(['KITE_CLOSED', 'KITE_LAST_SESSION']);
const num = v => (v === null || v === undefined || v === '' ? null : Number.isFinite(Number(v)) ? Number(v) : null);

/** The index whose option chain fits the chart: a pair's underlying, else the chart itself; null for anything else. */
export function oiSymbol(view, pair) {
  const s = String(pair ? pair.underlying?.symbol || '' : view?.indexSeries ? view.chartSymbol || '' : '').toUpperCase();
  return INDEX_SYMBOLS.includes(s) ? s : null;
}

const signed = n => (n > 0 ? `+${fmtQty(n)}` : n < 0 ? `-${fmtQty(-n)}` : '0');
const dayText = ms => new Intl.DateTimeFormat('en-GB', {timeZone: 'Asia/Kolkata', day: 'numeric', month: 'short'}).format(ms);

/**
 * The OI lines and words for the chart from one /api/oi/analytics answer. `on`: the switches; `nowMs`: the page clock;
 * `staleAfterS`: the quote stale limit (config staleSeconds). A chain the service marks stale (KITE_STALE) or older than
 * the limit in session draws dashed lines with its age; off-market (KITE_CLOSED / KITE_LAST_SESSION) it is the last
 * session's chain, labelled so. Pure.
 * -> {state: 'off' | 'unavailable' | 'loading' | 'error' | 'ready', stale, closed, asOf, lines, facts, note, missing}
 */
export function oiOverlay(body, {on = OI_DEFAULT, symbol = null, nowMs = Date.now(), staleAfterS = null, loading = false, error = ''} = {}) {
  const wanted = Object.values(on || {}).some(Boolean);
  const empty = {stale: false, closed: false, asOf: null, lines: [], facts: null, missing: []};
  if (!wanted) return {...empty, state: 'off', note: ''};
  if (!symbol) return {...empty, state: 'unavailable', note: `Option-chain levels: ${OI_NO_CHAIN}.`};
  if (!body) {
    return error ? {...empty, state: 'error', note: `Option chain of ${symbol} unavailable (${error}); no OI levels drawn.`}
      : {...empty, state: 'loading', note: `Reading the ${symbol} option chain…`};
  }
  const source = String(body.source || '').toUpperCase();
  const closed = CLOSED_SOURCES.has(source);
  const at = Date.parse(body.timestamp || '');
  const age = ageOf({asOf: Number.isFinite(at) ? at : null, now: nowMs, staleAfterS, closed, stale: source === 'KITE_STALE'});
  const stale = age.state === 'stale';
  const asOfText = Number.isFinite(at) ? ist(at) : 'an unknown time';
  const when = closed ? `last session, as of ${asOfText} on ${Number.isFinite(at) ? dayText(at) : '?'}`
    : stale ? `as of ${asOfText}, ${age.seconds === null ? 'STALE' : `STALE ${durationText(age.seconds)}`}` : `as of ${asOfText}`;
  const label = `from the option chain, ${when}`;
  const walls = body.walls && typeof body.walls === 'object' ? body.walls : {};
  const rows = Array.isArray(body.strike_comparison) ? body.strike_comparison : [];
  const rowAt = k => rows.find(r => num(r?.strike) === k) || null;
  const side = (key, oiKey, chgKey) => {
    const strike = num(walls[`${key}_strike`]);
    if (strike === null) return null;
    const chg = num(rowAt(strike)?.[chgKey]);
    return {strike, oi: num(walls[`${key}_oi`]), change: chg, weak: String(walls[`${key}_strength`] || '').toUpperCase() === 'WEAK'};
  };
  const facts = {support: side('support', 'pe_oi', 'pe_oi_chg'), resist: side('resistance', 'ce_oi', 'ce_oi_chg'),
    maxPain: num(body.max_pain), pcr: num(body.pcr), expiry: body.expiry || null};
  const missing = [];
  const style = stale ? 2 : null;   // dashed when the chain is stale
  const line = (id, title, price, lineStyle, lineWidth = 1) => ({id: `oi:${id}`, group: 'oi', title, price, color: chartColor('info'),
    lineWidth, lineStyle: style ?? lineStyle, source: label});
  const lines = [];
  const changeText = c => (c === null ? 'change today n/a' : `${signed(c)} today`);
  if (on.support) {
    if (facts.support) lines.push(line('support', `PUT OI ${fmtQty(facts.support.strike)} · ${changeText(facts.support.change)}${facts.support.weak ? ' · weak' : ''}`, facts.support.strike, 0));
    else missing.push('support');
  }
  if (on.resist) {
    if (facts.resist) lines.push(line('resist', `CALL OI ${fmtQty(facts.resist.strike)} · ${changeText(facts.resist.change)}${facts.resist.weak ? ' · weak' : ''}`, facts.resist.strike, 0));
    else missing.push('resist');
  }
  if (on.maxPain) {
    if (facts.maxPain !== null) lines.push(line('maxPain', `MAX PAIN ${fmtQty(facts.maxPain)}`, facts.maxPain, 4));
    else missing.push('maxPain');
  }
  if (on.pcr && facts.pcr === null) missing.push('pcr');
  const parts = [`OI levels of ${symbol}${facts.expiry ? ` (expiry ${facts.expiry})` : ''} ${label}${stale ? ' (dashed lines)' : ''}`];
  if (on.pcr && facts.pcr !== null) parts.push(`PCR ${facts.pcr.toFixed(2)}`);
  if (missing.length) parts.push(`not in this chain answer: ${missing.map(m => OI_TOGGLES.find(t => t.id === m).label).join(', ')}`);
  parts.push(`context, not a signal · ${NOT_TESTED}`);
  return {state: 'ready', stale, closed, asOf: Number.isFinite(at) ? at : null, lines, facts, missing, note: parts.join(' · ')};
}

/** The toolbar's reason an option-chain switch cannot draw: no chain for this chart (a figure missing from the answer is
 *  said in the note, and the switch stays usable). */
export function oiReason(symbol) {
  return symbol ? '' : OI_NO_CHAIN;
}
