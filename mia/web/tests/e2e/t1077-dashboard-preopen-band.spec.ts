import {test, expect} from './support/test';
import {ALL_CARDS_VIEWPORT, BRIEF_AT, PREMARKET_PLAN, expectInMore, mockBackends} from './support/dashboard-fixtures';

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
  await page.route('**/mia-backend/server/broker/kite/dashboard/indices*', route => route.fulfill(json({indices: []})));
  await page.route('**/mia-backend/server/broker/kite/dashboard/members*', route => route.fulfill(json({status: 'AVAILABLE', members: []})));
  await page.route('**/mia-backend/server/broker/kite/dashboard/quotes*', route => route.fulfill(json({quotes: []})));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/monitor*', route => route.fulfill(json({counts: {}, queue: {items: []}, alerts: [], active: [], closed_today: {}})));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/alerts/acks*', route => route.fulfill(json({acks: []})));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/risk-budget*', route => route.fulfill(json({})));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/risk-day*', route => route.fulfill(json({})));
  await page.route('**/mia-backend/server/session/today*', route => route.fulfill(json({checks: []})));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/premarket-plan*', route => route.fulfill(json({
    calendar: {events_today: [], events_reason: 'Calendar has no events configured for this trading day.'},
    backdrop: {indices: {}},
  })));

  await page.goto('/dashboard');
  // T-1394 port: the pre-open band is the "Before you trade" card; today's events sit in the "Levels to watch" card
  const preopen = page.locator('[data-card="pre"]');
  await expect(preopen).toBeVisible({timeout: 30_000});
  await expect(preopen.locator('.ui-card-title')).toHaveText('Before you trade');
  // T-1543: F&O order entry ends at the latest random close, 09:10, since 7 Sep 2026 (session_schedule.yaml)
  await expect(preopen).toContainText('Pre-open prices from about 09:10');
  await expect(preopen).not.toContainText('UNAVAILABLE · pre-open prices from about 09:10');
  await preopen.getByRole('button', {name: 'NIFTY 50 pre-open details'}).click();
  await expect(preopen.locator('#pre-info-gap-NIFTY')).toContainText('gap is shown after a current-day price arrives');
  // T-1765 (owner 24 Oct: "keep [heatmap] in center and other cards can be moved around to provide the space required"):
  // at 1366 Levels to watch is listed under More; its events line and info popup are checked where the card is drawn
  await expectInMore(page, ['plan']);
  await page.setViewportSize(ALL_CARDS_VIEWPORT);
  const levels = page.locator('[data-card="plan"]');
  await expect(levels).toContainText('No market events listed for today');
  await expect(levels).not.toContainText('config/event_calendar.yaml');

  await levels.getByRole('button', {name: 'Events details'}).click();
  await expect(levels.getByRole('note')).toContainText('Calendar has no events configured');
});

test('T-1077 Morning Brief uses trader copy for an empty calendar and keeps source details in the info popup', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(BRIEF_AT));
  const plan = {...PREMARKET_PLAN, morning_brief: {...PREMARKET_PLAN.morning_brief, events: {
    ...PREMARKET_PLAN.morning_brief.events, items: [], reason: 'no entries for today in config/event_calendar.yaml',
  }}};
  await mockBackends(page, undefined, plan, BRIEF_AT);
  await page.goto('/dashboard');
  const brief = page.getByTestId('morning-brief');
  const calendar = brief.getByRole('heading', {name: 'Today’s calendar'}).locator('xpath=..');
  await expect(calendar).toContainText('No market events listed for today');
  await expect(calendar).not.toContainText('config/event_calendar.yaml');
  await calendar.getByRole('button', {name: 'Calendar details'}).click();
  await expect(calendar.getByRole('note')).toContainText('config/event_calendar.yaml');
  await expect(calendar.getByRole('note')).toContainText('no entries for today');
});
