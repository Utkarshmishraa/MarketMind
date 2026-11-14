// T-3584 (owner 14 Nov 2026): the Today's M2M tile says where its figure comes from: Kite's own m2m ("from Kite"), else
// the figure worked out from your fills (labelled fallback); a gap of more than a rupee between the two is in the help.
// Fails on the old code: the tile had no source line and the help never named a difference.
import {describe, expect, it} from 'vitest';
import {m2mHelp, m2mSource, totalsKpis, TRADES_KPI_HELP} from '../lib/trade-totals.js';

const WEEK = {net: 0, trades: 0};
const m2mTile = today => totalsKpis({state: 'ok', today: {net: 1, open: 0, is_today: true, ...today}, week: WEEK})
  .find(t => t.id === 'm2m');

describe("Today's M2M source", () => {
  it("Kite's figure is labelled from Kite", () => {
    const t = m2mTile({m2m: 350.25, m2m_source: 'kite', m2m_worked_out: 350, m2m_difference: null});
    expect(t).toMatchObject({numeric: 350.25, change: 'from Kite', help: TRADES_KPI_HELP.m2m});
  });
  it('the fills figure is labelled as the fallback', () => {
    expect(m2mTile({m2m: 320, m2m_source: 'fills'}).change).toMatch(/worked out from your fills/);
  });
  it('a gap between the two is named in the help', () => {
    const t = m2mTile({m2m: 350.25, m2m_source: 'kite', m2m_worked_out: 300, m2m_difference: 50.25});
    expect(t.help).toContain(TRADES_KPI_HELP.m2m);
    expect(t.help).toMatch(/differs/);
    expect(t.help).toContain('50');
  });
  it('no figure: no source and the reason, never 0', () => {
    const t = m2mTile({m2m: null, m2m_source: null, m2m_reason: 'not known'});
    expect(t.change).toBeUndefined();
    expect(t).toMatchObject({numeric: null, reason: 'not known'});
    expect(m2mSource({})).toBeUndefined();
    expect(m2mHelp({})).toBe(TRADES_KPI_HELP.m2m);
  });
});
