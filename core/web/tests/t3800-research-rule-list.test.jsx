// T-3800 (owner 17 Nov 2026: "research list rule is too huge, want better layout; screen has a long infinite list of
// scroll"): the Research rules card held every fired signal (4,000+) as a face row and opened 5,000+ lines under "more".
// Now: the counts first, the night's few status rows, then the lines grouped by grade (an edge first), searchable and
// filtered by what the rule trades and its kind, a page at a time; the fired signals grouped by rule line under "more".
// Old code: one glance row per fired signal on the face, no paging, no filter. SIMULATED fixture, no network, no pixels.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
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
