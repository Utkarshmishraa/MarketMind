'use client';
// T-3635 (owner 15 Nov 2026): Research › Results' "Research rules by family" card and the page's summary card. The rules
// come grouped by family (./research-groups ruleGroups), one row per rule with its stocks and index lines as cells, its
// fast variants nested under it, the rules not graded yet as one count per group; why a research rule has no switch is
// said once, under the card (the server's words). The summary card holds the page's numbers. RESEARCH, not certified:
// nothing here raises an idea, an alert or an order.
import {istDateWeekday} from '@/lib/ist-format';
import {fixed} from '@/lib/ui-core/money.js';
import {provenanceLabel} from '@/lib/ui-core/provenance.js';
import {ruleGroups, resultsSummary} from './research-groups';
import own from './BacktestScreens.module.css';

export const RULE_COLUMNS = Object.freeze(['Rule', 'Stocks', 'Index']);
export const FAMILIES_RULES_HELP = 'Every research rule the nightly run grades after costs, grouped by kind: one row per rule with its stocks and index lines, '
  + 'a faster variant under its rule. Rules not graded yet are only counted.';

function Cell({cell, label}) {
  if (!cell) return <td data-label={label}>—</td>;
  return <td data-label={label}><span className="ui-chip" data-tone={cell.badge.tone} data-testid="rule-cell" data-grade={cell.grade || 'NONE'}
    title={cell.title}>{cell.badge.word}</span></td>;
}

const cellsOf = cells => (cells.one && !cells.stocks && !cells.index ? {stocks: cells.one, index: null, one: true} : {stocks: cells.stocks, index: cells.index});

function RuleRows({rule}) {
  const c = cellsOf(rule.cells);
  return <>
    <tr data-testid="research-rule" data-key={rule.key}>
      <th scope="row" data-label={RULE_COLUMNS[0]} title={rule.title}>{rule.name}{rule.alone ? <> <span className="ui-chip" data-tone="mute">fast variant</span></> : null}</th>
      {c.one ? <Cell cell={c.stocks} label="Grade" /> : <><Cell cell={c.stocks} label={RULE_COLUMNS[1]} /><Cell cell={c.index} label={RULE_COLUMNS[2]} /></>}
      {c.one ? <td data-label={RULE_COLUMNS[2]} /> : null}
    </tr>
    {rule.fast.map(f => { const fc = cellsOf(f.cells); return <tr key={f.key} data-testid="research-rule-fast" data-key={f.key}>
      <th scope="row" data-label={RULE_COLUMNS[0]} title={f.title} className={own.dim}>↳ <span className="ui-chip" data-tone="mute">fast variant</span> {f.name}</th>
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
    {group.waiting ? <p className={own.line} data-testid="rule-group-waiting">{`${group.waiting} waiting to be scored`}</p> : null}
  </details>;
}

/** The card from the my-strategies read `q` (its switch_list). */
export function ruleFamiliesCard(q) {
  const base = {id: 'research-families', title: 'Research rules by kind', w: 2, help: FAMILIES_RULES_HELP};
  if (q.isPending) return {...base, urgency: 'info', body: <p className="ui-state" role="status">Loading…</p>};
  if (q.isError) return {...base, urgency: 'info', state: 'na', reason: `Could not be read: ${q.error.message}`};
  const rows = q.data?.switch_list;
  if (!Array.isArray(rows)) return {...base, urgency: 'info', state: 'na', reason: `Could not be read: ${q.data?.parts?.my_strategies?.reason || 'no reason given'}`};
  const groups = ruleGroups(rows);
  const edges = groups.reduce((n, g) => n + g.edges, 0);
  const waiting = groups.reduce((n, g) => n + g.waiting, 0);
  const why = rows.find(r => r.kind === 'rule' && r.reason)?.reason;
  return {...base, urgency: edges ? 'watch' : 'info', count: groups.reduce((n, g) => n + g.total, 0),
    chip: <span className="ui-chip" data-tone={edges ? 'ok' : 'info'} data-testid="research-families-chip">{`${edges} with an edge · ${waiting} waiting`}</span>,
    body: groups.length ? <div data-testid="research-families">{groups.map(g => <RuleGroup key={g.id} group={g} />)}
      {why ? <p className={own.line} data-testid="research-families-why">{why}</p> : null}</div>
      : <p className="ui-state">No research rule found yet.</p>,
    footer: 'Nightly · research · never an alert'};
}

const n = v => (v == null ? '—' : fixed(v, 0));
const day = v => (v ? istDateWeekday(v) : 'not run yet');

/** The summary card: the page's numbers in one place (live setups, edges, lines scored, last runs). */
export function summaryCard({mine, research, families}) {
  const base = {id: 'results-summary', title: 'Summary', w: 1, help: 'The page in numbers: your live setups, which have an edge, how many research lines are scored and when each part last ran.'};
  if (mine.isPending && research.isPending) return {...base, urgency: 'info', body: <p className="ui-state" role="status">Loading…</p>};
  const s = resultsSummary({strategies: mine.data?.my_strategies?.strategies, switchRows: mine.data?.switch_list,
    research: research.data?.research_rules?.state === 'OK' ? research.data.research_rules : null, backtestFinished: families.data?.run?.backtest?.finished_at});
  const facts = [
    {key: 'live', label: 'My strategies live', value: n(s.live)},
    {key: 'edge', label: 'Live with an edge', value: n(s.liveEdge)},
    {key: 'rules', label: 'Research rules with an edge', value: `${s.ruleEdges} of ${s.rules}`},
    {key: 'lines', label: 'Research lines scored', value: s.lines == null ? '—' : `${s.linesScored} of ${s.lines}`},
    {key: 'night', label: 'Research last night', value: day(s.researchNight)},
    {key: 'backtest', label: 'Backtest last run', value: day(s.backtestFinished)},
  ];
  return {...base, urgency: s.liveEdge ? 'act' : 'watch', provenance: provenanceLabel('RESEARCH', 'backtest'),
    body: <dl className={own.facts} data-testid="results-summary">{facts.map(f => <div key={f.key} data-fact={f.key}><dt>{f.label}</dt><dd className={own.fig}>{f.value}</dd></div>)}</dl>};
}
