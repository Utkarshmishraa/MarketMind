// T-4310 item 2 (live review 20 Nov 2026, market closed): the Option chain said 'down 29.0% today' and 'Puts are being added
// and calls cut near the price since 09:15' about Thursday. A closed chain names its day and speaks in the past tense;
// a live one keeps today and the present. SIMULATED payloads, no fetch.
import {describe, expect, it} from 'vitest';
import {changeLead, optionsKpis} from '../components/market-insight/options-model.js';

const row = (strike, ce, pe) => ({strike, call: {oi_chg: ce}, put: {oi_chg: pe}});
const since = 'since 09:15 on 19 Nov';

describe('Option chain words on a closed market', () => {
  it('the position change is in the past tense', () => {
    const calls = [row(25000, -50000, 200000)];
    expect(changeLead({strikes_matrix: calls}, {since, closed: true}).text).toBe(`Last session · Puts were added and calls cut near the price ${since}.`);
    expect(changeLead({strikes_matrix: calls}, {since}).text).toBe(`Puts are being added and calls cut near the price ${since}.`);
    expect(changeLead({strikes_matrix: [row(25000, 100000, 300000)]}, {since, closed: true}).text).toContain('Puts grew 3.0x faster');
    expect(changeLead({strikes_matrix: [row(25000, -1, -2)]}, {since, closed: true}).text).toContain('were closed on both sides');
  });
  it('the straddle change names the session day when the chain is the last session\'s', () => {
    const oi = {timestamp: '2026-11-19T15:30:00+05:30', atm_strike: 25500, expiry: '2026-11-23', pcr: 1.1, source: 'KITE_LAST_SESSION',
      last_session: {date: '2026-11-19'}, straddle: {combined_premium: 272.7, decay_pct: 29, status: 'OK', atm_strike: 25500}};
    const tile = k => k.find(t => t.id === 'straddle').change;
    expect(tile(optionsKpis({symbol: 'NIFTY', oiQuery: {data: oi}, closed: true}))).toBe('down 29.0% on Thu 19 Nov');
    expect(tile(optionsKpis({symbol: 'NIFTY', oiQuery: {data: {...oi, source: 'KITE'}}}))).toBe('down 29.0% today');
  });
});
