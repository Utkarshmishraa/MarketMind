import {test, expect, type Page} from './support/test';
import {BASE_URL} from './support/env';

const FIXED_NOW = '2026-10-21T15:30:00+05:30';
const SESSION = '2026-10-21';
const STEP = 5 * 60;
const TICKS = 10 * 60 * 5;
const MAX_HEAP_GROWTH = 50 * 1024 * 1024;

function candles(symbol: string) {
  const start = Math.floor(Date.parse(`${SESSION}T09:15:00+05:30`) / 1000);
  return Array.from({length: 75}, (_, i) => {
    const close = (symbol === 'NIFTY' ? 25100 : 165) + Math.sin(i / 5) * (symbol === 'NIFTY' ? 18 : 2) + i * 0.1;
    return {time: start + i * STEP, open: close - 0.4, high: close + 1.2, low: close - 1.1, close, volume: 1000 + i * 7};
  });
}

async function mockChart(page: Page) {
  const json = (body: unknown, status = 200) => ({status, contentType: 'application/json', body: JSON.stringify(body)});
  await page.addInitScript(() => {
    const w = window as any;
    w.__t1121FixtureTicks = 0;
    class FixtureEventSource extends EventTarget {
      static CONNECTING = 0;
      static OPEN = 1;
      static CLOSED = 2;
      readyState = FixtureEventSource.OPEN;
      onmessage: ((event: MessageEvent) => void) | null = null;
      onerror: ((event: Event) => void) | null = null;
      private timer: number | null = null;

      constructor(url: string) {
        super();
        if (!String(url).includes('/zerodha/prices/stream')) return;
        this.timer = window.setInterval(() => {
          w.__t1121FixtureTicks += 1;
          const step = w.__t1121FixtureTicks;
          const data = {source: 'FIXTURE', ws: {connected: true}, prices: [
            {symbol: 'NIFTY26OCT25200CE', exchange: 'NFO', ltp: 165 + step / 100, ageSeconds: 0},
            {symbol: 'NIFTY', exchange: 'NSE', ltp: 25100 + step / 20, ageSeconds: 0},
          ]};
          this.onmessage?.({data: JSON.stringify(data)} as MessageEvent);
        }, 200);
      }

      close() {
        this.readyState = FixtureEventSource.CLOSED;
        if (this.timer !== null) window.clearInterval(this.timer);
      }
    }
    Object.defineProperty(w, 'EventSource', {configurable: true, writable: true, value: FixtureEventSource});
  });
  await page.route('**/*', async route => {
    const url = new URL(route.request().url());
    if (url.origin === new URL(BASE_URL).origin && !url.pathname.startsWith('/mia-backend/') && !url.pathname.startsWith('/api/')) return route.continue();
    if (route.request().method() !== 'GET') return route.abort();
    return route.fulfill(json({detail: 'T-1121 fixture: request not mocked'}, 503));
  });
  await page.route('**/mia-backend/tracker/api/tracker/personal/positions*', route => route.fulfill(json({items: [
    {id: 'fixture-option-trade', status: 'OPEN', kind: 'OPTION', underlying: 'NIFTY', tradingsymbol: 'NIFTY26OCT25200CE',
      exchange: 'NFO', option_type: 'CE', quantity: 25, fill_list: []},
  ]})));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/ideas*', route => route.fulfill(json({mode: 'LIVE', items: []})));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/events', route => route.fulfill({status: 200, contentType: 'text/event-stream', body: ': connected\n\n'}));
  await page.route('**/mia-backend/server/broker/kite/trade-journal*', route => route.fulfill(json({status: 'AVAILABLE', items: []})));
  await page.route('**/mia-backend/server/zerodha/candles/history*', route => {
    const symbol = new URL(route.request().url()).searchParams.get('symbol') || 'NIFTY';
    return route.fulfill(json({symbol, source: 'fixture', is_index: symbol === 'NIFTY', candles: candles(symbol), levels: {}}));
  });
}

test('T-1121 Charts option and underlying stay within the post-GC heap bound during 10 minutes of fixture ticks', async ({page}) => {
  test.setTimeout(300_000);
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.install({time: new Date(FIXED_NOW)});
  await mockChart(page);
  await page.goto('/chart');
  await page.getByTestId('live-chart-load').click();
  await expect(page.getByTestId('paired-chart-contract')).toBeVisible({timeout: 60_000});
  await expect(page.getByTestId('paired-chart-underlying')).toBeVisible({timeout: 60_000});
  await expect(page.getByTestId('paired-chart-underlying')).toHaveAttribute('data-live-candle', /.+/);

  const cdp = await page.context().newCDPSession(page);
  await cdp.send('HeapProfiler.enable');
  await cdp.send('HeapProfiler.collectGarbage');
  const before = await cdp.send('Runtime.getHeapUsage');

  await page.clock.runFor(10 * 60 * 1000);
  expect(await page.evaluate(() => (window as any).__t1121FixtureTicks)).toBeGreaterThanOrEqual(TICKS * 2);
  await cdp.send('HeapProfiler.collectGarbage');
  const after = await cdp.send('Runtime.getHeapUsage');
  const growth = after.usedSize - before.usedSize;
  expect(growth, `post-GC JS heap grew by ${(growth / 1024 / 1024).toFixed(1)} MB`).toBeLessThan(MAX_HEAP_GROWTH);
  await cdp.detach();
});
