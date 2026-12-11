'use client';
// Owner 11 Dec 2026: Research › Strategies' second card, only the research rules that have an edge after costs (one row a
// rule with its stocks and index grades), and the page's four key numbers. RESEARCH, not certified: nothing here raises an
// idea, an alert or an order.
import Loading from '@/components/ui/Loading';
import {istDateWeekday} from '@/lib/ist-format';
import {fixed} from '@/lib/ui-core/money.js';
import {EDGE, ruleGroups, resultsSummary} from './research-groups';
import own from './BacktestScreens.module.css';
import {Chip} from '@/components/ui';

export const RULE_COLUMNS = Object.freeze(['Rule', 'Stocks', 'Index']);
export const FAMILIES_RULES_HELP = 'Research rules the nightly run grades with an edge after costs. Research only: never an alert.';

function Cell({cell, label}) {
  if (!cell) return <td data-label={label}>—</td>;
  return <td data-label={label}><Chip tone={cell.badge.tone} data-testid="rule-cell" data-grade={cell.grade || 'NONE'}
    title={cell.title}>{cell.badge.word}</Chip></td>;
}

const cellsOf = cells => (cells.one && !cells.stocks && !cells.index ? {stocks: cells.one, index: null, one: true} : {stocks: cells.stocks, index: cells.index});

const hasEdge = rule => [rule, ...(rule.fast || [])].some(r => Object.values(r.cells).some(c => EDGE(c.grade)));

/** The card from the my-strategies read `q` (its switch_list): the rules with an edge, nothing else. */
export function ruleFamiliesCard(q) {
  const base = {id: 'research-families', title: 'Research rules with an edge', w: 1, help: FAMILIES_RULES_HELP};
  if (q.isPending) return {...base, urgency: 'info', body: <Loading label="Loading…" lines={1} />};
  if (q.isError) return {...base, urgency: 'info', state: 'na', reason: `Could not be read: ${q.error.message}`};
  const rows = q.data?.switch_list;
  if (!Array.isArray(rows)) return {...base, urgency: 'info', state: 'na', reason: `Could not be read: ${q.data?.parts?.my_strategies?.reason || 'no reason given'}`};
  const edges = ruleGroups(rows).flatMap(g => g.rules).filter(hasEdge);
  return {...base, urgency: edges.length ? 'watch' : 'info', count: edges.length,
    body: edges.length ? <div className={own.tableWrap} data-testid="research-families"><table className={`${own.table} ${own.stackTable}`}>
      <thead><tr>{RULE_COLUMNS.map(c => <th key={c} scope="col">{c}</th>)}</tr></thead>
      <tbody>{edges.map(rule => { const c = cellsOf(rule.cells); return <tr key={rule.key} data-testid="research-rule" data-key={rule.key}>
        <th scope="row" data-label={RULE_COLUMNS[0]} title={rule.title}>{rule.name}</th>
        <Cell cell={c.stocks} label={RULE_COLUMNS[1]} /><Cell cell={c.index} label={RULE_COLUMNS[2]} />
      </tr>; })}</tbody>
    </table></div> : <p className="ui-state">No research rule has an edge yet.</p>,
    footer: 'Nightly · research · never an alert'};
}

const n = v => (v == null ? '—' : fixed(v, 0));
const day = v => (v ? istDateWeekday(v) : 'not run yet');

export const SUMMARY_HELP = 'Your setups now, and when the last backtest ran.';
export function summaryKpis({mine, run}) {
  const loading = Boolean(mine.isPending);
  const s = resultsSummary({strategies: mine.data?.my_strategies?.strategies, switchRows: mine.data?.switch_list,
    research: null, backtestFinished: run.data?.run?.backtest?.finished_at});
  const from = (query, source) => ({source, closed: false, ...(query?.dataUpdatedAt > 0 ? {asOf: query.dataUpdatedAt} : {})});
  const tile = (id, label, value, extra = {}) => ({id, label, help: SUMMARY_HELP, loading, value: loading ? null : value, ...extra});
  const unread = v => (v == null ? 'My strategies not read' : undefined);
  const paper = Array.isArray(mine.data?.my_strategies?.strategies) ? mine.data.my_strategies.strategies.filter(x => x.enabled && x.paper_only).length : null;
  return [
    tile('live', 'Live', s.live == null ? null : n(s.live), {reason: unread(s.live), ...from(mine, SUMMARY_SOURCES.live)}),
    tile('edge', 'Live with an edge', s.liveEdge == null ? null : n(s.liveEdge), {state: s.liveEdge ? 'ok' : 'info', reason: unread(s.liveEdge), ...from(mine, SUMMARY_SOURCES.edge)}),
    tile('paper', 'Paper only', paper == null ? null : n(paper), {reason: unread(paper), ...from(mine, SUMMARY_SOURCES.paper)}),
    tile('backtest', 'Backtest last run', day(s.backtestFinished), from(run, SUMMARY_SOURCES.backtest)),
  ];
}
/** Where each key figure comes from, in the page's own words (the tile's popup). */
export const SUMMARY_SOURCES = Object.freeze({
  live: 'Your strategies and their live switches',
  edge: 'Your live strategies, graded by the last backtest',
  paper: 'Your strategies kept on paper',
  backtest: 'The nightly backtest run',
});
