// @ts-nocheck
// T-2320 (owner 29 Oct): option-chain context on the price chart, as toolbar switches (T-2340): the strike with the most
// put open interest (drawn as "support"), the strike with the most call open interest ("resistance"), each with today's
// change in its OI, max pain, and the put-call ratio. T-2322: every figure, its age and the teaching words come from the
// one shared module lib/option-context.ts (chainContext, OI_LEARN; its header cites the NSE definitions); this module
// only draws and labels them, it computes nothing. It is context, never a signal: no idea, approval or size reads it,
// and the lines carry "not yet tested" until the study T-2323 has measured them on our recorded sessions.
import {CONTEXT_NOTE, OI_LEARN, OI_NO_CHAIN, chainContext} from '@/lib/option-context';
import {signedNumber} from '@/lib/ui-core/money.js';
import {chartColor} from '@/lib/chart-palette';
import {CHAIN_INDEX_SYMBOLS, fmtQty} from '@/components/chart/model';
import {indexName} from '@/lib/indices';   // T-3994: the notes name the index, never its code

/** The switches of the toolbar's "Option chain" group (kind 'oi'; all off until the viewer turns one on). T-2507 L: plain
 *  labels (the terms OI wall, max pain and PCR are in each switch's tooltip and Help). */
export const OI_TOGGLES = [
  {kind: 'oi', id: 'support', label: 'Most put positions', title: 'The strike with the most put open interest, with today\'s change', learn: OI_LEARN.support},
  {kind: 'oi', id: 'resist', label: 'Most call positions', title: 'The strike with the most call open interest, with today\'s change', learn: OI_LEARN.resist},
  {kind: 'oi', id: 'maxPain', label: 'Least paid out at expiry', title: 'The option chain\'s max-pain strike', learn: OI_LEARN.maxPain},
  {kind: 'oi', id: 'pcr', label: 'Puts vs calls', title: 'Put-call ratio of open interest', learn: OI_LEARN.pcr},
];
export const OI_DEFAULT = Object.freeze(Object.fromEntries(OI_TOGGLES.map(t => [t.id, false])));

/** The index whose option chain fits the chart: a pair's underlying, else the chart itself; null for anything else. */
/** T-3272: the OI figures come in the one chart view only while an OI switch is on (an index chart, or an option's
 *  index): the symbol to ask for, or '' (no OI read). */
export const oiAsked = (sym, on) => (sym && Object.values(on || {}).some(Boolean) ? sym : '');

export function oiSymbol(view, pair) {
  const s = String(pair ? pair.underlying?.symbol || '' : view?.indexSeries ? view.chartSymbol || '' : '').toUpperCase();
  return CHAIN_INDEX_SYMBOLS.includes(s) ? s : null;   // T-3660: OI exists only where market-data serves the chain
}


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
    return error ? {...empty, state: 'error', note: `Option chain of ${indexName(symbol)} unavailable (${error}); no OI levels drawn.`}
      : {...empty, state: 'loading', note: `Reading the ${indexName(symbol)} option chain…`};
  }
  const {stale, closed, asOf, label, facts} = chainContext(body, {nowMs, staleAfterS});
  const missing = [];
  const style = stale ? 2 : null;   // dashed when the chain is stale
  const line = (id, title, price, lineStyle, lineWidth = 1) => ({id: `oi:${id}`, group: 'oi', title, price, color: chartColor('info'),
    lineWidth, lineStyle: style ?? lineStyle, source: label});
  const lines = [];
  const changeText = c => (c === null ? 'change today n/a' : `${signedNumber(c, 0)} today`);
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
  const parts = [`OI levels of ${indexName(symbol)}${facts.expiry ? ` (expiry ${facts.expiry})` : ''} ${label}${stale ? ' (dashed lines)' : ''}`];
  if (on.pcr && facts.pcr !== null) parts.push(`PCR ${facts.pcr.toFixed(2)}`);
  if (missing.length) parts.push(`not in this chain answer: ${missing.map(m => OI_TOGGLES.find(t => t.id === m).label).join(', ')}`);
  parts.push(CONTEXT_NOTE);
  return {state: 'ready', stale, closed, asOf, lines, facts, missing, note: parts.join(' · ')};
}

/** The toolbar's reason an option-chain switch cannot draw: no chain for this chart (a figure missing from the answer is
 *  said in the note, and the switch stays usable). */
export function oiReason(symbol) {
  return symbol ? '' : OI_NO_CHAIN;
}
