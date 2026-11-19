// T-3582 (review 14 Nov 2026): Trades shows Today's M2M (before charges) as its own labelled tile beside the positions
// P&L from entry; an unknown figure shows its reason, never 0; off-market the label names the session date.
import {describe, expect, it} from 'vitest';
import {totalsKpis, M2M_LABEL, TODAY_LABEL, TRADES_KPI_HELP} from '../lib/trade-totals';

const WEEK = {net: 900, trades: 5};

describe("Today's M2M tile", () => {
  it('shows the M2M as a labelled tile next to the P&L from entry, apart from it', () => {
    const k = totalsKpis({state: 'ok', today: {net: -1200, open: 300, m2m: 650.5, m2m_reason: null, is_today: true}, week: WEEK});
    // T-4013: the M2M less today's charges is its own tile right after the M2M
    expect(k.map(t => t.label)).toEqual([TODAY_LABEL, M2M_LABEL, 'Today after charges', 'Open P&L', 'Net this week']);
    expect(M2M_LABEL).toBe("Today's M2M (before charges)");
    const m2m = k.find(t => t.id === 'm2m');
    expect(m2m).toMatchObject({numeric: 650.5, help: TRADES_KPI_HELP.m2m});
    expect(m2m.reason).toBeUndefined();
    expect(k.find(t => t.id === 'today').numeric).toBe(-1200);
  });
  it('an unknown M2M shows its reason, never 0', () => {
    const [, m2m] = totalsKpis({state: 'ok', today: {net: 10, open: 0, m2m: null, m2m_reason: 'a leg: figure unknown', is_today: true}, week: WEEK});
    expect(m2m).toMatchObject({id: 'm2m', value: null, numeric: null, reason: 'a leg: figure unknown'});
  });
  it('off-market the label names the session date', () => {
    const [, m2m] = totalsKpis({state: 'ok', today: {net: 10, open: 0, m2m: -40, label: 'Fri 13 Nov', is_today: false}, week: WEEK});
    expect(m2m).toMatchObject({label: 'M2M before charges · Fri 13 Nov', closed: true, numeric: -40});
  });
  it('under Both each account has its own named M2M tile', () => {
    const one = (letter, m2m) => ({account: {id: letter, letter, label: letter === 'A' ? 'Owner' : 'Mother'},
      today: {net: 1, open: 0, m2m, is_today: true}, week: WEEK});
    const k = totalsKpis({state: 'ok', accounts: [one('A', 5), one('B', null)]});
    expect(k.filter(t => t.id.startsWith('m2m')).map(t => [t.id, t.label, t.numeric])).toEqual([
      ['m2m-A', `A: ${M2M_LABEL}`, 5], ['m2m-B', `B: ${M2M_LABEL}`, null]]);   // T-3811 (19 Nov): the account's letter leads
    expect(k.filter(t => t.id.startsWith('m2m')).map(t => t.help.split('. ')[0])).toEqual(['Owner', 'Mother']);   // its name leads the help
  });
});
