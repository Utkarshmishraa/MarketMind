import {expect, test} from './support/test';
import {openAlerts} from './support/shell-fixtures';
import {mockConfigContext} from './support/config-context';
import {BASE_URL} from './support/env';

const FIXED_NOW = new Date('2026-10-19T10:35:00+05:30');
const MONITOR = {
  alerts: [{event_id: 'SIM-STOP-1', alert_key: 'SIM-STOP-1', event_type: 'STOP_HIT', position_id: 'P-SIM-1',
    category: 'PERSONAL_TRADE', tradingsymbol: 'NIFTY26OCT23100CE', name: 'NIFTY 23100 CE',
    event_at: '2026-10-19T10:34:55+05:30'}],
  active: [{position_id: 'P-SIM-1', key: 'P-SIM-1', tradingsymbol: 'NIFTY26OCT23100CE', name: 'NIFTY 23100 CE',
    side: 'BUY', avg_price: 60, stop: 18.35, current_stop: 47.15, trailing_stop: 47.15,
    alerts: [{type: 'STOP_TRAILED', at: '2026-10-19T10:30:04+05:30',
      detail: {previous_stop: 18.35, new_stop: 47.15}}]}],
  queue: {items: []},
};
const json = (body: unknown, status = 200) => ({status, contentType: 'application/json', body: JSON.stringify(body)});

test('T-1115 a STOP_HIT after a trail names the trailing stop and shows its history', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(FIXED_NOW);
  const appOrigin = new URL(BASE_URL).origin;
  await page.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url());
    if (request.method() !== 'GET' && request.method() !== 'HEAD' && request.method() !== 'OPTIONS') return route.abort();
    if (url.origin === appOrigin && !url.pathname.startsWith('/api/') && !url.pathname.startsWith('/mia-backend/')) return route.continue();
    return route.fulfill(json({detail: 'T-1115 mocked response'}, 503));
  });
  await page.route('**/api/orchestrator/monitor**', route => route.fulfill(json((route.request().url().includes('view=alerts') ? {...MONITOR, view: 'alerts'} : MONITOR))));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/monitor**', route => route.fulfill(json((route.request().url().includes('view=alerts') ? {...MONITOR, view: 'alerts'} : MONITOR))));
  await page.route('**/api/orchestrator/alerts/acks**', route => route.fulfill(json({acks: []})));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/alerts/acks**', route => route.fulfill(json({acks: []})));
  await page.route('**/api/orchestrator/desk/day-policy**', route => route.fulfill(json({})));
  await mockConfigContext(page, {body: {}});   // T-1208: no config (the old shell context body carried none)
  await page.route('**/api/news**', route => route.fulfill(json({items: [], total: 0, page: {nextOffset: 0, hasMore: false}})));

  await page.goto('/ai/news');
  await openAlerts(page);   // T-2116: the alerts rail is closed on load; the header's alert icon opens it
  // T-1399: the alert is an item in the one Alert box (the CRITICAL banner is retired)
  const visible = page.getByTestId('alert-box').locator('[data-alert="SIM-STOP-1"]');
  await expect(visible).toBeVisible({timeout: 20000});
  await expect(visible).toContainText('Trailing stop reached: your plan says exit');
  await expect(visible).toContainText('Trail history: 18.35 → 47.15 at 10:30');
  await expect(visible).not.toContainText('Stop level reached: your plan says exit');
  // the trader reads the whole line: the trail history is not cut off in the rail
  const cut = await visible.evaluate(el => [...el.querySelectorAll<HTMLElement>('*')].some(n => n.scrollHeight > n.clientHeight + 1 && getComputedStyle(n).overflow === 'hidden'));
  expect(cut, 'the trailing-stop line is shown in full').toBe(false);
});
