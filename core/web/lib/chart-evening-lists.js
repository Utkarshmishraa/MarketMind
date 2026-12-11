// @ts-nocheck  (moved out of components/chart, T-4022; its JSDoc types come with the lib conversion, T-4123)
// T-3235 (owner 8 Nov 2026: "do we have the watchlist that we get from backtest available on the charts page for quick
// review like other cards? no extra information which is already available on the dashboard"): two compact Charts rail
// sections after Manual watch. "Tonight's list": the premarket plan's tomorrow watchlist picks (the Dashboard's own
// query-core read, premarketPlan); "Research rules fired today": the research rule library's fired list (T-3231, the
// `research_rules` block of GET /api/ideas/research-loop). Each row is the name, its side, its level and one mark; a click
// opens that name's chart. Reasons, backtest / paper figures and stretch lines stay on Home and Backtest. Pure:
// no fetch, no clock; the services decide every pick, level, session and tier. RESEARCH: never an idea, an alert or an order.
// Owner 12 Nov 2026: the next session's lists in their own sections, each row with the Dashboard's pick fields (sector,
// CE / PE above or below the level, price, change against the previous close, distance to the level: lib/tomorrow-
// watchlist pickRow, one builder): "Early list (15:10)" while the in-session list is the one shown, "Evening list"
// once the after-close list is built. A row opens that name's chart with its trigger levels drawn as lines
// (listLevelLines). "Next up": the scanner's shortlist (GET /api/ideas/next-up) with the same fields.
import {fixed} from '@/lib/ui-core/money.js';
import {chartColor} from '@/lib/chart-palette';
import {pickRow as pickFacts} from '@/lib/tomorrow-watchlist';
import {istClock, istDateWeekday} from '@/lib/ist-format';
import deskRows from './desk-logic/desk-rows.js';
import {isIndexSymbol} from '@/components/chart/quick-contract';
import {indexName} from '@/lib/indices';

const TIERS = {PROVEN: ['Proven', 'act'], 'SMALL EDGE': ['Small edge', 'watch'], 'NO EDGE': ['No edge', 'info'],
  'NOT SCORED YET': ['Not scored yet', 'info']};   // T-3433: a line not scored yet is never graded
const tierWords = t => TIERS[t] || ['Not scored', 'unknown'];

export const TONIGHT_ID = 'tonight-list';
export const PROVISIONAL_ID = 'provisional-list';
export const SHORTLIST_ID = 'next-up';
export const RESEARCH_FIRED_ID = 'research-fired';

const str = v => (typeof v === 'string' ? v.trim() : v == null ? '' : String(v).trim());
const list = v => (Array.isArray(v) ? v : []);
const isNum = v => typeof v === 'number' && Number.isFinite(v);

/** The chart a row opens: an index (its root or spot name, 'NIFTY 50' -> NIFTY: desk-rows indexRoot, the one alias
 *  map) on its index chart, any other name on its stock chart (as Manual watch rows open them). */
export function chartOf(symbol) {
  const s = symbol.toUpperCase();
  const root = deskRows.indexRoot(s);
  return root && isIndexSymbol(root) ? {kind: 'index', symbol: root, label: indexName(root)} : {kind: 'stock', symbol: s, label: s};
}

/** T-3994: a list row is named as its chart is (an index by the one display-name list, 'NIFTY BANK' -> 'Bank NIFTY'), then its side. */
function row(key, symbol, side, sub, levels = []) {
  const chart = chartOf(symbol);
  return {key, kind: 'list', symbol, label: [chart.label, side].filter(Boolean).join(' · '), sub, selection: {...chart, ...(levels.length ? {levels} : {})}};
}

/** A list row's side in plain words (the menu's chip and the level line on the chart). */
export const SIDE_WORDS = {CE: 'Up', PE: 'Down', long: 'Up', short: 'Down', 'both ways': 'Both ways'};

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
  return row(`${prefix}:${symbol}`, symbol, sideWord(p.plain && p.plain.direction),
    [f.sector, levelWords, f.price === 'No price' ? '' : `${f.price}${f.at ? ` ${f.at}` : ''}`, f.change, f.distance,
      p.against_market === true ? 'against the market' : ''].filter(Boolean).join(' · '), levels);
}

/** The chosen list row's trigger levels as chart lines (dashed, titled with the side and the level). */
export function listLevelLines(selection) {
  return list(selection && selection.levels).filter(l => isNum(l.level)).map((l, i) => ({id: `list-level:${i}`, group: 'idea',
    title: `${SIDE_WORDS[l.side] ? `${SIDE_WORDS[l.side]} level` : 'Level'} ${fixed(l.level)}`, price: l.level, color: chartColor(l.side === 'PE' ? 'down' : 'up'), lineWidth: 1, lineStyle: 2}));
}

const sectionBase = (id, title) => ({id, title, open: true, items: [], note: ''});

/** A list section from the premarket plan's `tomorrow_watchlist` block: `provisional` true for the in-session list
 *  (owner 11 Nov 2026), false for the after-close one. Only the list the service shows fills its section; the other
 *  says when it is built. The note names the session the list is for. */
export function listSection(plan, {provisional = false, error = false, live = null, sectorOf = null} = {}) {
  const id = provisional ? PROVISIONAL_ID : TONIGHT_ID;
  const base = sectionBase(id, provisional ? 'Early list (15:10)' : 'Evening list');
  const when = provisional ? 'Fills at about 15:10 on a trading day, for the next session' : 'Fills after the close, for the next session';
  const block = plan && plan.tomorrow_watchlist;
  if (!block || typeof block !== 'object') {
    return {...base, empty: error ? 'The list could not be read' : plan ? when : 'Reading the list…'};
  }
  if (block.state === 'NONE' || !block.target_session || (block.provisional === true) !== provisional) return {...base, empty: when};
  const moves = live && live.target_session === block.target_session && live.picks ? live.picks : {};
  const items = list(block.picks).map(p => listRow(p, {prefix: provisional ? 'provisional' : 'tonight', live: moves[p && p.symbol] || null, sectorOf}))
    .filter(Boolean);
  const note = [block.state === 'PAST' ? str(block.title) : '', str(block.heading), 'research, not alerts'].filter(Boolean).join(' · ');
  return {...base, note, items, empty: 'No picks on this list'};
}

/** One Next up entry (ideas/ideas/next_up.py view) in the watchlist pick shape: its side and level, and its close at
 *  the newest 5-minute candle against the previous session's close, so its row has the Dashboard's fields. */
export function nextUpPick(x) {
  const side = str(x && x.side);
  const closed = isNum(x && x.close);
  return {symbol: str(x && x.symbol), close: closed ? x.close : null, previous_close: isNum(x && x.previous_close) ? x.previous_close : null,
    sector: str(x && x.sector), plain: {direction: side},
    live: {state: closed ? 'LIVE' : 'WAITING', price: closed ? x.close : null, reference: isNum(x && x.previous_close) ? x.previous_close : null,
      at: x && x.close_at ? `${istClock(x.close_at)} close` : '', triggers: isNum(x && x.level) ? [{level: x.level, side}] : []}};
}

/** "Next up" (owner 12 Nov 2026): the scanner's shortlist (GET /api/ideas/next-up), the names most likely to reach
 *  their level next, each with the same fields as the lists. Off-market it says when it scans. */
export function nextUpSection(read, {error = false, sectorOf = null} = {}) {
  const base = sectionBase(SHORTLIST_ID, 'Next up (in session)');
  if (!read) return {...base, empty: error ? 'Next up could not be read' : 'Reading Next up…'};
  if (read.state !== 'READY') return {...base, empty: read.state === 'NONE' || !str(read.note) ? 'Fills in session: names near their level at each 5-minute close' : str(read.note)};
  const picks = list(read.shortlist).map(nextUpPick).filter(p => p.symbol);
  const sectors = new Map(picks.map(p => [p.symbol, p.sector]));
  const of = sym => (sectorOf && sectorOf(sym)) || sectors.get(sym) || '';
  const at = read.at ? istClock(read.at) : '';
  return {...base, note: [at ? `at the ${at} close` : '', isNum(read.scanned) ? `${read.scanned} names scanned` : '', 'research, not alerts'].filter(Boolean).join(' · '),
    items: picks.map(p => listRow(p, {prefix: 'next-up', live: p.live, sectorOf: of})).filter(Boolean), empty: 'Nothing near its level yet'};
}

/** What a re-searched rule is called ("(retuned)" did not say what had changed). */
export const RETUNED = '(new settings searched)';

/** T-3813 (owner 17 Nov 2026: the rail printed all 4,105 signals of 16 Nov row by row under raw rule text): a rule's
 *  plain name from its title, the rule's settings dropped ("Retune: RSI(9) through 50; F&O stocks, sample 1 in 4 ..."
 *  -> "RSI(9) through 50 (new settings searched)", "Options lane bearish PE scenarios in a NIFTY downtrend: S1 ..." -> "Options lane
 *  bearish PE scenarios in a NIFTY downtrend", "My strategy (live): Stock breakout, DEMA 9/20, 45 min" -> "My strategy:
 *  Stock breakout, DEMA 9/20, 45 min"). The full title stays the heading's tooltip. */
export function plainRuleName(title, rule = '') {
  const t = str(title) || str(rule) || 'Research rule';
  // "Retune (live My strategy banknifty-trend-calls-same-day): ..." names a saved strategy by its file name: say it in words
  const named = /^Retune \((?:live|research-status) My strategy ([^)]+)\)/i.exec(t);
  if (named) return `${named[1].replace(/-/g, ' ')} ${RETUNED}`;
  // "Sideways-day filter: EMA 9/20 cross, 30 min breakout (live My strategy): ..." names the filter and what it filters
  const filter = /^(Sideways-day filter): ([^:]*?)(?: \(live My strategy\))?:/i.exec(t);
  if (filter) return `${filter[1]} on ${filter[2]}`;
  const m = /^(Retune|My strategy \(live\))\s*:\s*/i.exec(t);
  let rest = (m ? t.slice(m[0].length) : t).split(';')[0].trim();
  if (!m) rest = rest.split(': ')[0].trim();
  // an aside about how the rule was built ("(the family's own cost)", "(the ADX filter on the existing MACD row)") is not a trader's name for it
  rest = rest.replace(/\s*\(the [^)]*\b(?:family|existing)\b[^)]*\)/gi, '').trim();
  if (!rest) rest = t;
  if (!m) return rest;
  return /^retune$/i.test(m[1]) ? `${rest} ${RETUNED}` : `My strategy: ${rest}`;
}

const TIER_RANK = {PROVEN: 0, 'SMALL EDGE': 1, 'NO EDGE': 2, 'NOT SCORED YET': 3};
const signalWord = n => `${n.toLocaleString('en-IN')} signal${n === 1 ? '' : 's'}`;

/** The fired signals as rail rows, ONE row per rule x name (a rule's lines, timeframes and stops that fired on the
 *  same name are one row with their count; a name that fired up and down is one row saying both ways), grouped by the
 *  rule's plain name: the groups with an edge first, then the smaller groups (a strategy's own signals before a sweep's
 *  hundreds). Each row carries its group's name, full title, row count and signal count so the rail heads the group once. */
export function firedRows(fired) {
  const groups = new Map();
  for (const x of list(fired)) {
    const symbol = str(x && x.symbol);
    if (!symbol) continue;
    const rule = str(x.rule) || str(x.title);
    const g = groups.get(rule) || {rule, name: plainRuleName(x.title, x.rule), title: str(x.title), tier: str(x.tier), rows: new Map(), signals: 0};
    g.signals += 1;
    const r = g.rows.get(symbol) || {x, symbol, sides: new Set(), levels: [], signals: 0};
    r.sides.add(str(x.side));
    r.signals += 1;
    if (isNum(x.level) && !r.levels.includes(x.level)) r.levels.push(x.level);
    g.rows.set(symbol, r);
    groups.set(rule, g);
  }
  const ordered = [...groups.values()].sort((a, b) => (TIER_RANK[a.tier] ?? 4) - (TIER_RANK[b.tier] ?? 4) || a.rows.size - b.rows.size || a.name.localeCompare(b.name));
  return ordered.flatMap(g => [...g.rows.values()].map(r => {
    // T-4311 item 4 (live 10 Dec: '360ONE Down / 360ONE Up' side by side): both ways is one row that gives no direction
    const side = r.sides.size > 1 ? 'both ways' : [...r.sides][0];
    const level = r.levels.length === 1 ? `level ${fixed(r.levels[0])}`
      : r.levels.length > 1 ? `levels ${fixed(Math.min(...r.levels))} to ${fixed(Math.max(...r.levels))}` : '';
    return {...row(`fired:${g.rule}:${r.symbol}`, r.symbol, side,
      [level, signalWord(r.signals), r.sides.size > 1 ? 'no direction from this rule' : '', `${tierWords(r.x.tier)[0]} on past data`].filter(Boolean).join(' · ')),
    group: g.name, groupTitle: g.title, groupRows: g.rows.size, groupSignals: g.signals};
  }));
}

/** The "Research signals" section from the research-loop answer (its `research_rules` block): one row per rule x name x
 *  side, grouped by rule with a count. The note says whose session they are (today's after the close, else the last
 *  session's) and that they are research, never alerts. */
export function researchFiredSection(loop, {error = false, today = null} = {}) {
  const block = loop && loop.research_rules;
  const base = {id: RESEARCH_FIRED_ID, title: 'Research signals', open: true, items: [], note: ''};
  if (!block || block.state !== 'OK') {
    return {...base, empty: error ? 'Research signals could not be read' : loop || block ? 'Built each night after the close' : 'Reading the research signals…'};
  }
  const day = istDateWeekday(block.session);
  const whose = !day ? 'Research signals' : today && block.session === today ? `Today's research signals (${day})` : `Last session's research signals (${day})`;
  return {...base, note: `${whose} · research only, not alerts`, items: firedRows(block.fired), empty: 'No research rule fired that session'};
}

/** The rail with the lists placed right after Manual watch (or at the end when it is absent): the provisional list, the
 *  evening list, Next up (the scanner's shortlist), then the research rules fired today. */
export function withEveningLists(sections, {plan, planError = false, loop, loopError = false, live = null, sectorOf = null, nextUp = null, nextUpError = false, today = null} = {}) {
  const all = [...list(sections)];
  const at = all.findIndex(s => s.id === 'manual-watch');
  const lists = [listSection(plan, {provisional: true, error: planError, live, sectorOf}), listSection(plan, {error: planError, live, sectorOf}),
    nextUpSection(nextUp, {error: nextUpError, sectorOf}), researchFiredSection(loop, {error: loopError, today})];
  all.splice(at >= 0 ? at + 1 : all.length, 0, ...lists);
  return all;
}
