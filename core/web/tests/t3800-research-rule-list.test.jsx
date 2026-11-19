// T-3800 (owner 17 Nov 2026: "research list rule is too huge, want better layout; screen has a long infinite list of
// scroll"): the Research rules card held every fired signal (4,000+) as a face row and opened 5,000+ lines under "more".
// Now: the counts first, the night's few status rows, then the lines grouped by grade (an edge first), searchable and
// filtered by what the rule trades and its kind, a page at a time; the fired signals grouped by rule line under "more".
// Old code: one glance row per fired signal on the face, no paging, no filter. SIMULATED fixture, no network, no pixels.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {firedGroups, libraryCounts, ruleLineRows, tradesOn} from '../components/backtesting/research-rules.js';
import {countFacts, familyOf, firedRow, researchCard} from '../components/backtesting/ResearchRulesCard.jsx';
import ResearchRuleBrowser, {PAGE_ROWS, filterLines, sectionsOf} from '../components/backtesting/ResearchRuleBrowser.jsx';
import DataTable, {pagedCount} from '../components/ui/DataTable.tsx';
import {DrawerProvider} from '../components/ui/Drawer.tsx';

const tier = (t, n, mean, tt) => ({tier: t, primary: {n, mean, t: tt}, forward: {n: 0}, neighbours_positive: '3/4', reasons: []});
const osc = i => ({name: `OSC_RSI${i}_30_70_STOCKS`, title: `RSI(${i}) re-cross: stocks`, state: 'OK', registered: '2026-11-08', universe: ['FNO_STOCKS'],
  forward: {to: '2026-11-16'}, tiers: {signal: tier('NO EDGE', 400 + i, -0.05, -0.8)}});
const BODY = {state: 'OK', label: 'RESEARCH · NOT CERTIFIED', session: '2026-11-16', minutes: 86.87, tries_counted: 100, tier_basis: 'tiers',
  rules: [
    ...Array.from({length: 40}, (_, i) => osc(i + 2)),
    {name: 'IDX_EMA_9_21_NIFTY', title: 'EMA 9/21 cross on NIFTY: index', state: 'OK', registered: '2026-11-08', universe: ['NIFTY'], forward: {to: '2026-11-16'},
      tiers: {signal: tier('SMALL EDGE', 300, 0.12, 2.6)}},
    {name: 'MY_EMA_9_20_30_BREAKOUT', title: 'My strategy (live): EMA 9/20 cross, 30 min breakout', state: 'WAITING_BUDGET', universe: null,
      tiers: {signal: {tier: 'NOT SCORED YET', reasons: ['not scored yet']}}},
    {name: 'IDX_EMA_9_21_BANKEX', title: 'EMA 9/21 cross on BANKEX', state: 'UNAVAILABLE', reason: 'no BSE index history in the backtest store yet', tiers: {}},
    {name: 'CONTROL_EVERY3_STOCKS', title: 'No signal control', state: 'CONTROL', tiers: {}},
  ],
  fired: Array.from({length: 60}, (_, i) => ({rule: 'OSC_RSI2_30_70_STOCKS', title: 'RSI(2) re-cross: stocks', line: 'signal', symbol: `STOCK${i}`, side: 'long',
    level: 100, signal_day: '2026-11-16', tier: 'NO EDGE', n: 402, mean_net_pct: -0.05, t: -0.8}))};

describe('T-3800 Research rules: a list to read, never one endless page', () => {
  it('each line is one row with the deciding figures, its grade section, what it trades and its kind', () => {
    const rows = ruleLineRows(BODY, familyOf);
    expect(rows).toHaveLength(43);   // 40 + 1 + 1 waiting + 1 that did not run; the control is no rule
    const idx = rows.find(r => r.section === 'edge');
    expect(idx).toMatchObject({tier: 'SMALL EDGE', n: 300, netText: '+0.12%', tText: '2.60', scoredTo: '2026-11-16', tradesOn: 'Index', family: 'Index rules'});
    expect(idx.sentence).toContain('EMA 9/21 cross on NIFTY');
    expect(rows.find(r => r.section === 'failed').sentence).toContain('no BSE index history');
    expect(rows.find(r => r.section === 'waiting')).toMatchObject({word: 'Not scored yet', scoredTo: null});
    expect(sectionsOf(rows).map(s => [s.id, s.rows.length])).toEqual([['edge', 1], ['none', 40], ['waiting', 1], ['failed', 1]]);
    expect(tradesOn({universe: ['FNO_STOCKS', 'NIFTY']})).toBe('Index and stocks');
    expect(tradesOn({name: 'XO_EMA_9_21_STOCKS'})).toBe('Stocks');
    expect(tradesOn({name: 'PUB_SOMETHING'})).toBe('Not stated');
  });

  it('search, what it trades and the kind filter the rows', () => {
    const rows = ruleLineRows(BODY, familyOf);
    expect(filterLines(rows, {query: 'rsi(7)'}).map(r => r.rule)).toEqual(['RSI(7) re-cross · stocks']);
    expect(filterLines(rows, {on: 'Index'}).length).toBe(2);
    expect(filterLines(rows, {family: 'Oscillators'}).length).toBe(40);
  });

  it('the list draws the edge section first and open, a page at a time with "Show N more"; a grade with no line is not drawn', () => {
    const html = renderToStaticMarkup(<ResearchRuleBrowser rows={ruleLineRows(BODY, familyOf)} />);
    const grades = [...html.matchAll(/data-grade="(\w+)"( open="")?/g)].map(m => [m[1], Boolean(m[2])]);
    expect(grades).toEqual([['edge', true], ['none', false], ['waiting', false], ['failed', false]]);
    expect(html).toContain('Showing 15 of 40');
    expect(html).toContain('Show 15 more');
    expect((html.match(/data-testid="research-rule-line"/g) || []).length).toBe(1 + PAGE_ROWS + 1 + 1);
    expect(html).toContain('aria-label="Search research rules"');
    expect(html).toMatch(/data-testid="research-rule-trades-on"/);
  });

  it('the card: counts first, the fired signals as one face row, the fired list grouped by rule line under more', () => {
    const card = researchCard({data: {research_rules: BODY}});
    const face = renderToStaticMarkup(<DrawerProvider>{card.body}</DrawerProvider>);
    expect(face).toContain('data-testid="research-rules-counts"');
    expect((face.match(/data-testid="research-rules-fired"/g) || []).length).toBe(1);
    expect(face).not.toContain('STOCK59');
    const full = renderToStaticMarkup(<DrawerProvider>{card.full}</DrawerProvider>);
    expect((full.match(/data-testid="research-rule-fired"/g) || []).length).toBe(1);   // 60 signals of one rule line: one row
    expect(firedGroups(BODY.fired)[0]).toMatchObject({signals: 60, word: 'No edge'});
    // T-3963 ('4105 research signals on 2026-11-16'): the day in words, on the group's sentence and on the face row
    expect(firedGroups(BODY.fired)[0].sentence).toContain('60 signals on Mon 16 Nov');
    expect(firedGroups(BODY.fired)[0].sentence).not.toMatch(/\d{4}-\d{2}-\d{2}/);
    expect(firedRow({session: '2026-11-16', firedFace: []}, BODY).sentence).toMatch(/^60 research signals on Mon 16 Nov from 1 rule line/);
    const c = libraryCounts(BODY);
    expect(c).toMatchObject({rules: 43, lines: 42, small: 1, none: 40, waiting: 1, failed: 1, fired: 60, session: '2026-11-16'});
    expect(countFacts(c).map(t => [t.label, t.value])).toEqual([['Research rules', '42'], ['Lines scored', '41 of 42'], ['Lines with an edge', '1'], ['Lines with no edge', '40'],
      ['Lines not scored yet', '1'], ['Signals today', '60'], ['Last run', 'Mon 16 Nov']]);
    expect(countFacts(c)[0].foot).toBe('and 1 of your setups · 1 did not run');   // T-3958: the rules without your own setups, as the page's tile counts them
    // the nightly run's own count of the lines (its coverage) when it sends one: the page's KPI says the same figure
    expect(countFacts(libraryCounts({...BODY, coverage: {lines_scored: 265, lines_registered: 5479}}))[1].value).toBe('265 of 5,479');
  });

  it('the shared table pages when given a page size, and is unchanged without one', () => {
    expect(pagedCount(40, 15, 1)).toBe(15);
    expect(pagedCount(40, 15, 3)).toBe(40);
    expect(pagedCount(40, undefined, 1)).toBe(40);
    const rows = Array.from({length: 20}, (_, i) => ({id: `r${i}`}));
    const cols = [{key: 'id', header: 'Id'}];
    const plain = renderToStaticMarkup(<DataTable columns={cols} rows={rows} rowKey={r => r.id} label="t" />);
    expect((plain.match(/<tr /g) || []).length + (plain.match(/<tr>/g) || []).length).toBe(21);
    expect(plain).not.toContain('data-table-pager');
    const paged = renderToStaticMarkup(<DataTable columns={cols} rows={rows} rowKey={r => r.id} label="t" pageSize={5} />);
    expect(paged).toContain('Showing 5 of 20');
    expect(paged).not.toContain('data-virtual');
    // live 17 Nov 08:20: the hidden rows of a paged table left an 8,000 px blank spacer row (the virtual table's), so the
    // Research rules card drew 9,137 px tall; a paged table has no spacer row
    expect(paged).not.toContain('data-spacer');
    const many = Array.from({length: 265}, (_, i) => ({id: `r${i}`}));
    expect(renderToStaticMarkup(<DataTable columns={cols} rows={many} rowKey={r => r.id} label="t" pageSize={15} />)).not.toContain('data-spacer');
  });
});
