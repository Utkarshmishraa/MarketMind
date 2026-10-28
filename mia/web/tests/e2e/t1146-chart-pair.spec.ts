import {test, expect, type Page} from './support/test';
import {BASE_URL} from './support/env';
import {mockDeskList, openDeskRow} from './support/chart-fixtures';

test.use({channel: process.platform === 'win32' ? 'msedge' : undefined});

const AT = '2026-10-08T11:41:58+05:30';
const D = '2026-10-08';
const second = (day: string, time: string) => Math.floor(Date.parse(`${day}T${time}+05:30`) / 1000);
const optionIdea = {idea_id: 'T1146-I1', symbol: 'NIFTY', underlying: 'NIFTY', kind: 'OPTION', status: 'ACTIVE', opened_session: D,
  entry_at: AT, contract: {display_name: 'NIFTY 13th w OCT 25200 CE (fixture)', tradingsymbol: 'NIFTY26O1325200CE', exchange: 'NFO'}};

function fixtureCandles(symbol: string, interval: string, range: string) {
  const step = interval === '15minute' ? 900 : 300;
  const count = range === '5D' ? 250 : 60;
  const base = symbol === 'NIFTY' ? 25080 : 112;
  const last = second(D, '11:40:00');
  return Array.from({length: count}, (_, i) => {
    const close = base + i * (symbol === 'NIFTY' ? 0.3 : 0.04);
    return {time: last - (count - i - 1) * step, open: close - 1, high: close + 2, low: close - 2, close, volume: 1000 + i};
  });
}

async function mockChart(page: Page, requests: Array<{symbol: string; interval: string; range: string}>) {
  const json = (body: unknown, status = 200) => ({status, contentType: 'application/json', body: JSON.stringify(body)});
  await page.addInitScript(() => {
    const win = window as any;
    win.__miaSseUrls = [];
    win.__miaPriceStreamFixture = {packet: {source: 'fixture', ws: {connected: true}, prices: []}};
    class FixtureEventSource extends EventTarget {
      constructor(url: string) { super(); win.__miaSseUrls.push(String(url)); queueMicrotask(() => this.dispatchEvent(new Event('open'))); }
      close() {}
    }
    Object.defineProperty(window, 'EventSource', {configurable: true, writable: true, value: FixtureEventSource});
  });
  await page.route('**/*', async route => {
    const url = new URL(route.request().url());
    const base = new URL(BASE_URL);
    if (url.origin === base.origin && !url.pathname.startsWith('/mia-backend/') && !url.pathname.startsWith('/api/')) return route.continue();
    if (route.request().method() !== 'GET') return route.abort();
    return route.fulfill(json({detail: 'T-1146 fixture: not mocked'}, 503));
  });
  await page.route('**/mia-backend/tracker/api/tracker/personal/positions*', route => route.fulfill(json({items: []})));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/ideas*', route => route.fulfill(json({mode: 'LIVE', items: [optionIdea]})));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/events', route => route.fulfill({status: 200, contentType: 'text/event-stream', body: ': connected\n\n'}));
  await mockDeskList(page, {ideas: [optionIdea]});   // T-1510: the Charts list is the Desk list
  await page.route('**/mia-backend/server/zerodha/candles/history*', route => {
    const query = new URL(route.request().url()).searchParams;
    const symbol = query.get('symbol') || 'NIFTY';
    const interval = query.get('interval') || '5minute';
    const range = query.get('range') || '1D';
    requests.push({symbol, interval, range});
    return route.fulfill(json({symbol, source: 'fixture', as_of: AT, is_index: symbol === 'NIFTY',
      candles: fixtureCandles(symbol, interval, range), levels: {}}));
  });
}

test('T-1146 range round-trip keeps underlying history and 15m pair data aligned', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(AT));
  const requests: Array<{symbol: string; interval: string; range: string}> = [];
  await mockChart(page, requests);
  await page.goto('/chart');
  await expect(page.getByTestId('chart')).toBeVisible({timeout: 60_000});
  await openDeskRow(page, 'NIFTY 13th w OCT 25200 CE');

  const pair = page.getByTestId('paired-chart');
  const underlying = pair.getByTestId('paired-chart-underlying');
  const option = pair.getByTestId('paired-chart-contract');
  await expect(pair).toBeVisible();
  await expect.poll(() => requests.some(r => r.symbol === 'NIFTY26O1325200CE' && r.range === '1D')).toBe(true);
  await expect(underlying).toHaveAttribute('data-range', '1D');
  await expect.poll(async () => Number(await underlying.getAttribute('data-candle-count'))).toBeGreaterThan(1);

  await page.getByTestId('live-chart-more-menu').getByRole('button', {name: 'More chart settings'}).click();   // T-1510: the range sits in More
  const range = page.getByTestId('live-chart-range');
  await range.selectOption('5D');
  // T-1947: the page opens on 15-minute candles, which 5D keeps
  await expect.poll(() => requests.some(r => r.symbol === 'NIFTY' && r.range === '5D' && r.interval === '15minute')).toBe(true);
  await expect.poll(() => requests.some(r => r.symbol === 'NIFTY26O1325200CE' && r.range === '5D' && r.interval === '15minute')).toBe(true);
  await expect(underlying).toHaveAttribute('data-range', '5D');
  await expect.poll(async () => Number(await underlying.getAttribute('data-candle-count'))).toBeGreaterThan(100);

  await range.selectOption('1D');
  await expect.poll(() => requests.some(r => r.symbol === 'NIFTY' && r.range === '1D' && r.interval === '15minute')).toBe(true);
  await expect.poll(async () => Number(await underlying.getAttribute('data-candle-count'))).toBeGreaterThan(1);
  expect(await underlying.getAttribute('data-timeframe')).toBe('15minute');

  await page.getByTestId('live-chart-timeframe').selectOption('5minute');
  await expect.poll(() => requests.some(r => r.symbol === 'NIFTY' && r.range === '1D' && r.interval === '5minute')).toBe(true);
  await expect.poll(() => requests.some(r => r.symbol === 'NIFTY26O1325200CE' && r.range === '1D' && r.interval === '5minute')).toBe(true);
  await expect(underlying).toHaveAttribute('data-timeframe', '5minute');
  await expect(option).toHaveAttribute('data-timeframe', '5minute');
  await expect(underlying).toHaveAttribute('data-candle-count', /^[1-9]\d*$/);
  await expect(option).toHaveAttribute('data-candle-count', /^[1-9]\d*$/);
  expect(await underlying.getAttribute('data-first-candle')).toBe(await option.getAttribute('data-first-candle'));
  const lastUnderlying = Number(await underlying.getAttribute('data-last-candle'));
  const lastOption = Number(await option.getAttribute('data-last-candle'));
  expect(Math.abs(lastUnderlying - lastOption)).toBeLessThanOrEqual(900); // latest forming 15m candle may be omitted from the main closed-history view
});
