import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest';
import {
  DASH, displayNameOf, eventName, formatStrike, getPersonalTrade, kiteDisplayName, ordinal, parseTradingsymbol, setPersonalPlan,
  syncPersonal,
} from '../lib/personal-trades';
import { tradeRisk } from '../lib/open-risk.js';

const json = (body, status = 200) => ({ ok: status >= 200 && status < 300, status, json: async () => body, headers: {get: () => null} });

describe('fetchers', () => {
  // Browser context: the transport resolves to the same-origin proxy paths only when `window` exists.
  beforeAll(() => vi.stubGlobal('window', {}));
  afterAll(() => vi.unstubAllGlobals());
  it('reads one closed trade file through the tracker proxy', async () => {
    const f = vi.fn(async () => json({ item: { id: 'c1' } }));
    expect(await getPersonalTrade('c1', f)).toEqual({ id: 'c1' });
    expect(f.mock.calls[0][0]).toBe('/api/trades/personal/closed/c1');
  });
  it('surfaces the 503 detail text', async () => {
    const f = async () => json({ detail: 'Kite not logged in on this machine' }, 503);
    await expect(getPersonalTrade('c2', f)).rejects.toThrow('Kite not logged in on this machine');
  });
  it('reports an unreachable tracker', async () => {
    await expect(syncPersonal(async () => { throw new TypeError('fetch failed'); })).rejects.toThrow('Your trade record unreachable');
  });
  it('POSTs sync and your own plan', async () => {
    const f = vi.fn(async () => json({ status: 'ok' }));
    expect(await syncPersonal(f)).toEqual({ status: 'ok' });
    expect(f.mock.calls[0][1].method).toBe('POST');
    await setPersonalPlan('o1', { stop: 92 }, f);
    expect(f.mock.calls[1][0]).toBe('/api/trades/personal/positions/o1/plan');
    expect(JSON.parse(f.mock.calls[1][1].body)).toEqual({ stop: 92 });
  });
});

describe('event names', () => {
  it('says an event type in words, never the raw constant', () => {
    expect(eventName('STOP_HIT')).toBe('Stop hit');
    expect(eventName('PERSONAL_OPENED')).toBe('Personal opened');   // FT-40: no raw enum names
    expect(eventName(undefined)).toBe(DASH);
  });
});

// Same cases as orchestrator/tests/test_kite_names.py (Python market_contracts/kite_names.py) — keep them in step.
const KITE_CASES = [
  [['NIFTY', '2026-10-06', 22400.0, 'CE', 'NIFTY26O0622400CE', null], 'NIFTY 6th w OCT 22400 CE'],
  [['NIFTY', '2026-10-27', 22400.0, 'PE', 'NIFTY26OCT22400PE', null], 'NIFTY OCT 22400 PE'],
  [['NIFTY', '2026-10-01', 25000, 'CE', 'NIFTY26O0125000CE', null], 'NIFTY 1st w OCT 25000 CE'],
  [['NIFTY', '2026-01-02', 25000, 'CE', 'NIFTY2610225000CE', null], 'NIFTY 2nd w JAN 25000 CE'],
  [['SENSEX', '2026-09-03', 81000, 'PE', 'SENSEX2690381000PE', null], 'SENSEX 3rd w SEP 81000 PE'],
  [['NIFTY', '2026-11-11', 24000, 'CE', 'NIFTY26N1124000CE', null], 'NIFTY 11th w NOV 24000 CE'],
  [['NIFTY', '2026-11-12', 24000, 'CE', 'NIFTY26N1224000CE', null], 'NIFTY 12th w NOV 24000 CE'],
  [['NIFTY', '2026-11-13', 24000, 'CE', 'NIFTY26N1324000CE', null], 'NIFTY 13th w NOV 24000 CE'],
  [['NIFTY', '2026-12-21', 24000, 'PE', 'NIFTY26D2124000PE', null], 'NIFTY 21st w DEC 24000 PE'],
  [['NIFTY', '2026-12-22', 24000, 'PE', 'NIFTY26D2224000PE', null], 'NIFTY 22nd w DEC 24000 PE'],
  [['NIFTY', '2026-12-23', 24000, 'PE', 'NIFTY26D2324000PE', null], 'NIFTY 23rd w DEC 24000 PE'],
  [['NIFTY', '2026-12-31', 24000, 'PE', 'NIFTY26D3124000PE', null], 'NIFTY 31st w DEC 24000 PE'],
  [['NIFTY', '2026-10-14', 24000, 'CE', 'NIFTY26O1424000CE', null], 'NIFTY 14th w OCT 24000 CE'],
  [['APLAPOLLO', '2026-10-27', 2140.0, 'PE', 'APLAPOLLO26OCT2140PE', null], 'APLAPOLLO OCT 2140 PE'],
  [['IDEA', '2026-10-27', 7.5, 'CE', 'IDEA26OCT7.5CE', null], 'IDEA OCT 7.5 CE'],
  [['HDFCBANK', '2026-10-27', 1067.50, 'CE', null, true], 'HDFCBANK OCT 1067.5 CE'],
  [['M&M', '2026-10-27', 3200.0, 'CE', 'M&M26OCT3200CE', null], 'M&M OCT 3200 CE'],
  [['NIFTY', '2026-10-06', 22400, 'CE', null, null], 'NIFTY 6th w OCT 22400 CE'],
  [['NIFTY', '2026-10-27', 22400, 'CE', null, true], 'NIFTY OCT 22400 CE'],
  [['NIFTY', '2026-10-27', 22400, 'CE', null, false], 'NIFTY 27th w OCT 22400 CE'],
  [['NIFTY', '2026-10-27', 22400, 'CE', 'NIFTY26OCT22400CE', false], 'NIFTY OCT 22400 CE'],
  [[null, null, null, null, 'NIFTY26O0622400CE', null], 'NIFTY 6th w OCT 22400 CE'],
  [[null, null, null, null, 'BANKNIFTY26OCT52000PE', null], 'BANKNIFTY OCT 52000 PE'],
  [['NIFTY', '2026-10-27', null, 'FUT', 'NIFTY26OCTFUT', null], 'NIFTY OCT FUT'],
  [[null, null, null, null, 'RELIANCE26NOVFUT', null], 'RELIANCE NOV FUT'],
  [['RELIANCE', null, null, null, 'RELIANCE', null], 'RELIANCE'],
  [['INFY', null, null, 'EQ', 'INFY', null], 'INFY'],
];

describe('Zerodha Kite names', () => {
  it.each(KITE_CASES)('%j -> %s', ([underlying, expiry, strike, optionType, tradingsymbol, monthly], expected) => {
    expect(kiteDisplayName({ underlying, expiry, strike, option_type: optionType, tradingsymbol, monthly })).toBe(expected);
  });
  it('ordinals and strikes', () => {
    expect([1, 2, 3, 4, 10, 11, 12, 13, 14, 20, 21, 22, 23, 24, 30, 31].map(ordinal)).toEqual(['1st', '2nd', '3rd', '4th',
      '10th', '11th', '12th', '13th', '14th', '20th', '21st', '22nd', '23rd', '24th', '30th', '31st']);
    expect([22400.0, 22400, 22.5, 1067.50, 0.05].map(formatStrike)).toEqual(['22400', '22400', '22.5', '1067.5', '0.05']);
  });
  it('parses Kite tradingsymbols', () => {
    expect(parseTradingsymbol('NFO:NIFTY26O0622400CE')).toEqual({ style: 'WEEKLY', underlying: 'NIFTY', month: 10, day: 6,
      strike: 22400, option_type: 'CE' });
    expect(parseTradingsymbol('NIFTY26OCT22400CE').style).toBe('MONTHLY');
    expect(parseTradingsymbol('NIFTY26OCTFUT').style).toBe('FUTURE');
    expect(parseTradingsymbol('RELIANCE')).toBeNull();
    expect(parseTradingsymbol('NIFTY26XYZ22400CE')).toBeNull();
  });
  it("prefers the server's display_name, else builds it from the position", () => {
    expect(displayNameOf({ display_name: 'NIFTY 6th w OCT 22400 CE', tradingsymbol: 'X' })).toBe('NIFTY 6th w OCT 22400 CE');
    expect(displayNameOf({ tradingsymbol: 'NIFTY26O0622400CE', underlying: 'NIFTY', expiry: '2026-10-06', strike: 22400,
      option_type: 'CE', kind: 'OPTION' })).toBe('NIFTY 6th w OCT 22400 CE');
    expect(displayNameOf({ tradingsymbol: 'TCS26OCTFUT', kind: 'FUTURE', underlying: 'TCS', expiry: '2026-10-27' })).toBe('TCS OCT FUT');
    expect(displayNameOf({ tradingsymbol: 'INFY', kind: 'EQUITY', underlying: 'INFY' })).toBe('INFY');
    expect(displayNameOf({})).toBe(DASH);
  });
});

// T-400 design 9.2 (SIMULATED figures) on the T-882 facts-only shapes: no 1R, no daily budget. The client renders the
// Tracker's fields and computes nothing; "R-multiple" is of the trade's own risk.
const OPEN_93 = {
  ltp: 121.5,
  risk_now: { stop: 96, stop_source: 'MIA_RULE', risk_at_stop: 1653.89, risk_at_stop_r: 0.55, exit_charges: 41.2, exit_slippage: 32.5,
    entry_charges: 40.69, r_multiple_now: 0.06, r_multiple_basis: "the trade's own risk from the stop recorded at entry", reason: null, text: null },
  time_facts: { plan_exit_at: '2026-10-08T09:45:00Z', minutes_to_plan_exit: 70.4, mis_square_off_at: '15:26', minutes_to_mis_square_off: 81,
    mis_applies: true, mis_note: null },
};
const DAY_93 = { entries_today: 3, minutes_since_last_loss: 12.4, last_loss_closed_at: '2026-10-08T08:23:00Z',
  budget: { daily_budget: null, realised_net: -2399.65, open_risk: 1653.89, used: 4053.54, remaining: null, used_pct: null,
    one_r: null, one_r_available: null, unavailable: { daily_budget: 'removed (T-882): no personal rule' } } };

describe('T-400 risk now (design 9.2, T-885 facts only; T-2507: lib/open-risk.js tradeRisk)', () => {
  it('shows the money to the current stop in rupees only, incl. charges and slippage (no 1R unit, T-885)', () => {
    const r = tradeRisk(OPEN_93);
    expect(r).toMatchObject({ state: 'ok', value: 1653.89, text: '₹1,654 to stop', stop: 96, exitSlippage: 32.5 });
    expect(`${r.text} ${r.title}`).not.toMatch(/1R|0\.55 R/);
  });
  it('says no stop when there is none, never ₹0', () => {
    const none = { ltp: 121.5, risk_now: { stop: null, risk_at_stop: null, risk_at_stop_r: null, r_multiple_now: null, reason: 'no stop', text: 'UNKNOWN: no stop set' } };
    expect(tradeRisk(none)).toMatchObject({ state: 'nostop', value: null, text: 'No stop' });
    expect(tradeRisk({ risk_now: { ...OPEN_93.risk_now, risk_at_stop_r: null } }).value).toBe(1653.89);
  });
});
