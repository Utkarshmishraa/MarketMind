// T-3959: Research › Paper, 'Open now, not booked' showed its total (-₹26,464) while every family row under it showed
// only '—': an open row kept `net: null`, so its family group summed nothing. Each open family row now shows its running
// net after costs (not booked) when the rows are priced, and no win share (an open trade has not won or lost).
// SIMULATED paper-today body; behaviour only.
import {describe, expect, it} from 'vitest';
import {paperTodayView} from '../components/paper-ledger/paper-today';

const open = (id, family, net) => ({idea_id: id, state: 'in_trade', family, label: id, side: 'BUY', entry: 100,
  entry_at: '2026-11-17T04:30:00+00:00', stop: 90, price: {value: 101, at: '2026-11-17T05:30:00+00:00', basis: 'LAST_TRADE'},
  open: {gross_rupees: net + 40, net_rupees: net, net_r: net / 1000, costs_rupees: 40, cost_basis: 'AFTER_COSTS'}});
const BODY = {session: '2026-11-17', in_session: true, is_today: true, counts: {in_trade: 3, closed: 0},
  open: {count: 3, priced: 3, net_rupees: -2500, net_r: -2.5}, closed: {count: 0, priced: 0},
  rows: [open('a', 'EMA_CROSS-LONG', -1500), open('b', 'EMA_CROSS-LONG', -500), open('c', 'STOCK_BREAKOUT-LONG', -500)]};

describe('Paper today: open families', () => {
  it('each open family row shows its open net when the total is known', () => {
    const view = paperTodayView(BODY);
    expect(view.open.text).toContain('2,500');
    const groups = view.openGroups;
    expect(groups).toHaveLength(2);
    for (const g of groups) expect(g.netText).not.toBe('—');
    expect(groups.map((g) => g.netText)).toEqual(['−₹500', '−₹2,000']);   // groups by their net, best first
    expect(groups.every((g) => g.win === null)).toBe(true);
  });
  it('an open row with no price still says no figure', () => {
    const view = paperTodayView({...BODY, rows: [{...open('d', 'X-LONG', -100), price: null, open: null}]});
    expect(view.openGroups[0].netText).toBe('—');
  });
});
