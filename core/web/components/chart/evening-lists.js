// T-3235 (owner 8 Nov 2026: "do we have the watchlist that we get from backtest available on the charts page for quick
// review like other cards? no extra information which is already available on the dashboard"): two compact Charts rail
// sections after Manual watch. "Tonight's list": the premarket plan's tomorrow watchlist picks (the Dashboard's own
// query-core read, premarketPlan); "Research rules fired today": the research rule library's fired list (T-3231, the
// `research_rules` block of GET /api/ideas/research-loop). Each row is the name, its side, its level and one mark; a click
// opens that name's chart. Reasons, backtest / paper figures and stretch lines stay on the Dashboard and Backtest. Pure:
// no fetch, no clock; the services decide every pick, level, session and tier. RESEARCH: never an idea, an alert or an order.
// Owner 12 Nov 2026: the next session's lists in their own sections, each row with the Dashboard's pick fields (sector,
// CE / PE above or below the level, price, change against the previous close, distance to the level: lib/tomorrow-
// watchlist pickRow, one builder): "Provisional list (15:10)" while the in-session list is the one shown, "Evening list"
// once the after-close list is built. A row opens that name's chart with its trigger levels drawn as lines
// (listLevelLines). The scanner shortlist has no read yet: scannerShortlistSection is its named hook.
import {fixed} from '@/lib/ui-core/money.js';
import {chartColor} from '@/lib/chart-palette';
import {pickRow as pickFacts} from '@/lib/tomorrow-watchlist.js';
import {istDateWeekday} from '@/lib/ist-format';
import {tierWords} from '../backtesting/research-rules.js';
import deskRows from '../../lib/desk-logic/desk-rows.js';
import {isIndexSymbol} from './quick-contract';

export const TONIGHT_ID = 'tonight-list';
export const PROVISIONAL_ID = 'provisional-list';
export const SHORTLIST_ID = 'scanner-shortlist';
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

function row(key, symbol, label, sub, levels = []) {
  return {key, kind: 'list', symbol, label, sub, selection: {...chartOf(symbol), ...(levels.length ? {levels} : {})}};
}

/** 'CE' / 'PE' / 'both ways' from the service's side words (ideas/tomorrow_watchlist_result.call_words). */
export function sideWord(direction) {
  const d = str(direction);
  if (/^CE or PE\b/.test(d)) return 'both ways';
  return /^(CE|PE)\b/.exec(d)?.[1] || '';
}

/** A pick's trigger levels [{level, side}]: the service's live triggers, else its trade types' levels. */
export function pickLevels(p, live = null) {
  const triggers = list((live || p.live || {}).triggers).filter(t => isNum(t.level));
  if (triggers.length) return triggers.map(t => ({level: t.level, side: str(t.side) || sideWord(p.plain && p.plain.direction)}));
  const side = sideWord(p.plain && p.plain.direction);
  const levels = [...new Set(list(p.types).map(t => t && t.level).filter(isNum))];
  return (side === 'both ways' ? levels.slice(0, 2) : levels.slice(0, 1)).map(level => ({level, side: side === 'both ways' ? '' : side}));
}

/** One pick -> its rail row: the name and side, then the Dashboard's pick fields and the "against the market" mark. */
export function listRow(p, {prefix = 'tonight', live = null, sectorOf = null} = {}) {
  const symbol = str(p && p.symbol);
  if (!symbol) return null;
  const f = pickFacts(p, live, sectorOf);
  const levels = pickLevels(p, live);
  const levelWords = f.levels && /\d/.test(f.levels) ? f.levels
    : levels.length ? `${levels.length > 1 ? 'levels' : 'level'} ${levels.map(l => fixed(l.level)).join(' / ')}` : '';
  return row(`${prefix}:${symbol}`, symbol, [symbol, sideWord(p.plain && p.plain.direction)].filter(Boolean).join(' · '),
    [f.sector, levelWords, f.price === 'No price' ? '' : `${f.price}${f.at ? ` ${f.at}` : ''}`, f.change, f.distance,
      p.against_market === true ? 'against the market' : ''].filter(Boolean).join(' · '), levels);
}

/** The chosen list row's trigger levels as chart lines (dashed, titled with the side and the level). */
export function listLevelLines(selection) {
  return list(selection && selection.levels).filter(l => isNum(l.level)).map((l, i) => ({id: `list-level:${i}`, group: 'idea',
    title: `${l.side ? `${l.side} ` : ''}LEVEL ${fixed(l.level)}`, price: l.level, color: chartColor(l.side === 'PE' ? 'down' : 'up'), lineWidth: 1, lineStyle: 2}));
}

const sectionBase = (id, title) => ({id, title, open: true, items: [], note: ''});

/** A list section from the premarket plan's `tomorrow_watchlist` block: `provisional` true for the in-session list
 *  (owner 11 Nov 2026), false for the after-close one. Only the list the service shows fills its section; the other
 *  says when it is built. The note names the session the list is for. */
export function listSection(plan, {provisional = false, error = false, live = null, sectorOf = null} = {}) {
  const id = provisional ? PROVISIONAL_ID : TONIGHT_ID;
  const base = sectionBase(id, provisional ? 'Provisional list (15:10)' : 'Evening list');
  const when = provisional ? 'Built about 15:10 on a trading day' : 'List built after the close';
  const block = plan && plan.tomorrow_watchlist;
  if (!block || typeof block !== 'object') {
    return {...base, empty: error ? 'The list could not be read' : plan ? when : 'Reading the list…'};
  }
  if (block.state === 'NONE' || !block.target_session || (block.provisional === true) !== provisional) return {...base, empty: when};
  const moves = live && live.target_session === block.target_session && live.picks ? live.picks : {};
  const items = list(block.picks).map(p => listRow(p, {prefix: provisional ? 'provisional' : 'tonight', live: moves[p && p.symbol] || null, sectorOf}))
    .filter(Boolean);
  const note = [str(block.label) || 'RESEARCH', block.state === 'PAST' ? str(block.title) : '', str(block.heading)].filter(Boolean).join(' · ');
  return {...base, note, items, empty: 'No picks on this list'};
}

/** The scanner shortlist's hook: no read serves a shortlist yet (ideas/desk_day.py retired the old one). Given its
 *  answer ({picks: [...]} in the watchlist pick shape) it makes the same rows; null keeps the rail without it. */
export function scannerShortlistSection(read, {sectorOf = null} = {}) {
  if (!read) return null;
  const items = list(read.picks).map(p => listRow(p, {prefix: 'shortlist', sectorOf})).filter(Boolean);
  return {...sectionBase(SHORTLIST_ID, 'Scanner shortlist'), note: str(read.heading) || 'RESEARCH', items, empty: 'Nothing on the shortlist'};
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

/** The rail with the lists placed right after Manual watch (or at the end when it is absent): the provisional list, the
 *  evening list, the scanner shortlist when it has a read, then the research rules fired today. */
export function withEveningLists(sections, {plan, planError = false, loop, loopError = false, live = null, sectorOf = null, shortlist = null} = {}) {
  const all = [...list(sections)];
  const at = all.findIndex(s => s.id === 'manual-watch');
  const lists = [listSection(plan, {provisional: true, error: planError, live, sectorOf}), listSection(plan, {error: planError, live, sectorOf}),
    scannerShortlistSection(shortlist, {sectorOf}), researchFiredSection(loop, {error: loopError})].filter(Boolean);
  all.splice(at >= 0 ? at + 1 : all.length, 0, ...lists);
  return all;
}
