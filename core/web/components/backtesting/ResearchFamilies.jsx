'use client';
// T-3635 (owner 15 Nov 2026): Research › Results' "Research rules by family" card and the page's summary card. The rules
// come grouped by family (./research-groups ruleGroups), one row per rule with its stocks and index lines as cells, its
// fast variants nested under it, the rules not graded yet as one count per group; why a research rule has no switch is
// said once, under the card (the server's words). The summary card holds the page's numbers. RESEARCH, not certified:
// nothing here raises an idea, an alert or an order.
import Loading from '@/components/ui/Loading';
import {istDateWeekday} from '@/lib/ist-format';
import {fixed} from '@/lib/ui-core/money.js';
import {ruleGroups, resultsSummary} from './research-groups';
import own from './BacktestScreens.module.css';
import {Chip} from '@/components/ui';

export const RULE_COLUMNS = Object.freeze(['Rule', 'Stocks', 'Index']);
export const FAMILIES_RULES_HELP = 'Every research rule the nightly run grades after costs, grouped by kind: one row per rule with its stocks and index lines, '
  + 'a faster variant under its rule. Rules not scored yet are only counted. Your own setups are in My strategies; the no-signal baselines are not rules.';

function Cell({cell, label}) {
  if (!cell) return <td data-label={label}>—</td>;
  return <td data-label={label}><Chip tone={cell.badge.tone} data-testid="rule-cell" data-grade={cell.grade || 'NONE'}
    title={cell.title}>{cell.badge.word}</Chip></td>;
}

const cellsOf = cells => (cells.one && !cells.stocks && !cells.index ? {stocks: cells.one, index: null, one: true} : {stocks: cells.stocks, index: cells.index});

function RuleRows({rule}) {
  const c = cellsOf(rule.cells);
  return <>
    <tr data-testid="research-rule" data-key={rule.key}>
      <th scope="row" data-label={RULE_COLUMNS[0]} title={rule.title}>{rule.name}{rule.alone ? <> <Chip tone="mute">fast variant</Chip></> : null}</th>
      {c.one ? <Cell cell={c.stocks} label="Grade" /> : <><Cell cell={c.stocks} label={RULE_COLUMNS[1]} /><Cell cell={c.index} label={RULE_COLUMNS[2]} /></>}
      {c.one ? <td data-label={RULE_COLUMNS[2]} /> : null}
    </tr>
    {rule.fast.map(f => { const fc = cellsOf(f.cells); return <tr key={f.key} data-testid="research-rule-fast" data-key={f.key}>
      <th scope="row" data-label={RULE_COLUMNS[0]} title={f.title} className={own.dim}>↳ <Chip tone="mute">fast variant</Chip> {f.name}</th>
      <Cell cell={fc.stocks} label={RULE_COLUMNS[1]} /><Cell cell={fc.index} label={RULE_COLUMNS[2]} />
    </tr>; })}
  </>;
}

/** One family: a collapsible group (open when it holds an edge), its graded rules as a table, the ungraded as a count. */
export function RuleGroup({group}) {
  return <details className={own.group} data-testid="rule-group" data-group={group.id} open={group.edges > 0 || undefined}>
    <summary><strong>{group.title}</strong> <span className={own.dim} data-testid="rule-group-counts">
      {`${group.total} rule${group.total === 1 ? '' : 's'} · ${group.edges} with an edge`}</span></summary>
    {group.rules.length ? <div className={own.tableWrap}><table className={`${own.table} ${own.stackTable}`}>
      <thead><tr>{RULE_COLUMNS.map(c => <th key={c} scope="col">{c}</th>)}</tr></thead>
      <tbody>{group.rules.map(r => <RuleRows key={r.key} rule={r} />)}</tbody>
    </table></div> : null}
    {group.waiting ? <p className={own.line} data-testid="rule-group-waiting">{`${group.waiting} not scored yet`}</p> : null}
  </details>;
}

/** The card from the my-strategies read `q` (its switch_list). */
export function ruleFamiliesCard(q) {
  const base = {id: 'research-families', title: 'Research rules by kind', w: 2, help: FAMILIES_RULES_HELP};
  if (q.isPending) return {...base, urgency: 'info', body: <Loading label="Loading…" lines={1} />};
  if (q.isError) return {...base, urgency: 'info', state: 'na', reason: `Could not be read: ${q.error.message}`};
  const rows = q.data?.switch_list;
  if (!Array.isArray(rows)) return {...base, urgency: 'info', state: 'na', reason: `Could not be read: ${q.data?.parts?.my_strategies?.reason || 'no reason given'}`};
  const groups = ruleGroups(rows);
  const edges = groups.reduce((n, g) => n + g.edges, 0);
  const waiting = groups.reduce((n, g) => n + g.waiting, 0);
  const why = rows.find(r => r.kind === 'rule' && r.reason)?.reason;
  return {...base, urgency: edges ? 'watch' : 'info', count: groups.reduce((n, g) => n + g.total, 0),
    // T-3800 (owner 17 Nov 2026: "0 with an edge · 136 waiting"): what each count is, in words
    chip: <Chip tone={edges ? 'ok' : 'info'} data-testid="research-families-chip">{`${edges ? `${edges} with an edge` : 'No edge'} · ${waiting} not scored`}</Chip>,
    body: groups.length ? <div data-testid="research-families">{groups.map(g => <RuleGroup key={g.id} group={g} />)}
      {why ? <p className={own.line} data-testid="research-families-why">{why}</p> : null}</div>
      : <p className="ui-state">No research rule found yet.</p>,
    footer: 'Nightly · research · never an alert'};
}

const n = v => (v == null ? '—' : fixed(v, 0));
const day = v => (v ? istDateWeekday(v) : 'not run yet');

// UI spec RR5 (16 Nov: six numbers in a Summary card while every other page uses the KPI strip): the page's numbers are
// its KPI strip (live setups, edges, lines scored, last runs); every figure is the reads' own (resultsSummary).
export const SUMMARY_HELP = 'The page in numbers: your live setups, which have an edge, how many research lines are scored and when each part last ran.';
export function summaryKpis({mine, research, families}) {
  const loading = Boolean(mine.isPending && research.isPending);
  const s = resultsSummary({strategies: mine.data?.my_strategies?.strategies, switchRows: mine.data?.switch_list,
    research: research.data?.research_rules?.state === 'OK' ? research.data.research_rules : null, backtestFinished: families.data?.run?.backtest?.finished_at});
  // T-4139 (the popups said 'Source: not stated', 'As of: time not known'): each figure names the read it comes from and
  // carries the time this page read it (the query's own time). Results of a run, not market values: no closed-market age.
  const from = (query, source) => ({source, closed: false, ...(query?.dataUpdatedAt > 0 ? {asOf: query.dataUpdatedAt} : {})});
  const tile = (id, label, value, extra = {}) => ({id, label, help: SUMMARY_HELP, loading, value: loading ? null : value, ...extra});
  return [
    tile('live', 'My strategies live', s.live == null ? null : n(s.live), {reason: s.live == null ? 'My strategies not read' : undefined,
      ...from(mine, SUMMARY_SOURCES.live)}),
    tile('edge', 'Live with an edge', s.liveEdge == null ? null : n(s.liveEdge), {state: s.liveEdge ? 'ok' : 'info', reason: s.liveEdge == null ? 'My strategies not read' : undefined,
      ...from(mine, SUMMARY_SOURCES.edge)}),
    tile('rules', 'Research rules with an edge', `${s.ruleEdges} of ${n(s.rules)}`, from(mine, SUMMARY_SOURCES.rules)),
    tile('lines', 'Research lines scored', s.lines == null ? null : `${n(s.linesScored)} of ${n(s.lines)}`, {reason: s.lines == null ? 'Research rules not read' : undefined,
      ...from(research, SUMMARY_SOURCES.lines)}),
    tile('night', 'Research last night', day(s.researchNight), from(research, SUMMARY_SOURCES.night)),
    tile('backtest', 'Backtest last run', day(s.backtestFinished), from(families, SUMMARY_SOURCES.backtest)),
  ];
}
/** Where each Results key figure comes from, in the page's own words (the tile's popup). */
export const SUMMARY_SOURCES = Object.freeze({
  live: 'Your strategies and their live switches',
  edge: 'Your live strategies, graded by the last backtest',
  rules: 'Research rules on the switch list, graded by the nightly research run',
  lines: 'The nightly research run: lines scored of the lines registered',
  night: 'The nightly research run',
  backtest: 'The nightly backtest run',
});
