'use client';
// T-3800 (owner 17 Nov 2026: "research list rule is too huge, want better layout; screen has a long infinite list of
// scroll"): the research library's lines as one browsable list in place of the endless glance rows. Grouped by grade
// (an edge first; the lines not scored yet and the rules that did not run folded), filtered by a search, by what the
// rule trades (index / stocks) and by its kind; each grade a shared DataTable shown a page at a time ("Show N more").
// A row shows the figures that decide (trades, net after costs a trade, t, scored to) and opens what the grade rests
// on under it. Every figure is the server's (./research-rules ruleLineRows). RESEARCH: never an idea, an alert or an order.
import {useMemo, useState} from 'react';
import {Chip, ChoiceChips, DataTable} from '@/components/ui';
import {istDateWeekday} from '@/lib/ist-format';
import {GRADE_SECTIONS, TRADES_ON} from './research-rules';
import own from './BacktestScreens.module.css';

export const PAGE_ROWS = 15;
const ALL = 'all';

const COLUMNS = [
  {key: 'rule', header: 'Rule', render: r => <span data-testid="research-rule-line" data-tier={r.tier} title={r.sentence}><b>{r.rule}</b>
    {r.line ? <> <small className={own.dim}>{r.line}</small></> : null}{r.decay === 'DECAY WARNING' ? <> <Chip tone="watch">decay warning</Chip></> : null}</span>},
  {key: 'n', header: 'Trades', align: 'end', render: r => (r.n === null ? '—' : r.n.toLocaleString('en-IN'))},
  {key: 'net', header: 'Net a trade', align: 'end', render: r => <span className={own.fig} data-tone={r.net === null ? 'none' : r.net > 0 ? 'gain' : r.net < 0 ? 'loss' : 'none'}>{r.netText}</span>},
  {key: 't', header: 't', align: 'end', render: r => r.tText},
  {key: 'scored', header: 'Scored to', render: r => (r.scoredTo ? istDateWeekday(r.scoredTo) : '—')},
  {key: 'on', header: 'Trades on', render: r => r.tradesOn},
  {key: 'family', header: 'Kind', render: r => r.family},
  {key: 'why', header: 'What the grade rests on', render: r => r.sentence},
];
const FACE = ['rule', 'n', 'net', 't', 'scored'];

/** The rows a filter keeps: a search over the rule's words, what it trades and its kind. Pure (tests). */
export function filterLines(rows, {query = '', on = ALL, family = ALL} = {}) {
  const q = String(query).trim().toLowerCase();
  return rows.filter(r => (on === ALL || r.tradesOn === on) && (family === ALL || r.family === family) && (!q || r.search.includes(q)));
}

/** The grade sections with their rows (sections with none are counted only). */
export function sectionsOf(rows) {
  return GRADE_SECTIONS.map(s => ({...s, rows: rows.filter(r => r.section === s.id)}));
}

function Section({s, open}) {
  return <details className={own.group} data-testid="research-grade" data-grade={s.id} open={open || undefined}>
    <summary><strong>{s.title}</strong> <span className={own.dim}>{`${s.rows.length.toLocaleString('en-IN')} line${s.rows.length === 1 ? '' : 's'}`}</span></summary>
    <DataTable columns={COLUMNS} face={FACE} rows={s.rows} rowKey={r => r.key} label={`Research rule lines: ${s.title}`} pageSize={PAGE_ROWS} />
  </details>;
}

/** The browser: filters, then the grade sections (an edge first, the first section with lines open). */
export default function ResearchRuleBrowser({rows}) {
  const [query, setQuery] = useState('');
  const [on, setOn] = useState(ALL);
  const [family, setFamily] = useState(ALL);
  const families = useMemo(() => [...new Set(rows.map(r => r.family))].sort(), [rows]);
  const kept = useMemo(() => filterLines(rows, {query, on, family}), [rows, query, on, family]);
  const sections = sectionsOf(kept);
  const firstOpen = sections.find(s => s.rows.length && (s.id === 'edge' || s.id === 'none'))?.id;
  const onChoices = [{id: ALL, label: 'All', count: rows.length},
    ...TRADES_ON.map(t => ({id: t, label: t, count: rows.filter(r => r.tradesOn === t).length})).filter(c => c.count)];
  return <div data-testid="research-rule-browser">
    <div className={own.filters}>
      <input className={own.search} type="search" value={query} onChange={e => setQuery(e.target.value)} placeholder="Search rules" aria-label="Search research rules" />
      <select className={own.search} value={family} onChange={e => setFamily(e.target.value)} aria-label="Kind of rule">
        <option value={ALL}>Every kind</option>{families.map(f => <option key={f} value={f}>{f}</option>)}</select>
    </div>
    <ChoiceChips label="What the rule trades" choices={onChoices} value={on} onChoose={setOn} testId="research-rule-trades-on" />
    {kept.length ? sections.filter(s => s.rows.length).map(s => <Section key={`${s.id}-${query}-${on}-${family}`} s={s} open={s.id === firstOpen || (query && s.rows.length <= PAGE_ROWS)} />)
      : <p className="ui-state" data-testid="research-rule-none">No rule line matches.</p>}
  </div>;
}

export {ResearchRuleBrowser};
