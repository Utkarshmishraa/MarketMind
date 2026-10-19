import {test, expect} from './support/test';

const json = (body: unknown, status = 200) => ({status, contentType: 'application/json', body: JSON.stringify(body)});
const indices = ['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY'].map(symbol => ({symbol, name: symbol,
  last: 100, change: 0, percent_change: 0, open: 100, high: 101, low: 99, previous_close: 100,
  timestamp: '2026-10-08T09:00:00+05:30'}));

test('T-1077 pre-open band uses short copy with details in info popups', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date('2026-10-08T09:05:00+05:30'));
  await page.route('**/mia-backend/**', route => route.fulfill(json({detail: 'fixture route not defined'}, 503)));
  await page.route('**/mia-backend/orchestrator/api/market/indices*', route => route.fulfill(json({
    source: 'KITE_LIVE', orchestrator: {status: 'VALID', observed_at: '2026-10-08T09:00:00+05:30'}, indices,
    vix: {current: 13, change: 0, percent_change: 0}, breadth: {advances: 0, declines: 0, ratio: 0},
  })));
  await page.route('**/mia-backend/athena/broker/kite/dashboard/indices*', route => route.fulfill(json({indices: []})));
  await page.route('**/mia-backend/athena/broker/kite/dashboard/members*', route => route.fulfill(json({status: 'AVAILABLE', members: []})));
  await page.route('**/mia-backend/athena/broker/kite/dashboard/quotes*', route => route.fulfill(json({quotes: []})));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/monitor*', route => route.fulfill(json({counts: {}, queue: {items: []}, alerts: [], active: [], closed_today: {}})));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/alerts/acks*', route => route.fulfill(json({acks: []})));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/risk-budget*', route => route.fulfill(json({})));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/risk-day*', route => route.fulfill(json({})));
  await page.route('**/mia-backend/athena/session/today*', route => route.fulfill(json({checks: []})));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/premarket-plan*', route => route.fulfill(json({
    calendar: {events_today: [], events_reason: 'Calendar has no events configured for this trading day.'},
    backdrop: {indices: {}},
  })));

  await page.goto('/dashboard?dash=v2');
  const preopen = page.getByRole('region', {name: 'Before you trade'});
  await expect(preopen).toBeVisible({timeout: 30_000});
  await expect(preopen).toContainText('Pre-open prices from about 09:08');
  await expect(preopen).toContainText('No events today');
  await expect(preopen).not.toContainText('config/event_calendar.yaml');
  await expect(preopen).not.toContainText('UNAVAILABLE · pre-open prices from about 09:08');

  await preopen.getByRole('button', {name: 'Events details'}).click();
  await expect(preopen.getByRole('note')).toContainText('Calendar has no events configured');
  await preopen.getByRole('button', {name: 'NIFTY 50 pre-open details'}).click();
  await expect(preopen.locator('#pre-info-gap-NIFTY')).toContainText('gap is shown after a current-day price arrives');
});
