// T-3268: the Dashboard's company map is ONE read (members + their quotes; it waited for the member list, then read the
// quotes in batches), and a quote batch that could not be read says why instead of leaving the map empty.
import {afterEach, describe, expect, it, vi} from 'vitest';
import {QueryClient} from '@tanstack/react-query';
import {readIndexUniverse} from '../components/dashboard/useDashboardData';

const json = body => new Response(JSON.stringify(body), {status: 200, headers: {'content-type': 'application/json'}});
const MEMBERS = [{symbol: 'SBIN', name: 'SBI', sector: 'Banks', provider_symbol: 'NSE:SBIN'},
  {symbol: 'INFY', name: 'Infosys', sector: 'IT', provider_symbol: 'NSE:INFY'}];

afterEach(() => vi.unstubAllGlobals());

describe('Dashboard company map', () => {
  it('reads members and quotes in one request', async () => {
    const fetchMock = vi.fn(async () => json({status: 'AVAILABLE', source: 'NSE', members: MEMBERS,
      quote_batches: [{quotes: [{instrument: 'NSE:SBIN', status: 'VALID', last_price: 800, change_pct: 1.2}, {instrument: 'NSE:INFY', status: 'VALID', last_price: 1500, change_pct: -0.4}]}]}));
    vi.stubGlobal('fetch', fetchMock);
    const view = await readIndexUniverse(new QueryClient(), 'NIFTY 50', 60_000);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(String(fetchMock.mock.calls[0][0])).toMatch(/\/kite\/dashboard\/universe\?symbol=NIFTY%2050$/);
    expect(view.items.map(i => [i.symbol, i.currentPrice, i.dayChangePct])).toEqual([['SBIN', 800, 1.2], ['INFY', 1500, -0.4]]);
    expect(view.status).toBe('AVAILABLE');
  });
  it('a batch that could not be read keeps the companies and names the reason', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => json({status: 'AVAILABLE', source: 'NSE', members: MEMBERS,
      quote_batches: [{quotes: [], failed: 'market data busy'}]})));
    const view = await readIndexUniverse(new QueryClient(), 'NIFTY 50', 60_000);
    expect(view.items.map(i => i.symbol)).toEqual(['SBIN', 'INFY']);
    expect(view.status).toBe('DEGRADED');
    expect(view.error).toBe('Live quotes could not be read (market data busy) · company list only · retrying');
  });
});
