import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest';
import {
  DASH, computeTotals, contractParts, defaultRange, directionOf, distance, fmtHold, fmtPrice, fmtRupees, getPersonalPositions,
  getPersonalTrades, importTradebook, ladder, levelRows, sortedEvents, statusTone, syncPersonal,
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
    expect(c).toMatchObject({ head: 'BUY CE', bias: 'bullish', strike: 'NIFTY 24,500', expiry: '2026-10-09', lots: '2 lots × 75' });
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
    expect(f.mock.calls[0][0]).toBe('/mia-backend/tracker/api/tracker/personal/positions');
    expect(r).toEqual({ as_of: 'x', items: [{ id: 1 }] });
  });
  it('defaults missing items to an empty list', async () => {
    expect(await getPersonalPositions(async () => json({}))).toEqual({ as_of: null, items: [] });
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
