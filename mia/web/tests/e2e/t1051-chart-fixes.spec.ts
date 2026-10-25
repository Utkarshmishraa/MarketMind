import {test, expect, type Page} from './support/test';
import {BASE_URL} from './support/env';

// T-1051 / T-1055 (owner 18 Oct): on the Charts page the trend line button drew nothing, level labels crowded the chart,
// the notes under the chart sat in a tiny scroll strip, the header said "LIVE · Kite WebSocket" on a Sunday, and a
// replayed alert could not be opened at its moment. SIMULATED candles and prices; every other request fails closed.
const SUNDAY = '2026-10-18T17:00:00+05:30';
const D = '2026-10-16';
const sec = (hms: string) => Math.floor(Date.parse(`${D}T${hms}+05:30`) / 1000);

function candles() {   // Friday 16 Oct 09:15 -> 15:25, 5-minute (SIMULATED)
  const out = [];
  for (let t = sec('09:15:00'), i = 0; t <= sec('15:25:00'); t += 300, i += 1) {
    const c = 23000 + Math.sin(i / 6) * 40 + i * 0.6;
    out.push({time: t, open: +(c - 3).toFixed(2), high: +(c + 8).toFixed(2), low: +(c - 8).toFixed(2), close: +c.toFixed(2), volume: 0});
  }
  return out;
}
// falling swing lows and rising swing highs: the T-1029 rule drew nothing for these (a range)
const SWINGS = [
  {kind: 'swing_low', time: sec('10:00:00'), price: 22980}, {kind: 'swing_low', time: sec('13:00:00'), price: 22970},
  {kind: 'swing_high', time: sec('11:00:00'), price: 23040}, {kind: 'swing_high', time: sec('14:00:00'), price: 23060},
];

async function mock(page: Page, tick = true) {
  const json = (body: unknown, status = 200) => ({status, contentType: 'application/json', body: JSON.stringify(body)});
  await page.addInitScript(withTick => {
    const w = window as any;
    class FixtureEventSource extends EventTarget {
      url: string; readyState = 1; onmessage: ((e: MessageEvent) => void) | null = null; onerror = null; onopen: ((e: Event) => void) | null = null;
      constructor(url: string) {
        super(); this.url = String(url);
        queueMicrotask(() => {
          this.onopen?.(new Event('open'));
          if (withTick && this.url.includes('/zerodha/prices/stream')) {   // the server relays the Friday close, 2 s old
            this.onmessage?.({data: JSON.stringify({source: 'KITE_WEBSOCKET', ws: {connected: true},
              prices: [{symbol: 'NIFTY', exchange: 'NSE', ltp: 23146.15, ageSeconds: 2}]})} as MessageEvent);
          }
        });
      }
      close() { this.readyState = 2; }
    }
    Object.defineProperty(w, 'EventSource', {configurable: true, writable: true, value: FixtureEventSource});
  }, tick);
  await page.route('**/*', async route => {
    const u = new URL(route.request().url());
    if (u.origin === new URL(BASE_URL).origin && !u.pathname.startsWith('/mia-backend/') && !u.pathname.startsWith('/api/')) return route.continue();
    if (route.request().method() !== 'GET') return route.abort();
    return route.fulfill(json({detail: 'T-1051 fixture: not mocked'}, 503));
  });
  await page.route('**/mia-backend/tracker/api/tracker/personal/positions*', route => route.fulfill(json({items: []})));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/ideas*', route => route.fulfill(json({mode: 'LIVE', items: []})));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/events', route => route.fulfill({status: 200, contentType: 'text/event-stream', body: ': connected\n\n'}));
  await page.route('**/mia-backend/server/broker/kite/trade-journal*', route => route.fulfill(json({status: 'AVAILABLE', items: []})));
  await page.route('**/mia-backend/server/zerodha/candles/history*', route => {
    const symbol = new URL(route.request().url()).searchParams.get('symbol') || 'NIFTY';
    return route.fulfill(json({symbol, source: 'fixture', is_index: symbol.includes('NIFTY'), candles: candles(),
      levels: {pdh: 23080, pdl: 22900, pdc: 22997.35, orh: 23040, orl: 22960, swings: SWINGS}}));
  });
}

for (const [width, height] of [[1366, 768], [1673, 908]] as const) {
  test(`T-1051 closed market is not LIVE, trend lines draw in a range, notes are fully visible at ${width}px`, async ({page}) => {
    await page.setViewportSize({width, height});
    await page.clock.setFixedTime(new Date(SUNDAY));
    await mock(page);
    await page.goto('/chart');
    await page.getByTestId('live-chart-load').click();
    await expect(page.getByTestId('chart')).toBeVisible({timeout: 60_000});
    const last = page.getByTestId('live-chart-last-price');
    await expect(last).toContainText('23,146.15');
    await expect(last).not.toContainText('LIVE');
    await expect(last).toHaveAttribute('data-age', 'CLOSED');
    await expect(page.getByTestId('live-chart-last-price')).toHaveAttribute('data-age', 'CLOSED');
    // a range (falling lows, rising highs) now draws both lines, so no "No trend line" reason
    await expect(page.getByTestId('live-chart-level').first()).toBeVisible();
    await expect(page.getByTestId('live-chart-trend-reason')).toHaveCount(0);
    const below = page.getByTestId('live-chart-below');
    const box = await below.evaluate(el => ({scroll: el.scrollHeight, client: el.clientHeight, overflow: getComputedStyle(el).overflowY}));
    expect(box.overflow, 'no inner scroll strip under the chart').not.toBe('auto');
    expect(box.scroll, 'the notes are not cut off').toBeLessThanOrEqual(box.client + 1);
    const about = page.getByTestId('live-chart-about');
    await about.locator('summary').click();
    await expect(page.getByTestId('live-chart-disclaimer')).toBeVisible();   // the folded reference text is one click away
    const pageOverflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(pageOverflow).toBeLessThanOrEqual(0);
  });
}

test('T-1055 a replayed alert opens the chart at its moment with the REPLAY levels', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(SUNDAY));
  await mock(page, false);
  await page.goto(`/chart?symbol=NIFTY&kind=index&at=${encodeURIComponent(`${D}T11:45:00+05:30`)}&entry=23010&stop=22950&t1=23090&replay=TARGET_HIT`);
  await expect(page.getByTestId('chart')).toBeVisible({timeout: 60_000});
  await expect(page.getByText(/REPLAY · NIFTY target hit at .*16 Oct.*11:45 IST/)).toBeVisible();
  const levels = page.getByRole('list', {name: 'Levels drawn'});
  await expect(levels).toContainText('REPLAY ENTRY 23010');
  await expect(levels).toContainText('REPLAY STOP 22950');
  await expect(levels).toContainText('REPLAY T1 23090');
});

// T-1118 (owner 19 Oct: "even when trend is changed trend line stays there"): a rising support line was extended to the
// latest candle after price closed below it. Now it ends at the break and is marked broken (SIMULATED candles).
test('T-1118 a trend line ends where price closes through it', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(SUNDAY));
  await mock(page);
  await page.route('**/mia-backend/server/zerodha/candles/history*', route => {   // registered last: wins
    const out = [];
    for (let t = sec('09:15:00'), i = 0; t <= sec('15:25:00'); t += 300, i += 1) {
      // T-1122: a rising zig-zag (swing lows from the candles themselves) until 13:30, then a close far below the line
      const c = t < sec('13:30:00') ? 23000 + i * 1.5 + 12 * Math.sin(i / 1.6) : 22900;
      out.push({time: t, open: c - 1, high: c + 4, low: c - 4, close: c, volume: 0});
    }
    return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({symbol: 'NIFTY', source: 'fixture', is_index: true, candles: out,
      levels: {swings: [{kind: 'swing_low', time: sec('10:00:00'), price: 22980}, {kind: 'swing_low', time: sec('12:00:00'), price: 23000}]}})});
  });
  await page.goto('/chart');
  await page.getByTestId('live-chart-load').click();
  await expect(page.getByTestId('chart')).toBeVisible({timeout: 60_000});
  await expect(page.getByTestId('live-chart-frame')).toHaveAttribute('data-trend', /trend_support:broken/);   // the zig-zag also forms a resistance line
});
