import {test, expect, type Page} from './support/test';
import {CONFIG_CONTEXT_PATH, SHELL_MACHINE_PATH} from './support/config-context';

const now = new Date('2026-10-19T10:05:00+05:30');
const at = now.toISOString();
const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});

async function mockTrades(page: Page, state: 'unavailable' | 'match' | 'alerts-error') {
  await page.route('**/*', async route => {
    if (route.request().method() !== 'GET' && route.request().method() !== 'HEAD' && route.request().method() !== 'OPTIONS') return route.abort();
    const url = new URL(route.request().url());
    if (!url.pathname.startsWith('/mia-backend/') && !url.pathname.startsWith('/api/')) return route.continue();
    if (url.pathname.endsWith('/broker/kite/positions')) return route.fulfill(json(state === 'match' ? {net: []} : {status: 'UNAVAILABLE'}));
    if (url.pathname.endsWith('/monitor') && url.searchParams.get('view') === 'alerts' && state === 'alerts-error') return route.fulfill({status: 503, contentType: 'application/json', body: JSON.stringify({detail: 'fixture alerts read failed'})});
    if (url.pathname.endsWith('/personal/positions')) return route.fulfill(json({as_of: at, source: 'SIMULATED', items: [],
      sync: {last_sync_status: 'OK', last_sync_at: at, last_ok_sync_at: at},
      day: {date: '2026-10-19', realised: 0, total: 0, trades: 0, open_legs: 0}}));
    if (url.pathname.endsWith('/personal/trades')) return route.fulfill(json({as_of: at, items: []}));
    if (url.pathname.endsWith('/personal/prices')) return route.fulfill(json({as_of: at, items: []}));
    if (url.pathname.endsWith('/risk-day')) return route.fulfill(json({status: 'AVAILABLE', budget: {daily_limit: 300}, legs: []}));
    if (url.pathname.endsWith('/risk-budget')) return route.fulfill(json({one_r: 100, equity: 5000, confirmed: true}));
    if (url.pathname.endsWith('/session/mode')) return route.fulfill(json({mode: 'LIVE', session: 'ACTIVE', calendar_verified: true, trading_day: true}));
    if (url.pathname.endsWith(CONFIG_CONTEXT_PATH)) return route.fulfill(json({}));   // T-1208: no config, as the old shell context body
    if (url.pathname === SHELL_MACHINE_PATH) return route.fulfill(json({readOnly: true}));
    return route.fulfill(json({items: [], settings: []}));
  });
}

test('T-1863 Trades explains a failed alerts read without its status code', async ({page}) => {
  await page.setViewportSize({width: 390, height: 844});
  await page.clock.setFixedTime(now);
  await mockTrades(page, 'alerts-error');
  await page.goto('/personal-trades');

  const alert = page.getByRole('alert').filter({hasText: 'Alerts on your trades:'});
  await expect(alert).toContainText('not available');
  await expect(alert).not.toContainText('UNAVAILABLE');
});

for (const state of ['unavailable', 'match'] as const) {
  test(`T-1093 Trades has no legacy link and tones Reconcile ${state}`, async ({page}) => {
    await page.setViewportSize({width: 390, height: 844});
    await page.clock.setFixedTime(now);
    await mockTrades(page, state);
    await page.goto('/personal-trades');

    await expect(page.getByRole('link', {name: 'Current page'})).toHaveCount(0);
    const reconcile = page.getByTestId('reconcile-state');
    await expect(reconcile).toBeVisible();
    await expect(reconcile).toHaveAttribute('data-tone', state === 'match' ? 'ok' : 'act');
    const title = await reconcile.getAttribute('title');
    expect(title).toBeTruthy();
    expect(title).not.toMatch(/[\r\n]/);
    await expect(reconcile).toContainText(state === 'match' ? 'match' : 'not available');
  });
}
