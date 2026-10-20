import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest';
import {
  DASH, aggregatePnlContract, computeTotals, contractParts, defaultRange, directionOf, displayNameOf, distance, fmtHold, fmtPrice, fmtRupees,
  formatStrike, getPersonalPositions, getPersonalTrades, importTradebook, kiteDisplayName, kiteExpiryLabel, ladder, levelRows,
  ordinal, parseTradingsymbol, sortedEvents, statusTone, syncPersonal, verdictOf, sizingOf, entriesLine, dayLine, eventLabel,
  closedRMultiple, dayRiskLine, disciplineLine, fmtRMultiple, riskPerLotLine, rMultipleNowLine, riskNowLine, sizingChip, timeFactsLines,
} from '../lib/personal-trades';

const json = (body, status = 200) => ({ ok: status >= 200 && status < 300, status, json: async () => body });

describe('formatters', () => {
  it('shows unknown values as a dash, never 0', () => {
    expect(fmtPrice(null)).toBe(DASH);
    expect(fmtPrice(undefined)).toBe(DASH);
    expect(fmtPrice('')).toBe(DASH);
    expect(fmtRupees(null)).toBe(DASH);
    expect(fmtHold(undefined)).toBe(DASH);
    expect(fmtRupees(0)).toBe('₹0.00');
  });
  it('signs rupees and formats hold time', () => {
    expect(fmtRupees(1234.5)).toBe('+₹1,234.50');
    expect(fmtRupees(-50)).toBe('−₹50.00');
    expect(fmtRupees(1500, { signed: false })).toBe('₹1,500.00');
    expect(fmtHold(45)).toBe('45m');
    expect(fmtHold(125)).toBe('2h 05m');
    expect(fmtHold(1500)).toBe('1d 1h');
  });
  it('defaults to the last 30 IST days', () => {
    const r = defaultRange(Date.parse('2026-10-05T04:00:00Z'));
    expect(r).toEqual({ from: '2026-09-05', to: '2026-10-05' });
  });
});

describe('contract description', () => {
  it('reads CE buyers as bullish and PE buyers as bearish', () => {
    expect(directionOf({ quantity: 75, option_type: 'CE' })).toMatchObject({ side: 'BUY', type: 'CE', bias: 'bullish' });
    expect(directionOf({ quantity: 75, option_type: 'PE' }).bias).toBe('bearish');
    expect(directionOf({ quantity: -75, option_type: 'CE' }).bias).toBe('bearish');
  });
  it('builds strike, expiry and lots', () => {
    const c = contractParts({ quantity: 150, option_type: 'CE', underlying: 'NIFTY', strike: 24500, expiry: '2026-10-09', lots: 2, lot_size: 75 });
    expect(c).toMatchObject({ head: 'BUY CE', bias: 'bullish', strike: 'NIFTY 24,500', expiry: '9th Oct', lots: '2 lots × 75' });
  });
  it('tolerates missing fields', () => {
    expect(contractParts({})).toMatchObject({ head: DASH, bias: null, strike: null, lots: null });
  });
});

describe('levels and ladder', () => {
  const p = { avg_price: 100, ltp: 110, levels: { stop: 80, targets: [120, 140], trailing_stop: 95 } };
  it('computes distance from LTP', () => {
    expect(distance(120, 110)).toEqual({ pts: 10, pct: (10 / 110) * 100 });
    expect(distance(null, 110)).toBeNull();
    const rows = levelRows(p);
    expect(rows.map(r => r.label)).toEqual(['Stop', 'Trailing stop', 'T1', 'T2']);
    expect(rows[0].distance.pts).toBe(-30);
  });
  it('places stop at 0%, last target at 100% and LTP between', () => {
    const bar = ladder(p);
    expect(bar.marks[0]).toMatchObject({ key: 'stop', pct: 0 });
    expect(bar.marks.at(-1).pct).toBe(100);
    expect(bar.ltpPct).toBeCloseTo(50);
  });
  it('runs stop → targets for a short too', () => {
    const bar = ladder({ avg_price: 100, ltp: 90, levels: { stop: 120, targets: [80] } });
    expect(bar.inverted).toBe(true);
    expect(bar.marks[0].pct).toBe(0);
    expect(bar.marks.at(-1).pct).toBe(100);
  });
  it('returns null without stop or entry', () => {
    expect(ladder({ avg_price: 100 })).toBeNull();
    expect(ladder({ levels: { stop: 80 } })).toBeNull();
  });
});

describe('status and events', () => {
  it('maps status chips to tones', () => {
    expect(statusTone('STOP HIT')).toBe('bad');
    expect(statusTone('STOP NEAR')).toBe('warn');
    expect(statusTone('T1 HIT')).toBe('good');
    expect(statusTone('OPEN')).toBeUndefined();
  });
  it('sorts events newest first', () => {
    const ev = sortedEvents([{ type: 'A', at: '2026-10-05T09:20:00+05:30' }, { type: 'B', at: '2026-10-05T10:00:00+05:30' }]);
    expect(ev.map(e => e.type)).toEqual(['B', 'A']);
    expect(sortedEvents(undefined)).toEqual([]);
  });
});

describe('totals', () => {
  it('computes count, win rate, net, avg R and worst from rows', () => {
    const t = computeTotals([
      { id: 1, tradingsymbol: 'A', gross_since_entry: 1100, charges_since_entry: 100, net_since_entry: 1000, r_multiple: 2 },
      { id: 2, tradingsymbol: 'B', gross_since_entry: -400, charges_since_entry: 100, net_since_entry: -500, r_multiple: -1 },
      { id: 3, tradingsymbol: 'C', gross_since_entry: 200, charges_since_entry: null, charges_since_entry_reason: 'broker fee missing', net_since_entry: null },
    ]);
    expect(t).toMatchObject({ count: 3, priced: 2, winRate: 50, net: 500, avgR: 0.5 });
    expect(t.worst).toEqual({ id: 2, tradingsymbol: 'B', net_pnl: -500 });
    expect(t).toMatchObject({gross: 900, charges: 200});
  });
  it('keeps unknown totals null on empty input', () => {
    expect(computeTotals([])).toMatchObject({ count: 0, winRate: null, net: null, avgR: null, worst: null });
  });
});

describe('T-620 P&L contract aggregation', () => {
  it('keeps square-off charges and returns the source reason when any contract field is unknown', () => {
    const rows = [
      {gross_since_entry: 1500, charges_since_entry: 220, net_since_entry: 1280, net_since_entry_basis: 'gross − charges'},
      {gross_since_entry: 100, charges_since_entry: null, charges_since_entry_reason: 'costs config unavailable', net_since_entry: null, net_since_entry_reason: 'charges unknown'},
    ];
    expect(aggregatePnlContract(rows, 'gross_since_entry')).toMatchObject({value: 1600, count: 2});
    expect(aggregatePnlContract(rows, 'charges_since_entry')).toMatchObject({value: null, reason: 'costs config unavailable'});
    expect(aggregatePnlContract(rows, 'net_since_entry')).toMatchObject({value: null, reason: 'charges unknown'});
  });

  it('uses a short reason for an empty day contract and an empty open set', () => {
    expect(aggregatePnlContract([], 'net_today')).toMatchObject({value: null, reason: 'No trades closed today'});
    expect(aggregatePnlContract([], 'gross_since_entry')).toMatchObject({value: null, reason: 'No open positions'});
    expect(aggregatePnlContract([], 'other')).toMatchObject({value: null, reason: 'No Tracker contract rows'});
  });
});

describe('fetchers', () => {
  // Browser context: the transport resolves to the same-origin proxy paths only when `window` exists.
  beforeAll(() => vi.stubGlobal('window', {}));
  afterAll(() => vi.unstubAllGlobals());
  it('reads positions through the tracker proxy', async () => {
    const f = vi.fn(async () => json({ as_of: 'x', items: [{ id: 1 }] }));
    const r = await getPersonalPositions(f);
    expect(f.mock.calls[0][0]).toBe('/mia-backend/tracker/api/tracker/personal/positions?status=open');
    expect(r).toEqual({ as_of: 'x', items: [{ id: 1 }], day: null, sync: null });
  });
  it('defaults missing items to an empty list', async () => {
    expect(await getPersonalPositions(async () => json({}))).toEqual({ as_of: null, items: [], day: null, sync: null });
  });
  it('passes the date range for closed trades', async () => {
    const f = vi.fn(async () => json({ items: [] }));
    await getPersonalTrades({ from: '2026-09-05', to: '2026-10-05' }, f);
    expect(f.mock.calls[0][0]).toBe('/mia-backend/tracker/api/tracker/personal/trades?from=2026-09-05&to=2026-10-05');
  });
  it('surfaces the 503 detail text', async () => {
    const f = async () => json({ detail: 'Kite not logged in on this machine' }, 503);
    await expect(getPersonalPositions(f)).rejects.toThrow('Kite not logged in on this machine');
  });
  it('reports an unreachable tracker', async () => {
    await expect(syncPersonal(async () => { throw new TypeError('fetch failed'); })).rejects.toThrow('Trade Tracker unreachable');
  });
  it('POSTs sync', async () => {
    const f = vi.fn(async () => json({ status: 'ok' }));
    expect(await syncPersonal(f)).toEqual({ status: 'ok' });
    expect(f.mock.calls[0][1].method).toBe('POST');
  });
  it('uploads the tradebook as multipart field "file" to Athena', async () => {
    const f = vi.fn(async () => json({ imported: 3, duplicates: 1, rejected: 0 }));
    const file = new File(['a,b\n'], 'tradebook.csv', { type: 'text/csv' });
    const r = await importTradebook(file, f);
    const [url, init] = f.mock.calls[0];
    expect(url).toBe('/mia-backend/athena/broker/kite/tradebook/import');
    expect(init.method).toBe('POST');
    expect(init.body.get('file').name).toBe('tradebook.csv');
    expect(init.headers).toBeUndefined();
    expect(r.imported).toBe(3);
  });
  it('refuses an import without a file', async () => {
    await expect(importTradebook(null, vi.fn())).rejects.toThrow('Choose the Console tradebook CSV first');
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
  it('ordinals, strikes and expiry labels', () => {
    expect([1, 2, 3, 4, 10, 11, 12, 13, 14, 20, 21, 22, 23, 24, 30, 31].map(ordinal)).toEqual(['1st', '2nd', '3rd', '4th',
      '10th', '11th', '12th', '13th', '14th', '20th', '21st', '22nd', '23rd', '24th', '30th', '31st']);
    expect([22400.0, 22400, 22.5, 1067.50, 0.05].map(formatStrike)).toEqual(['22400', '22400', '22.5', '1067.5', '0.05']);
    expect(kiteExpiryLabel('2026-10-06')).toBe('6th Oct');
    expect(kiteExpiryLabel('2026-10-22')).toBe('22nd Oct');
    expect(kiteExpiryLabel(null)).toBeNull();
  });
  it('parses Kite tradingsymbols', () => {
    expect(parseTradingsymbol('NFO:NIFTY26O0622400CE')).toEqual({ style: 'WEEKLY', underlying: 'NIFTY', month: 10, day: 6,
      strike: 22400, option_type: 'CE' });
    expect(parseTradingsymbol('NIFTY26OCT22400CE').style).toBe('MONTHLY');
    expect(parseTradingsymbol('NIFTY26OCTFUT').style).toBe('FUTURE');
    expect(parseTradingsymbol('RELIANCE')).toBeNull();
    expect(parseTradingsymbol('NIFTY26XYZ22400CE')).toBeNull();
  });
  it('prefers Athena display_name, else builds it from the position', () => {
    expect(displayNameOf({ display_name: 'NIFTY 6th w OCT 22400 CE', tradingsymbol: 'X' })).toBe('NIFTY 6th w OCT 22400 CE');
    expect(displayNameOf({ tradingsymbol: 'NIFTY26O0622400CE', underlying: 'NIFTY', expiry: '2026-10-06', strike: 22400,
      option_type: 'CE', kind: 'OPTION' })).toBe('NIFTY 6th w OCT 22400 CE');
    expect(displayNameOf({ tradingsymbol: 'TCS26OCTFUT', kind: 'FUTURE', underlying: 'TCS', expiry: '2026-10-27' })).toBe('TCS OCT FUT');
    expect(displayNameOf({ tradingsymbol: 'INFY', kind: 'EQUITY', underlying: 'INFY' })).toBe('INFY');
    expect(displayNameOf({})).toBe(DASH);
  });
});

// R-083 / T-253: the client shows the server verdict and sizing only; there is no client-side advice.
describe('server verdict, sizing and day summary (no client-side advice)', () => {
  it('renders the server verdict and ignores positions without one', () => {
    expect(verdictOf({ verdict: { action: 'HOLD', headline: 'Hold — stop 42.00' } }).action).toBe('HOLD');
    expect(verdictOf({ verdict: null })).toBeNull();
    expect(verdictOf({ levels: { stop: 42 }, ltp: 50 })).toBeNull();   // nothing is computed here
  });
  it('exposes sizing FACTS only: risk per lot and at the stop, no 1R (T-885)', () => {
    // T-882 Tracker shape: budget null, reason 'no personal 1R (T-882): facts only'; SIMULATED figures.
    const s = sizingOf({ sizing: { budget: null, budget_label: null, risk_at_stop: 6300, one_lot_risk: 3150, lots_that_fit: null,
      flag: null, text: null, reason: 'no personal 1R (T-882): facts only' } });
    expect(s).toEqual({ riskAtStop: 6300, oneLotRisk: 3150, flag: null, text: null });
    expect(riskPerLotLine(s)).toBe('₹3,150.00 per lot (entry to the entry stop, gross)');
    expect(riskPerLotLine(null)).toBe(DASH);
    expect(sizingChip({ sizing: { budget: null, one_lot_risk: 3150 } })).toMatchObject({ label: '₹3,150.00/lot', tone: undefined });
    expect(sizingChip({ sizing: { budget: null, one_lot_risk: null } }).label).toBe(DASH);
    expect(JSON.stringify([riskPerLotLine(s), sizingChip({ sizing: { budget: null, one_lot_risk: 3150 } })])).not.toMatch(/1R|budget|within/);
    expect(sizingOf({})).toBeNull();
  });
  it('shows entries today as a count, with no personal limit (T-882)', () => {
    expect(entriesLine({ entries_today: 7, entries_limit: 2 })).toBe('7 entries today');
    expect(entriesLine(null)).toBe(DASH);
  });
  it('keeps unknown day figures as dashes', () => {
    expect(dayLine({ trades: 3, open_legs: 1, realised: null, unrealised: 12, total: null })).toBe('3 closed · 1 open · realised — · open +₹12.00 · day —');
  });
  it('labels retired rule events', () => {
    // T-913: the Tracker's flag (config/alerts.yaml retired.events) is the one source
    expect(eventLabel({ type: 'LIMIT_STOP_ADVISED', retired: true })).toBe('Limit stop advised (retired rule)');
    expect(eventLabel({ type: 'STOP_HIT' })).toBe('Stop hit');
    expect(eventLabel({ type: 'PERSONAL_OPENED' })).toBe('Personal opened');   // FT-40: no raw enum names
    expect(eventLabel({})).toBe(DASH);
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

describe('T-400 risk now, time facts and the day facts (design 9.2, T-885 facts only)', () => {
  it('formats R-multiples as bare signed numbers', () => {
    expect(fmtRMultiple(0.06)).toBe('+0.06');
    expect(fmtRMultiple(-1.2)).toBe('−1.20');
    expect(fmtRMultiple(undefined)).toBe(DASH);
  });
  it('shows risk at the current stop in rupees only, incl. charges and slippage (no 1R unit, T-885)', () => {
    const r = riskNowLine(OPEN_93);
    expect(r.text).toBe('Risk at stop 96.00: ₹1,653.89 (incl. charges and slippage)');
    expect(`${r.text} ${r.title}`).not.toMatch(/1R|0\.55 R/);
    expect(r.unknown).toBe(false);
    expect(r.title).toContain('exit slippage ₹32.50');
    expect(rMultipleNowLine(OPEN_93).text).toBe('Now R-multiple +0.06 (LTP 121.50)');
  });
  it('says UNKNOWN when there is no stop, never ₹0', () => {
    const none = { ltp: 121.5, risk_now: { stop: null, risk_at_stop: null, risk_at_stop_r: null, r_multiple_now: null, reason: 'no stop', text: 'UNKNOWN: no stop set' } };
    expect(riskNowLine(none)).toMatchObject({ text: 'UNKNOWN: no stop set', unknown: true });
    expect(riskNowLine({})).toMatchObject({ text: 'UNKNOWN: no stop set', unknown: true });
    expect(rMultipleNowLine(none).text).toBe('Now R-multiple UNKNOWN');
    const noR = riskNowLine({ risk_now: { ...OPEN_93.risk_now, risk_at_stop_r: null } });
    expect(noR.text).toBe('Risk at stop 96.00: ₹1,653.89 (incl. charges and slippage)');
  });
  it('shows plan exit and MIS square-off only when MIS applies; the NRML note otherwise', () => {
    expect(timeFactsLines(OPEN_93)).toEqual(['Plan exit 15:15 · 70 min', 'MIS square-off 15:26 · 81 min']);
    const nrml = { time_facts: { ...OPEN_93.time_facts, mis_applies: false,
      mis_note: 'NRML: not auto squared off by Zerodha; an open position carries overnight (D-001)' } };
    expect(timeFactsLines(nrml)).toEqual(['Plan exit 15:15 · 70 min', 'NRML: not auto squared off by Zerodha; an open position carries overnight (D-001)']);
    expect(timeFactsLines({ time_facts: { plan_exit_at: null, mis_applies: null, mis_square_off_at: '15:26' } })).toEqual([]);
    expect(timeFactsLines({})).toEqual([]);
  });
  it('prints the day header as facts: realised net and open risk, never a daily budget (T-885)', () => {
    expect(dayRiskLine(DAY_93)).toBe('Realised net −₹2,399.65 · open risk at the stops ₹1,653.89');
    expect(dayRiskLine({ budget: { daily_budget: null, realised_net: null, open_risk: null, unavailable: { open_risk: 'no stop' } } }))
      .toBe('Realised net — · open risk at the stops —');
    expect(dayRiskLine({ entries_today: 1 })).toBe('Realised net — · open risk at the stops —');
    expect(dayRiskLine(null)).toBeNull();
    expect(dayRiskLine(DAY_93)).not.toMatch(/budget|UNAVAILABLE|1R/i);
    expect(disciplineLine(DAY_93)).toBe('trade 3 today · last loss closed 12 min ago');
    expect(disciplineLine({ entries_today: 1, minutes_since_last_loss: null })).toBe('trade 1 today');
    expect(disciplineLine({})).toBeNull();
  });
  it('shows closed R-multiples gross / net and averages the net one', () => {
    expect(closedRMultiple({ r_gross: 1.25, r_net: 1.1, r_basis: 'the stop recorded at entry' })).toMatchObject({ gross: 1.25, net: 1.1, text: '+1.25 / +1.10' });
    expect(closedRMultiple({ r_multiple: -1 })).toMatchObject({ gross: null, net: -1, text: '— / −1.00' });
    expect(closedRMultiple({}).text).toBe(DASH);
    expect(computeTotals([{ r_net: 1, r_multiple: 5 }, { r_multiple: -0.5 }]).avgR).toBe(0.25);
  });
});
