// T-3235 (owner 8 Nov 2026: "do we have the watchlist that we get from backtest available on the charts page for quick
// review like other cards? no extra information which is already available on the dashboard"): two compact Charts rail
// sections after Manual watch. "Tonight's list": the premarket plan's tomorrow watchlist picks (the Dashboard's own
// query-core read, premarketPlan); "Research rules fired today": the research rule library's fired list (T-3231, the
// `research_rules` block of GET /api/ideas/research-loop). Each row is the name, its side, its level and one mark; a click
// opens that name's chart. Reasons, backtest / paper figures and stretch lines stay on the Dashboard and Backtest. Pure:
// no fetch, no clock; the services decide every pick, level, session and tier. RESEARCH: never an idea, an alert or an order.
import {fixed} from '@/lib/ui-core/money.js';
import {istDateWeekday} from '@/lib/ist-format';
import {tierWords} from '../backtesting/research-rules.js';
import deskRows from '../../lib/desk-logic/desk-rows.js';
import {isIndexSymbol} from './quick-contract';

export const TONIGHT_ID = 'tonight-list';
export const RESEARCH_FIRED_ID = 'research-fired';

const str = v => (typeof v === 'string' ? v.trim() : v == null ? '' : String(v).trim());
const list = v => (Array.isArray(v) ? v : []);
const isNum = v => typeof v === 'number' && Number.isFinite(v);

/** The chart a row opens: an index (its root or spot name, 'NIFTY 50' -> NIFTY: desk-rows indexRoot, the one alias
 *  map) on its index chart, any other name on its stock chart (as Manual watch rows open them). */
export function chartOf(symbol) {
  const s = symbol.toUpperCase();
  const root = deskRows.indexRoot(s);
  return root && isIndexSymbol(root) ? {kind: 'index', symbol: root, label: root} : {kind: 'stock', symbol: s, label: s};
}

function row(key, symbol, label, sub) {
  return {key, kind: 'list', symbol, label, sub, selection: chartOf(symbol)};
}

/** 'CE' / 'PE' / 'both ways' from the service's side words (ideas/tomorrow_watchlist_result.call_words). */
export function sideWord(direction) {
  const d = str(direction);
  if (/^CE or PE\b/.test(d)) return 'both ways';
  return /^(CE|PE)\b/.exec(d)?.[1] || '';
}

/** One pick -> its rail row: name · side, then its trigger level (both levels when it names both ways) and the
 *  "against the market" mark when the service set it. */
export function pickRow(p) {
  const symbol = str(p && p.symbol);
  if (!symbol) return null;
  const side = sideWord(p.plain && p.plain.direction);
  const levels = [...new Set(list(p.types).map(t => t && t.level).filter(isNum))];
  const shown = side === 'both ways' ? levels.slice(0, 2) : levels.slice(0, 1);
  const level = shown.length ? `${shown.length > 1 ? 'levels' : 'level'} ${shown.map(v => fixed(v)).join(' / ')}` : '';
  return row(`tonight:${symbol}`, symbol, [symbol, side].filter(Boolean).join(' · '),
    [level, p.against_market === true ? 'against the market' : ''].filter(Boolean).join(' · '));
}

/** The "Tonight's list" section from the premarket plan answer (its `tomorrow_watchlist` block). The note names the
 *  session the list is for, so a list shown off-market or after its session says which one it is. */
export function tonightSection(plan, {error = false} = {}) {
  const block = plan && plan.tomorrow_watchlist;
  const base = {id: TONIGHT_ID, title: 'Tonight\'s list', open: true, items: [], note: ''};
  if (!block || typeof block !== 'object') {
    return {...base, empty: error ? 'Tonight\'s list could not be read' : plan ? 'List built after the close' : 'Reading tonight\'s list…'};
  }
  if (block.state === 'NONE' || !block.target_session) return {...base, empty: 'List built after the close'};
  const items = list(block.picks).map(pickRow).filter(Boolean);
  const note = [str(block.label) || 'RESEARCH', block.state === 'PAST' ? str(block.title) : '', str(block.heading)].filter(Boolean).join(' · ');
  return {...base, note, items, empty: 'No picks on this list'};
}

/** One fired research signal -> its rail row: name · side, then its level, the rule's title and its tier word. */
export function firedRow(x) {
  const symbol = str(x && x.symbol);
  if (!symbol) return null;
  const level = isNum(x.level) ? `level ${fixed(x.level)}` : '';
  return row(`fired:${str(x.rule)}:${symbol}:${str(x.line)}:${str(x.side)}`, symbol, [symbol, str(x.side)].filter(Boolean).join(' · '),
    [level, str(x.title), tierWords(x.tier)[0]].filter(Boolean).join(' · '));
}

/** The "Research rules fired today" section from the research-loop answer (its `research_rules` block). The note names
 *  the session the rules ran on. */
export function researchFiredSection(loop, {error = false} = {}) {
  const block = loop && loop.research_rules;
  const base = {id: RESEARCH_FIRED_ID, title: 'Research rules fired today', open: true, items: [], note: ''};
  if (!block || block.state !== 'OK') {
    return {...base, empty: error ? 'Research rules could not be read' : loop || block ? 'List built after the close' : 'Reading the research rules…'};
  }
  const day = istDateWeekday(block.session);
  // the block's own label is a paragraph (Backtest > Tuning shows it); the rail says the one word and the session
  return {...base, note: ['RESEARCH', day ? `signals of ${day}` : ''].filter(Boolean).join(' · '),
    items: list(block.fired).map(firedRow).filter(Boolean), empty: 'No rule fired today'};
}

/** The rail with both sections placed right after Manual watch (or at the end when it is absent). */
export function withEveningLists(sections, {plan, planError = false, loop, loopError = false} = {}) {
  const all = [...list(sections)];
  const at = all.findIndex(s => s.id === 'manual-watch');
  all.splice(at >= 0 ? at + 1 : all.length, 0, tonightSection(plan, {error: planError}), researchFiredSection(loop, {error: loopError}));
  return all;
}
