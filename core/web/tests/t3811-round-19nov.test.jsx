// T-3811 reopened (live check 19 Nov 2026, 08:26-08:40 IST), the parts the page owns:
// (1) under Both accounts five of six tiles named their account only in the tooltip ("Net P&L from entry +70,315" beside
//     "Net P&L from entry -26,335"): the label's tail was cut off. The account's letter now LEADS every tile label under
//     Both and survives the strip's label limit; its full name leads the tile's help;
// (2) the Carry check listed an event that had passed: the card shows the events the service still serves and says how
//     many of the read's have passed, never the passed event's name;
// (3) Holdings > Both counted SHIPWAVES, held in both accounts, as two holdings: one row per stock in the Both read.
// Fixed SIMULATED data; behaviour, not layout. Each case fails on the old code.
import {describe, expect, it, vi} from 'vitest';

vi.mock('next/navigation', () => ({usePathname: () => '/trades', useRouter: () => ({push: () => {}}),
  useSearchParams: () => new URLSearchParams('')}));
vi.mock('@/lib/api-client', () => ({getKiteConnection: async () => ({}), getKiteHoldingsResult: async () => ({})}));
vi.mock('@/components/ui', async (orig) => ({...(await orig()), useDrawer: () => ({open: () => {}})}));
const {totalsKpis} = await import('../lib/trade-totals');
const {extraKpis, shortKpiLabels} = await import('../components/trades/trades-extras.js');
const {kpiLabel} = await import('../components/ui/KpiStrip');
const {carryFacts} = await import('../components/trades/CarryCheck.jsx');
const {mergeSameStock} = await import('../components/portfolio/model.js');
const {bothAccountsHeadline} = await import('../components/portfolio/PortfolioPage.jsx');
const {holdingsKpis, kiteFigures} = await import('../components/portfolio/holdings-template.jsx');
const {buildHoldingsView} = await import('../components/portfolio/holdings-view.js');

const A = {id: 'primary', letter: 'a', label: 'Account A'};
const B = {id: 'second', letter: 'b', label: 'Account B (main)'};
const block = (account, over = {}) => ({account, today: {net: 70315, open: 70355, m2m: -15328, m2m_source: 'kite', charges: 0,
  after_charges: -15328, is_today: true, ...over}, week: {net: 0, trades: 0}});

describe('T-3811 Both accounts: every tile says whose figure it is, on the tile', () => {
  const both = {state: 'ok', accounts: [block(A), block(B, {net: -26335, open: -1183, m2m: -20260, after_charges: -20448})]};
  const shown = part => shortKpiLabels(totalsKpis(part)).map(t => kpiLabel(t.label));
  it('in session', () => {
    expect(shown(both)).toEqual(['A: Net P&L from entry', 'A: Today (Kite M2M)', 'A: Today after charges', 'A: Open P&L', 'A: Closed this week, net',
      'B: Net P&L from entry', 'B: Today (Kite M2M)', 'B: Today after charges', 'B: Open P&L', 'B: Closed this week, net']);   // old: 5 of 6 without the account
  });
  it('off-market the session date is the part the tile drops, never the account', () => {
    const closed = {state: 'ok', accounts: [block(A, {is_today: false, label: 'Wed 18 Nov'}), block(B, {is_today: false, label: 'Wed 18 Nov'})]};
    for (const label of shown(closed)) expect(label).toMatch(/^[AB]: /);
    expect(shown(closed)).toContain('B: Net P&L from entry');
  });
  it('the account\'s full name leads each tile\'s help, and Given back is named the same way', () => {
    for (const t of shortKpiLabels(totalsKpis(both))) expect(t.help).toMatch(/Account (A|B \(main\))\. /);
    const notes = {state: 'ok', accounts: [{account: A, state: 'ok', given_back: 10, best: 20}, {account: B, state: 'ok', given_back: 30, best: 40}]};
    const tiles = extraKpis({scope: 'both', notes}).filter(t => t.id.startsWith('givenback'));
    expect(tiles.map(t => kpiLabel(t.label))).toEqual(['A: Given back', 'B: Given back']);   // old: "Given back" twice
    expect(tiles[1].help).toMatch(/^Account B \(main\)\. /);
  });
  it('one account alone: no lead', () => {
    expect(shown({state: 'ok', ...block(B)})[0]).toBe('Net P&L from entry');
  });
});

describe('T-3811 Carry check: an event that has passed is not listed', () => {
  const read = events => ({as_of: '2026-11-18T14:45:00+05:30', current: false, events});
  const fact = events => carryFacts(read(events)).find(f => f.key === 'events');
  it('none still ahead says so, with how many have passed', () => {
    const f = fact({state: 'MEASURED', events: [], passed: 1, text: 'Events before the next open: none still ahead (1 listed at the read has passed)'});
    expect([f.value, f.sub]).toEqual(['none ahead', '1 listed at the read has passed']);   // old: "1 event · US EIA Weekly Petroleum Status Report"
  });
  it('some ahead: their names, then the count that passed; nothing passed: as before', () => {
    const some = fact({state: 'MEASURED', events: [{name: 'RBI MPC policy decision'}], passed: 2});
    expect([some.value, some.sub]).toEqual(['1 event', 'RBI MPC policy decision · 2 listed at the read have passed']);
    expect(fact({state: 'MEASURED', events: []})).toMatchObject({value: 'none listed', sub: null});
    expect(fact({state: 'MEASURED', events: [{name: 'US CPI release'}]})).toMatchObject({value: '1 event', sub: 'US CPI release'});
  });
});

describe('T-3811 Holdings > Both: a stock held in both accounts is one holding', () => {
  const rowA = {symbol: 'SHIPWAVES', exchange: 'BSE', quantity: 10, avgPrice: 20, ltp: 22, pnl: 20, dayChangePct: 1, accountId: 'primary', accountLabel: 'Account A'};
  const rowB = {symbol: 'SHIPWAVES', exchange: 'BSE', quantity: 30, avgPrice: 24, ltp: 22, pnl: -60, dayChangePct: 1, accountId: 'second', accountLabel: 'Account B (main)'};
  const other = {symbol: 'SIMSTOCK', exchange: 'NSE', quantity: 5, avgPrice: 100, ltp: 110, pnl: 50, dayChangePct: 2, accountId: 'second', accountLabel: 'Account B (main)'};
  const GA = {account: 'primary', letter: 'a', label: 'Account A', role: 'tracked', ok: true, rows: [rowA], syncedAt: '2026-11-19T03:00:00Z'};
  const GB = {account: 'second', letter: 'b', label: 'Account B (main)', role: 'book', ok: true, rows: [other, rowB], syncedAt: '2026-11-19T03:00:00Z'};
  it('the merged row adds the shares and the P&L, weights the buy price, and names both accounts', () => {
    const [ship] = mergeSameStock([rowA, rowB]);
    expect(ship).toMatchObject({symbol: 'SHIPWAVES', quantity: 40, pnl: -40, avgPrice: 23, ltp: 22, dayChangePct: 1,
      accountLabel: 'Account A and Account B (main)', heldIn: ['primary', 'second']});
    expect(mergeSameStock([rowA, other])).toEqual([rowA, other]);                      // different stocks: untouched
    expect(mergeSameStock([rowA, {...rowB, pnl: null}])[0].pnl).toBeNull();           // a figure one account did not send stays unknown
    expect(mergeSameStock([{...rowA, exchange: 'NSE'}, rowB])).toHaveLength(2);       // another exchange is another listing
  });
  it('the Both read counts it once: tiles, the view and the total', () => {
    const both = bothAccountsHeadline([GB, GA]);
    expect(both.rows.map(r => r.symbol)).toEqual(['SIMSTOCK', 'SHIPWAVES']);            // old: SHIPWAVES twice
    const figures = kiteFigures(both.rows);
    expect(figures.total).toBe(5 * 110 + 40 * 22);                                    // the value is still every share of both
    const value = holdingsKpis({kite: figures, kiteAt: both.syncedAt, kiteReason: null, broker: null, needsLook: 0, showRupees: true,
      closed: true, scope: 'Both accounts', parts: both.parts}).find(t => t.id === 'value');
    expect(value.change).toBe('2 stocks in 2 accounts');                              // old: 3 stocks
    expect(buildHoldingsView({rows: both.rows, closed: true}).holdings.map(h => h.symbol).sort()).toEqual(['SHIPWAVES', 'SIMSTOCK']);
    expect(both.parts.map(p => p.figures.valued.length)).toEqual([2, 1]);             // each account's own card keeps its own row
  });
});
