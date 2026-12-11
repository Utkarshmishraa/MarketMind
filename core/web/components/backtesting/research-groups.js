// T-3635 (owner 15 Nov 2026: "page looks worst": ~120 near-identical cards, stock and index variants of one rule as two
// cards, FAST variants as paragraphs, 'Not graded' mixed in): Research › Results' research rules grouped by family, one
// row per rule with its stocks and index lines as cells, each fast variant nested under its base rule, and the rules not
// graded yet folded into one count per group; plus the numbers of the page's summary card. Pure: every grade and figure is
// the server's (switch_list of GET /api/ideas/backtest/view/my-strategies, the research-rules read); this only groups the
// rules by the registry's name convention (core/backtest/studies/research_rules.yaml: <FAMILY>_<rule>[_FAST]_<INDEX|STOCKS>).
import {GRADE_BADGE, alertMode} from './my-strategy-model';

export const RULE_GROUPS = Object.freeze([
  {id: 'osc', title: 'Oscillators', test: /^OSC_/},
  {id: 'xo', title: 'Crossovers', test: /^XO_/},
  {id: 'pattern', title: 'Price patterns', test: /^(ORB_|FLAG_|CUP_|DOUBLE_|TREND_PULLBACK|SWING_|BANKNIFTY_DOWN)/},
  {id: 'pub', title: 'Published rules', test: /^PUB_/},
  {id: 'setup', title: 'Setup variants', test: /^(MY_|EMA44_|BREAKOUT_|PULLBACK_)/},
  {id: 'contract', title: 'Option contract choice', test: /^CONTRACT_/},
  {id: 'econ', title: 'Market effects', test: /^ECON_/},
  {id: 'index', title: 'Index rules', test: /^IDX_/},   // T-3800: the index crossovers and the tuning searches are kinds of their own
  {id: 'tune', title: 'Tuning variants', test: /^(RETUNE_|TUNE_)/},
  {id: 'control', title: 'Controls', test: /^CONTROL_/},
  {id: 'other', title: 'Other rules', test: /./},
]);
const RANK = Object.freeze({PROVEN: 0, 'SMALL EDGE': 1, 'NO EDGE': 2});
export const EDGE = g => g === 'PROVEN' || g === 'SMALL EDGE';
const rank = g => RANK[g] ?? 3;

/** "OSC_RSI7_30_70_FAST_STOCKS" -> {base: 'OSC_RSI7_30_70', universe: 'stocks', fast: true}. */
export function splitName(key) {
  let k = String(key || '');
  const u = /_(INDEX|STOCKS)$/.exec(k);
  if (u) k = k.slice(0, -u[0].length);
  const fast = /_FAST$/.test(k);
  if (fast) k = k.slice(0, -5);
  return {base: k, universe: u ? u[1].toLowerCase() : 'one', fast};
}

/** A rule's short name: its title up to the first colon ("RSI(14) re-cross"); the full title stays the tooltip. */
export const shortTitle = title => String(title || '').replace(/^My strategy \(live\):\s*/, '').split(':')[0].trim() || 'Rule';

/** The base a fast variant nests under: the same rule with the indicator's numbers dropped ("OSC_RSI7_30_70" -> "OSC_RSI_30_70"),
 *  else the first base of its group with the same indicator ("XO_EMA_5_13" -> "XO_EMA_9_21"), else none (it stands alone). */
export function baseOf(fastBase, bases) {
  const parts = fastBase.split('_');
  const plain = [parts[0], parts[1]?.replace(/\d+$/, ''), ...parts.slice(2)].join('_');
  if (bases.includes(plain)) return plain;
  const head = `${parts[0]}_${parts[1]?.replace(/\d+$/, '')}_`;
  return bases.find(b => b.startsWith(head)) || null;
}

const cellOf = row => ({grade: row.grade || null, badge: GRADE_BADGE[row.grade] || {word: 'Not graded', tone: 'mute'}, title: row.name});
const best = cells => Math.min(...Object.values(cells).map(c => rank(c.grade)));
const graded = cells => Object.values(cells).some(c => c.grade);

/** The switch_list's research-rule rows -> groups in RULE_GROUPS order, each {id, title, rules, waiting, edges, total}: a rule
 *  {key, name, title, cells: {stocks?, index?, one?}, fast: [{key, name, title, cells}]}, an edge first; a rule with no graded
 *  line (its fast variants included) is only counted in `waiting`. */
// T-3800: a no-signal control (CONTROL_*) is a baseline, never a rule: it is not counted or listed as one anywhere
export const isResearchRule = r => r?.kind === 'rule' && !String(r.key || '').startsWith('CONTROL_');

export function ruleGroups(switchRows) {
  const rules = (Array.isArray(switchRows) ? switchRows : []).filter(isResearchRule);
  const byBase = new Map();
  for (const r of rules) {
    const {base, universe, fast} = splitName(r.key);
    const id = `${base}${fast ? '_FAST' : ''}`;
    const e = byBase.get(id) || {key: id, base, fast, name: shortTitle(r.name), title: r.name, cells: {}, list: []};
    e.cells[universe] = cellOf(r);
    e.list.push(r);
    byBase.set(id, e);
  }
  const all = [...byBase.values()];
  const bases = all.filter(e => !e.fast).map(e => e.base);
  const top = all.filter(e => !e.fast).map(e => ({...e, fast: []}));
  const index = new Map(top.map(e => [e.base, e]));
  for (const f of all.filter(e => e.fast)) {
    const home = index.get(baseOf(f.base, bases));
    const row = {key: f.key, name: f.name, title: f.title, cells: f.cells};
    if (home) home.fast.push(row); else top.push({...row, base: f.base, fast: [], alone: true});
  }
  const groups = RULE_GROUPS.map(g => ({...g, rules: [], waiting: 0, edges: 0, total: 0}));
  for (const r of top) {
    const g = groups.find(x => x.test.test(r.base));
    const cellsAll = [r.cells, ...r.fast.map(f => f.cells)];
    g.total += 1;
    if (!cellsAll.some(graded)) { g.waiting += 1; continue; }
    if (cellsAll.some(c => Object.values(c).some(x => EDGE(x.grade)))) g.edges += 1;
    g.rules.push({...r, rank: Math.min(...cellsAll.map(best))});
  }
  return groups.filter(g => g.total).map(({test, ...g}) => ({...g,
    rules: g.rules.sort((a, b) => a.rank - b.rank || a.name.localeCompare(b.name))}));
}

const num = v => (typeof v === 'number' && Number.isFinite(v) ? v : null);

/** The summary card's numbers: live setups, live setups with an edge, research lines scored of all lines, rules with an edge,
 *  and the last run dates (research night, backtest finish), each as the server sent it; null where a read is missing. */
export function resultsSummary({strategies, switchRows, research, backtestFinished}) {
  const list = Array.isArray(strategies) ? strategies : null;
  const rules = (research?.rules || []).filter(r => !String(r.name || '').startsWith('CONTROL_'));
  const lines = rules.flatMap(r => Object.values(r.tiers || {}));
  const ruleRows = (Array.isArray(switchRows) ? switchRows : []).filter(isResearchRule);
  // T-3800: the lines scored as the nightly run counts them (coverage: every registered line), the same figure on the
  // Research rules card; the tiers' own count where an older read has no coverage
  const cov = research?.coverage || {};
  return {
    live: list ? list.filter(s => alertMode(s) === 'live').length : null,
    liveEdge: list ? list.filter(s => alertMode(s) === 'live' && EDGE(s.grade)).length : null,
    setups: list ? list.length : null,
    linesScored: research ? num(cov.lines_scored) ?? lines.filter(t => t.tier && t.tier !== 'NOT SCORED YET').length : null,
    lines: research ? num(cov.lines_registered) ?? lines.length : null,
    ruleEdges: ruleRows.filter(r => EDGE(r.grade)).length,
    rules: ruleRows.length,
    researchNight: research?.session || null,
    researchMinutes: num(research?.minutes),
    backtestFinished: backtestFinished || null,
  };
}
