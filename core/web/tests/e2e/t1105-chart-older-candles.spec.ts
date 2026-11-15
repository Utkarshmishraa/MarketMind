import {test, expect, type Page} from './support/test';
import {BASE_URL} from './support/env';

// T-1105 (owner 19 Oct 09:38: "charts are just loading one candle and not showing anything on scroll, check its
// critical"): after the open the 1D chart holds only today's few candles and dragging back never loaded older ones:
// loadOlder passed a number where fetch needs an AbortSignal ("Could not load older candles: ... 'AbortSignal'").
// SIMULATED candles; every other request fails closed.
const NOW = '2026-10-19T09:40:00+05:30';
const sec = (d: string, hms: string) => Math.floor(Date.parse(`${d}T${hms}+05:30`) / 1000);
function bars(d: string, from: string, to: string) {
  const out = [];
  for (let t = sec(d, from), i = 0; t <= sec(d, to); t += 300, i += 1) {
    const c = 23100 + Math.sin(i / 5) * 30;
    out.push({time: t, open: +(c - 2).toFixed(2), high: +(c + 6).toFixed(2), low: +(c - 6).toFixed(2), close: +c.toFixed(2), volume: 0});
  }
  return out;
}

async function mock(page: Page, older: string[]) {
  const json = (body: unknown, status = 200) => ({status, contentType: 'application/json', body: JSON.stringify(body)});
  await page.route('**/*', async route => {
    const u = new URL(route.request().url());
    if (u.origin === new URL(BASE_URL).origin && !u.pathname.startsWith('/api/')) return route.continue();
    if (route.request().method() !== 'GET') return route.abort();
    // T-3272: the first view is the one chart view read; the drag back reads one older page of candles/history
    if (/\/zerodha\/chart\/view(\/mine)?$/.test(u.pathname)) {
      return route.fulfill(json({chart: {symbol: 'NIFTY 50', source: 'fixture', is_index: true, candles: bars('2026-10-19', '09:15:00', '09:35:00'), has_more: true},
        underlying: null, alerts: {status: 'AVAILABLE', reason: '', items: []}, journal: null, oi: null}));
    }
    if (u.pathname.endsWith('/zerodha/candles/history')) {
      if (u.searchParams.get('before')) { older.push(u.searchParams.get('before')!); return route.fulfill(json({symbol: 'NIFTY 50', source: 'fixture', is_index: true, candles: bars('2026-10-16', '09:15:00', '15:25:00'), has_more: true})); }
      return route.fulfill(json({symbol: 'NIFTY 50', source: 'fixture', is_index: true, candles: bars('2026-10-19', '09:15:00', '09:35:00'), has_more: true}));
    }
    return route.fulfill(json({detail: 'T-1105 fixture: not mocked'}, 503));
  });
}

test('T-1105 dragging the chart back loads the older candles', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(NOW));
  const older: string[] = [];
  await mock(page, older);
  await page.goto('/charts');
  const frame = page.getByTestId('live-chart-frame');
  await expect(frame).toBeVisible();
  const box = (await frame.boundingBox())!;
  for (let i = 0; i < 3 && !older.length; i += 1) {   // drag right = look back in time
    await page.mouse.move(box.x + box.width * 0.3, box.y + box.height * 0.4);
    await page.mouse.down();
    await page.mouse.move(box.x + box.width * 0.9, box.y + box.height * 0.4, {steps: 12});
    await page.mouse.up();
    await expect.poll(() => older.length, {timeout: 3000}).toBeGreaterThanOrEqual(0);
  }
  await expect.poll(() => older.length, {message: 'an older page was requested'}).toBeGreaterThan(0);
});
