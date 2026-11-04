import { describe, expect, it, vi } from 'vitest';
import {
  KITE_EMPTY, REFRESH_MS, closedRow, headerCounts, kiteProblem, kiteTodayView, levelsSummary, loadKiteToday, positionRow, syncNote, syncResult,
} from '../lib/journal-view';
import { DASH, LEVELS_LABEL } from '../lib/personal-trades';

const json = (body, status = 200) => ({ ok: status >= 200 && status < 300, status, json: async () => body });

const OPEN = {
  id: 'p1', status: 'OPEN', tradingsymbol: 'NIFTY26O0622400CE', exchange: 'NFO', underlying: 'NIFTY', expiry: '2026-10-06',
  strike: 22400, option_type: 'CE', kind: 'OPTION', quantity: 75, avg_price: 100, ltp: 110.5, pnl: 787.5,
  opened_at: '2026-10-05T04:00:00Z', levels: { stop: 80, targets: [120, 140], current_stop: 80, label: 'MIA rule levels (ATR)' },
};
const CLOSED_TODAY_IN_POSITIONS = { ...OPEN, id: 'p2', status: 'CLOSED' };
const TRADE = {
  id: 't1', tradingsymbol: 'BANKNIFTY26OCT52000PE', exchange: 'NFO', underlying: 'BANKNIFTY', option_type: 'PE', quantity: 30,
  entry_price: 200, exit_price: 180, gross_pnl: -600, net_pnl: -680, exit_at: '2026-10-05T06:30:00Z', levels_at_entry: null,
};

describe('row mapping', () => {
  it('maps an open position to Zerodha name, qty, avg, LTP, P&L and levels', () => {
    const r = positionRow(OPEN);
    expect(r).toMatchObject({ state: 'OPEN', name: 'NIFTY 6th w OCT 22400 CE', symbol: 'NIFTY26O0622400CE', exchange: 'NFO',
      quantity: 75, entry: 100, mark: 110.5, markLabel: 'LTP', pnl: 787.5, levels: 'SL 80.00 · T1 120.00 · T2 140.00',
      levelsLabel: 'MIA rule levels (ATR)' });
  });
  it('maps a closed leg to its exit price and GROSS leg P&L (adds up to the day realised), net kept apart', () => {
    const r = closedRow(TRADE);
    expect(r).toMatchObject({ state: 'CLOSED', name: 'BANKNIFTY OCT 52000 PE', entry: 200, mark: 180, markLabel: 'Exit', pnl: -600, net: -680,
      levels: null, levelsLabel: null });
    expect(r.pnlBasis).toMatch(/Gross.*net of estimated costs/);
    const gross = closedRow({ ...TRADE, net_pnl: null });
    expect(gross).toMatchObject({ pnl: -600, net: null });
    expect(gross.pnlBasis).toMatch(/Gross/);
    expect(closedRow({ ...TRADE, gross_pnl: null }).pnl).toBeNull();
  });
  it('keeps unknown values unknown (null / dash), never 0', () => {
    const r = positionRow({ id: 'x' });
    expect(r).toMatchObject({ name: DASH, symbol: null, quantity: null, entry: null, mark: null, pnl: null, levels: null });
  });
  it('summarises levels, preferring the current (trailed) stop, and uses the default label', () => {
    expect(levelsSummary(null)).toBeNull();
    expect(levelsSummary({ stop: null, targets: [] })).toBeNull();
    expect(levelsSummary({ stop: 80, current_stop: 95, targets: [120] })).toBe('SL 95.00 · T1 120.00');
    expect(positionRow({ ...OPEN, levels: { stop: 80, targets: [] } }).levelsLabel).toBe(LEVELS_LABEL);
  });
});

describe('today view', () => {
  it('lists open positions plus closed legs, skipping closed rows of the positions feed; totals come from the Tracker day block', () => {
    const day = { trades: 18, open_legs: 2, total: 99, realised: 1000, unrealised: 234.5, day_net: { gross: 1234.5 } };   // T-2260: the day net's gross
    const v = kiteTodayView({ as_of: '2026-10-05T05:00:00Z', items: [OPEN, CLOSED_TODAY_IN_POSITIONS], day }, { items: [TRADE] });
    expect(v.open).toHaveLength(1);
    expect(v.closed).toHaveLength(1);
    expect(v.rows.map(r => r.state)).toEqual(['OPEN', 'CLOSED']);
    // never re-added in the browser: the server's figures are used as they are (18 closed even though one row is listed)
    expect(v.totals).toMatchObject({ open: 2, closed: 18, count: 2, pnl: 1234.5 });
    expect(v.day).toBe(day);
    expect(v.asOf).toBe('2026-10-05T05:00:00Z');
  });
  it('is empty (null P&L) when Kite has nothing today', () => {
    const v = kiteTodayView({ items: [] }, { items: [] });
    expect(v.rows).toEqual([]);
    expect(v.totals.pnl).toBeNull();
    expect(KITE_EMPTY).toBe('No positions or fills in the Kite account today');
    expect(REFRESH_MS).toBe(30000);
  });
  it('explains a degraded Kite read', () => {
    expect(syncNote({ last_sync_status: 'OK' })).toBe('');
    expect(syncNote({ last_sync_status: 'DEGRADED', last_error: 'Kite not logged in on this machine' }))
      .toBe('Last Kite read failed: Kite not logged in on this machine');
    expect(kiteTodayView({ items: [], sync: { last_sync_status: 'DEGRADED' } }, null).syncNote).toBe('Last Kite read failed');
    expect(syncResult({ last_sync_status: 'OK' })).toBe('Synced from Kite (OK)');
    expect(syncResult({ last_sync_status: 'DEGRADED', last_error: 'token expired' })).toBe('Last Kite read failed: token expired');
  });
  it('shows Kite and manual counts separately in the header', () => {
    const v = kiteTodayView({ items: [OPEN] }, { items: [TRADE] });
    expect(headerCounts(v, { count: 2, open: 1, gross_pnl_rupees: 150 })).toEqual({
      kite: 'Kite 1 open · 1 closed', kitePnl: null, manual: 'Manual 2 (1 open)', manualPnl: 150 });
    expect(headerCounts(null, null)).toEqual({ kite: null, kitePnl: null, manual: null, manualPnl: null });
  });
});

describe('loading (mocked fetch)', () => {
  const NOW = Date.parse('2026-10-05T04:00:00Z'); // 09:30 IST

  it('asks the Tracker for open positions and today\'s IST closed trades', async () => {
    const fetcher = vi.fn(async url => (String(url).includes('/personal/positions') ? json({ items: [OPEN] }) : json({ items: [TRADE] })));
    const v = await loadKiteToday(fetcher, NOW);
    const urls = fetcher.mock.calls.map(c => String(c[0]));
    expect(urls.some(u => u.endsWith('/api/trades/personal/positions?status=open'))).toBe(true);
    expect(urls.some(u => u.endsWith('/api/trades/personal/closed?from=2026-10-05&to=2026-10-05'))).toBe(true);
    expect(fetcher.mock.calls.every(c => !c[1]?.method || c[1].method === 'GET')).toBe(true);
    expect(v).toMatchObject({ today: '2026-10-05', error: '' });
    expect(v.rows).toHaveLength(2);
  });
  it('uses the IST date just after midnight IST', async () => {
    const fetcher = vi.fn(async () => json({ items: [] }));
    await loadKiteToday(fetcher, Date.parse('2026-10-04T18:45:00Z')); // 00:15 IST on 5 Oct
    expect(fetcher.mock.calls.map(c => String(c[0])).some(u => u.includes('from=2026-10-05&to=2026-10-05'))).toBe(true);
  });
  it('surfaces the 503 detail when both requests fail', async () => {
    const fetcher = vi.fn(async () => json({ detail: 'Kite not logged in on this machine' }, 503));
    await expect(loadKiteToday(fetcher, NOW)).rejects.toThrow('Kite not logged in on this machine');
  });
  it('keeps the half that loaded when one request fails', async () => {
    const fetcher = vi.fn(async url => (String(url).includes('/personal/positions') ? json({ detail: 'Kite not logged in on this machine' }, 503)
      : json({ items: [TRADE] })));
    const v = await loadKiteToday(fetcher, NOW);
    expect(v.error).toBe('Kite not logged in on this machine');
    expect(v.rows.map(r => r.state)).toEqual(['CLOSED']);
  });
  it('reports an unreachable Tracker plainly', async () => {
    const fetcher = vi.fn(async () => { throw new TypeError('network'); });
    await expect(loadKiteToday(fetcher, NOW)).rejects.toThrow('Your trade record unreachable');
    expect(kiteProblem(null)).toBe('Kite trades unavailable');
  });
});
