// Owner 16 Nov 2026 (Ideas redesign by alert kind): the page's kind switcher over the ONE prepared read. The server
// (core/ideas/desk_view_kinds.py) gives every row its kind, side, underlying and the kind's fact row, and the view its
// switcher (`kinds`: what each kind watches, its side chips, a side MarketMind does not produce with its plain line).
// This file only counts and filters the served rows by kind, side and underlying, and says why a kind is empty.
// Pure: no DOM, fetch, storage or clock. Retires the 13 Nov instrument / side / index buttons (T-3462, T-3660).
import {INDEX_LIST, indexRoot} from '@/lib/indices';
import {istDateWeekday} from '@/lib/ist-format';

/** The switcher, in the owner's order. */
export const KINDS = Object.freeze([['index_options', 'Index options'], ['stock_options', 'Stock options'],
  ['stocks', 'Stocks'], ['strategies', 'Strategies and hedges'], ['all', 'All']]);
export const KIND_IDS = Object.freeze(KINDS.map(([k]) => k));
export const NOT_YET = 'MarketMind does not produce these yet.';

/** T-4308 item 1 (live 20 Nov: the Stocks and Strategies tabs still listed 'NIFTY 50: a candle closing above 25,514.30'): a
 *  silence line that opens with an index name is the INDEXES' level; it shows under Index options and All only. Another kind
 *  keeps the lines about its own names, and when none is left says so in the card's own words. Pure: the silence to draw. */
const INDEX_LINE = /^(NIFTY|Bank NIFTY|BANKNIFTY|FINNIFTY|MIDCPNIFTY|Midcap NIFTY|SENSEX|BANKEX)(?![A-Za-z])/i;
export function silenceFor(silence, kind) {
  if (!silence || !kind || kind === 'all' || kind === 'index_options') return silence || null;
  const own = (Array.isArray(silence.changes) ? silence.changes : []).filter(c => !INDEX_LINE.test(String(c?.text || '')));
  return own.length === (silence.changes || []).length ? silence
    : {...silence, changes: own, none_named: own.length ? silence.none_named : 'No levels are named for this kind. The index levels are under Index options.'};
}

// A body served before the kinds existed (a replay or review day read from an older build): the rows' group says the
// kind, the label the side, and the switcher falls back to these sides (the words the server serves today).
const GROUP_KIND = Object.freeze({index_option: 'index_options', index_level: 'index_options', stock_option: 'stock_options',
  stock: 'stocks', strategy: 'strategies', pick: 'stock_options'});
const OPTION_SIDES = [{id: 'call', label: 'Buy calls', produced: true}, {id: 'put', label: 'Buy puts', produced: true},
  {id: 'sell', label: 'Sell options', produced: false, line: NOT_YET}];
const FALLBACK = Object.freeze({
  index_options: {title: 'Index options', watches: '', covers: [], sides: OPTION_SIDES},
  stock_options: {title: 'Stock options', watches: '', covers: [], sides: OPTION_SIDES},
  stocks: {title: 'Stocks', watches: '', covers: [], sides: [{id: 'buy', label: 'Buy', produced: true}]},
  strategies: {title: 'Strategies and hedges', watches: '', covers: [], sides: [
    {id: 'debit', label: 'Debit spreads and straddles', produced: true}, {id: 'credit', label: 'Credit spreads and condors', produced: true},
    {id: 'hedge', label: 'Hedges for your holdings', produced: false, line: NOT_YET}]},
});

/** {kindId: {id, title, watches, covers, sides}} from the served `kinds` (each kind the server did not send falls back). */
export function kindCatalogue(body) {
  const served = Object.fromEntries((Array.isArray(body?.kinds) ? body.kinds : []).filter(k => k && FALLBACK[k.id]).map(k => [k.id, k]));
  return Object.fromEntries(Object.entries(FALLBACK).map(([id, f]) => {
    const s = served[id] || {};
    const sides = (Array.isArray(s.sides) && s.sides.length ? s.sides : f.sides).filter(x => x && x.id && x.label)
      .map(x => ({id: String(x.id), label: String(x.label), produced: x.produced !== false, line: x.line || (x.produced === false ? NOT_YET : null)}));
    return [id, {id, title: s.title || f.title, watches: typeof s.watches === 'string' ? s.watches : f.watches,
      covers: Array.isArray(s.covers) ? s.covers.map(String) : f.covers, sides}];
  }));
}

/** The row's kind: served, else its group (an older body); null = a row with no instrument of its own (All only). */
export const rowKind = row => (row && 'idea_kind' in row ? row.idea_kind || null : GROUP_KIND[row?.group] || null);

/** The row's side: served, else its label ("Buy NIFTY NOV 25300 CE" = call; "Buy PNB" = buy; "Sell X" = sell). */
export function rowSide(row) {
  if (row && 'side' in row) return row.side || null;
  const label = String(row?.label || '').toUpperCase();
  if (label.startsWith('SELL ')) return 'sell';
  const m = label.match(/(?:\d|\b)(CE|PE)\b/);
  if (m) return m[1] === 'CE' ? 'call' : 'put';
  return label.startsWith('BUY ') && rowKind(row) === 'stocks' ? 'buy' : null;
}

/** The row's underlying: served, else (an older body) an index root of its label. */
export function rowUnder(row) {
  if (row && row.underlying) return String(row.underlying);
  const words = String(row?.label || '').trim().split(/\s+/);
  return indexRoot(/^(buy|sell)$/i.test(words[0] || '') ? words[1] : words[0]) || null;
}

const keep = (row, kind, side, under) => (kind === 'all' || rowKind(row) === kind) && (side === 'all' || rowSide(row) === side)
  && (under === 'all' || rowUnder(row) === under);

/** The sections with only the chosen kind, side and underlying; the bands stay (act now / watch / info), each with its rows. */
export const kindSections = (sections, kind = 'all', side = 'all', under = 'all') => (sections || [])
  .map(s => ({...s, rows: s.rows.filter(r => keep(r, kind, kind === 'all' ? 'all' : side, kind === 'all' ? 'all' : under))}));

/** T-3637 (owner 15 Nov 2026: off-market Ideas was one small card and an empty page): with the market closed and nothing
 *  to act on or watch, the list is what is set up for the next open (every live row, open) and the last session's ideas
 *  with their outcomes (the server's review of the session in hand, `?review=today`), labelled 'Last session'. Its keys
 *  are kept apart from the live rows'. In session, or with a row to act on or watch, the bands stay as they are. */
export function offMarketSections(sections, review, closed) {
  const live = sections || [];
  if (!closed || live.some(s => (s.id === 'act' || s.id === 'watch') && s.rows.length)) return live;
  const last = (Array.isArray(review?.rows) ? review.rows : []).filter(r => r && r.kind !== 'level' && r.kind !== 'pick')
    .map(r => ({...r, key: `last:${r.key}`}));
  const day = review?.session ? istDateWeekday(review.session) : '';
  return [{id: 'next', title: 'Set for the next open', open: true, rows: live.flatMap(s => s.rows)},
    {id: 'last', title: `Last session${day ? ` · ${day}` : ''}`, open: true, rows: last}];
}

/** T-4056 reopened (live 19 Nov 2026, before the open: choosing 'Stocks' swapped Act now / Watch / Info for 'Set for
 *  the next open' / 'Last session', because the off-market swap was decided on the rows left after the choice): which
 *  groups the page draws is decided on every idea (`base`), then the kind, side and underlying choice filters their
 *  rows. The same groups, in the same places, under every choice; a group with nothing under the choice stays, empty. */
export function pageSections(base, pick, review, closed) {
  return kindSections(offMarketSections(base, review, closed), pick?.kind, pick?.side, pick?.under);
}

const allRows = sections => (sections || []).flatMap(s => s.rows);

/** Row counts of every kind button (All counts every row). */
export function kindCounts(sections) {
  const rows = allRows(sections);
  return Object.fromEntries(KIND_IDS.map(k => [k, rows.filter(r => keep(r, k, 'all', 'all')).length]));
}

// what a row is, in a band head's words (the served row `kind`), in the order the head says them
const MIX_WORDS = Object.freeze([['idea', 'idea', 'ideas'], ['level', 'index level', 'index levels'],
  ['pick', 'watch-list name', 'watch-list names'], ['strategy', 'strategy or hedge idea', 'strategy or hedge ideas'],
  ['waiting', 'approved, waiting for your buy', 'approved, waiting for your buy'], ['setup', 'setup of today', 'setups of today'],
  ['alert', 'alert', 'alerts'], ['review', 'holding review', 'holding reviews']]);

/** T-4033 (live 17 Nov 2026: the head read "Watch 24" over 13 Buy cards while the top line said "Not ready 13"): what a
 *  band's count is made of when it is not ideas alone: "13 ideas, 7 index levels, 4 watch-list names". The parts add up
 *  to the band's count, which is the top line's Watch (or Info) figure under 'All' (T-3825: the server counts the same
 *  rows). '' for a band of one kind of row (the count says it all), an empty band, and Act now (its own two parts). */
export function bandMix(band) {
  const rows = band && band.id !== 'act' && Array.isArray(band.rows) ? band.rows : [];
  const known = new Set(MIX_WORDS.map(([kind]) => kind));
  const count = kind => rows.filter(r => (known.has(r?.kind) ? r.kind : 'other') === kind).length;
  const parts = [...MIX_WORDS, ['other', 'other row', 'other rows']].map(([kind, one, many]) => [count(kind), one, many])
    .filter(([n]) => n > 0);
  return parts.length > 1 ? parts.map(([n, one, many]) => `${n} ${n === 1 ? one : many}`).join(', ') : '';
}

/** The side chips of a kind with their counts under the chosen underlying; `waiting`: rows of the kind with no side yet
 *  (an index level watches both sides). */
export function sideChips(sections, catalogue, kind, under = 'all') {
  const k = catalogue?.[kind];
  if (!k) return {chips: [], waiting: 0, watching: 0};
  const rows = allRows(sections).filter(r => keep(r, kind, 'all', under));
  // T-4265 (live 20 Nov: '13 watching' over a Watch band of 0): only the rows in the Watch band are 'watching'; the others
  // sit in another band (Info), and the line says so
  const watching = (sections || []).filter(s => s.id === 'watch').flatMap(s => s.rows).filter(r => keep(r, kind, 'all', under) && rowSide(r) === null).length;
  const waiting = rows.filter(r => rowSide(r) === null).length;
  return {chips: k.sides.map(s => ({...s, n: rows.filter(r => rowSide(r) === s.id).length})), waiting, watching};
}

const indexLabel = sym => INDEX_LIST.find(i => i.symbol === sym)?.label || sym;

/** The underlyings a kind covers, with their row counts under the chosen side: what the kind watches (served covers:
 *  the indices) first, then any other underlying a row is about. A kind with no covers lists only its rows' underlyings. */
export function underChips(sections, catalogue, kind, side = 'all') {
  const k = catalogue?.[kind];
  if (!k) return [];
  const rows = allRows(sections).filter(r => keep(r, kind, side, 'all'));
  const names = [...k.covers];
  for (const r of rows) { const u = rowUnder(r); if (u && !names.includes(u)) names.push(u); }
  // `covered`: one of the names the kind itself watches (T-3926: these keep their chip, underControl)
  return names.map(id => ({id, label: indexRoot(id) ? indexLabel(indexRoot(id)) : id, n: rows.filter(r => rowUnder(r) === id).length,
    ...(k.covers.includes(id) ? {covered: true} : {})}));
}

/** T-4006 (live 19 Nov 2026: BANKEX, Fin NIFTY and NIFTY Next 50 looked like silence while their option ideas were cut for
 *  a quote that did not change): the served one-line-per-index notices (`thin_indices`, core/ideas/desk_view_thin.py), drawn
 *  under Index options for the chosen index, or every index when none is chosen. The words are the server's. */
export function thinLines(body, kind = 'all', under = 'all') {
  if (kind !== 'index_options') return [];
  return (Array.isArray(body?.thin_indices) ? body.thin_indices : [])
    .filter(x => x && typeof x.text === 'string' && x.text && (under === 'all' || x.underlying === under))
    .map(x => ({id: String(x.underlying || x.label || x.text), text: x.text}));
}

/** The plain line of an empty choice: a side MarketMind does not produce says so; an empty kind says what it watches.
 *  Null when the choice has rows. */
export function emptyLine(catalogue, kind, side, n) {
  if (n > 0 || kind === 'all') return null;
  const k = catalogue?.[kind];
  if (!k) return null;
  const s = k.sides.find(x => x.id === side);
  if (s && !s.produced) return s.line || NOT_YET;
  return [`Nothing in ${k.title} right now.`, k.watches].filter(Boolean).join(' ');
}

// ── owner 17 Nov 2026 ("why so many buttons now here": ~50 underlying chips and zero-count sides above the first card) ──
/** More underlyings than this draw as a find box plus the top few chips. */
export const UNDER_CHIPS_MAX = 6;
export const UNDER_TOP = 5;

/** The side chips worth drawing: a side with ideas, or the chosen one (a remembered choice stays reachable). No row at
 *  all when at most one side has ideas and no single side is chosen (the one side is the same as Every side).
 *  T-3926 (live 17 Nov 2026: the side chips vanished when NIFTY 50 or BANKEX was chosen and showed for Midcap NIFTY):
 *  which sides are drawn is decided on the whole kind (`kindChips`: the sides' counts under every underlying), so the
 *  row stays in place under an underlying choice; `chips` carries the counts under that choice (a side may read 0). */
export function visibleSides(chips, side = 'all', kindChips = chips) {
  const has = new Set((kindChips || []).filter(c => c.n > 0).map(c => c.id));
  const shown = (chips || []).filter(c => has.has(c.id) || c.id === side);
  return side === 'all' && has.size <= 1 ? [] : shown;
}

/** The underlying control: up to UNDER_CHIPS_MAX underlyings stay chips; more draw a few chips plus a find box listing
 *  every underlying with ideas and its count; a chosen one that has no chip is one removable chip.
 *  T-3926 (live 17 Nov 2026: Index options drew NIFTY 50, Bank NIFTY, Fin NIFTY, Midcap NIFTY and BANKEX, 23 of its 29
 *  ideas; SENSEX with 3 ideas and NIFTY Next 50 had no chip): a name the kind itself watches (`covered`, the served
 *  covers: the indices) always keeps its chip while it has ideas; the top-few cut (UNDER_TOP by ideas, ties in the
 *  served order) is only for the names beyond them (the ~50 stocks of Stock options, the indices not watched yet).
 *  -> {chips, find: [{id, label, n}] | null, picked: {id, label, n} | null} */
export function underControl(unders, under = 'all') {
  const list = unders || [];
  if (list.length <= UNDER_CHIPS_MAX) return {chips: list, find: null, picked: null};
  const withIdeas = list.filter(u => u.n > 0);
  const watched = withIdeas.filter(u => u.covered);
  const top = withIdeas.filter(u => !u.covered).sort((a, b) => b.n - a.n).slice(0, Math.max(0, UNDER_TOP - watched.length));
  const chips = list.filter(u => watched.includes(u) || top.includes(u));
  const chosen = under === 'all' ? null : list.find(u => u.id === under) || {id: under, label: under, n: 0};
  return {chips, find: withIdeas.length > chips.length ? withIdeas : null, picked: chosen && !chips.includes(chosen) ? chosen : null};
}

/** The find box's words by kind: "Find a stock: 50 with ideas". */
export function findWords(kind, n) {
  const what = kind === 'index_options' ? 'an index' : kind === 'strategies' ? 'an underlying' : 'a stock';
  return `Find ${what}: ${n} with ideas`;
}

/** The tooltip of a kind chip: what it watches and the sides MarketMind does not produce (owner 17 Nov 2026: these
 *  sentences no longer take rows above the list). */
export const kindHelp = (catalogue, kind) => [catalogue?.[kind]?.watches, ...notProduced(catalogue, kind)].filter(Boolean).join(' ') || undefined;

/** The lines of every side MarketMind does not produce for a kind ("Sell options: MarketMind does not produce these yet."). */
export const notProduced = (catalogue, kind) => (catalogue?.[kind]?.sides || []).filter(s => !s.produced)
  .map(s => `${s.label}: ${s.line || NOT_YET}`);

/** The row's kind fact row as served ([{name, value}]); the row's numbers for a row with none. */
export function rowFacts(row) {
  const facts = (Array.isArray(row?.facts) ? row.facts : []).filter(f => f && f.name && f.value);
  return facts.length ? facts : (Array.isArray(row?.numbers) ? row.numbers : []).filter(n => n && n.name && n.value);
}

/** A Strategy idea's legs as served. */
export const rowLegs = row => (Array.isArray(row?.legs) ? row.legs.filter(l => typeof l === 'string' && l) : []);

const HEDGE_NAMES = Object.freeze({protective_put: 'Protective put', covered_call: 'Covered call', collar: 'Collar',
  index_put: 'NIFTY portfolio hedge', index_put_spread: 'NIFTY portfolio hedge (spread)'});
// the facts each experimental card leads with, in order (the server's names, core/ideas/hedge_ideas.py, option_sells.py)
const HEDGE_LEAD = ['You pay', 'You receive', 'Protection', 'Protects below', 'Upside cap', 'Break-even', 'Margin',
  'Most it can lose to expiry', 'Most it can lose', 'Most it pays'];
const SELL_LEAD = ['Credit', 'Margin', 'Return on margin', 'Take profit', 'Stop', 'Time exit'];

/**
 * Owner 16 Nov 2026: the proper card of an experimental kind (the rows were drawn generically), from the served row
 * only: a holding hedge (protective put, covered call, collar, the NIFTY portfolio hedge: cost or credit, protection
 * level, upside cap, break-even, margin, the over-hedge line), a single-leg option sell (credit, margin, return on margin,
 * the exits, "Loss is not limited" with the defined-risk spread beside it) and the holding review. null for any other row.
 * -> {kind, title, lead: [{name, value, tone}], warn, beside, lines, rest: the facts not led with}
 */
export function experimentalCard(row) {
  if (!row) return null;
  const facts = rowFacts(row);
  const pick = names => names.map(n => facts.find(f => f.name === n)).filter(Boolean);
  const rest = names => facts.filter(f => !names.includes(f.name));
  const lines = Array.isArray(row.lines) ? row.lines.filter(Boolean) : [];
  if (row.kind === 'review') {
    return {kind: 'review', title: 'Your holding review',
      lead: [{name: 'What the review says', value: row.status}, ...(row.numbers || []).filter(n => n && n.value)],
      warn: '', beside: '', lines: [...lines, 'Research, not advice: you decide, and you act in Kite.'], rest: []};
  }
  if (!row.experimental) return null;
  if (row.producer === 'sells') {
    const risk = facts.find(f => f.name === 'Risk')?.value || 'Loss is not limited';
    return {kind: 'sell', title: 'The option sell', lead: pick(SELL_LEAD).map(f => (f.name === 'Stop' ? {...f, tone: 'act'} : f)),
      warn: risk, beside: facts.find(f => f.name === 'Defined risk')?.value || '', lines,
      rest: rest([...SELL_LEAD, 'Risk', 'Defined risk'])};
  }
  if (row.producer === 'hedges') {
    const over = lines.find(l => /over-hedges|under-hedges/.test(l)) || '';
    return {kind: 'hedge', title: HEDGE_NAMES[row.template] || 'The hedge', lead: pick(HEDGE_LEAD), warn: over, beside: '',
      lines: lines.filter(l => l !== over), rest: rest(HEDGE_LEAD)};
  }
  return null;
}

/** The title of the selected row's first card, by what the row is. */
export function tradeTitle(row) {
  if (row?.kind === 'level' || row?.kind === 'pick') return 'What it watches';
  if (row?.kind === 'alert') return 'The alert';   // T-3917: was 'Details', an empty card
  const exp = experimentalCard(row);
  if (exp) return exp.title;
  const kind = rowKind(row);
  if (kind === 'strategies') return 'The setup';
  if (kind === 'stocks') return 'The stock trade';
  if (kind === 'index_options' || kind === 'stock_options') return 'The option trade';
  return 'Details';
}

/** Every string the switcher draws from one body (the screen-words test: no internal codes). */
export function kindStrings(body) {
  const cat = kindCatalogue(body);
  const out = [...KINDS.map(([, t]) => t)];
  for (const k of Object.values(cat)) out.push(k.title, k.watches, ...k.sides.flatMap(s => [s.label, s.line || '']), ...notProduced(cat, k.id));
  for (const r of Array.isArray(body?.rows) ? body.rows : []) out.push(...rowFacts(r).map(f => `${f.name} ${f.value}`), ...rowLegs(r), tradeTitle(r));
  return out.filter(Boolean);
}
