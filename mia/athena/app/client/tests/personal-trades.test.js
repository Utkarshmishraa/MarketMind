import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest';
import {
  DASH, computeTotals, contractParts, defaultRange, directionOf, displayNameOf, distance, fmtHold, fmtPrice, fmtRupees,
  formatStrike, getPersonalPositions, getPersonalTrades, importTradebook, kiteDisplayName, kiteExpiryLabel, ladder, levelRows,
  ordinal, parseTradingsymbol, sortedEvents, statusTone, syncPersonal, verdictOf, sizingOf, entriesLine, dayLine, eventLabel,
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
      { id: 1, tradingsymbol: 'A', net_pnl: 1000, r_multiple: 2 },
      { id: 2, tradingsymbol: 'B', net_pnl: -500, r_multiple: -1 },
      { id: 3, tradingsymbol: 'C', net_pnl: null },
    ]);
    expect(t).toMatchObject({ count: 3, priced: 2, winRate: 50, net: 500, avgR: 0.5 });
    expect(t.worst).toEqual({ id: 2, tradingsymbol: 'B', net_pnl: -500 });
  });
  it('keeps unknown totals null on empty input', () => {
    expect(computeTotals([])).toMatchObject({ count: 0, winRate: null, net: null, avgR: null, worst: null });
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
    expect(r).toEqual({ as_of: 'x', items: [{ id: 1 }], day: null });
  });
  it('defaults missing items to an empty list', async () => {
    expect(await getPersonalPositions(async () => json({}))).toEqual({ as_of: null, items: [], day: null });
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
  it('exposes sizing as information with a dash for unknowns', () => {
    const s = sizingOf({ sizing: { budget: 1500, risk_at_stop: 6300, one_lot_risk: 3150, lots_that_fit: 0, flag: 'SKIP_SIZE', text: 'skip: one lot exceeds the budget' } });
    expect(s).toMatchObject({ budget: 1500, lotsThatFit: 0, flag: 'SKIP_SIZE' });
    expect(sizingOf({})).toBeNull();
  });
  it('shows entries against the limit as information', () => {
    expect(entriesLine({ entries_today: 7, entries_limit: 2 })).toBe('7 entries today (limit 2)');
    expect(entriesLine(null)).toBe(DASH);
  });
  it('keeps unknown day figures as dashes', () => {
    expect(dayLine({ trades: 3, open_legs: 1, realised: null, unrealised: 12, total: null })).toBe('3 closed · 1 open · realised — · open +₹12.00 · day —');
  });
  it('labels retired rule events', () => {
    expect(eventLabel({ type: 'LIMIT_STOP_ADVISED' })).toBe('Limit stop advised (retired rule)');
    expect(eventLabel({ type: 'STOP_HIT' })).toBe('Stop hit');
    expect(eventLabel({ type: 'PERSONAL_OPENED' })).toBe('Personal opened');   // FT-40: no raw enum names
    expect(eventLabel({})).toBe(DASH);
  });
});
