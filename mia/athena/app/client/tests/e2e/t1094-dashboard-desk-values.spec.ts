import {test, expect} from './support/test';

const json = (body: unknown, status = 200) => ({status, contentType: 'application/json', body: JSON.stringify(body)});

test('T-1094 desk P&L values always show a sign and use result tones', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date('2026-10-08T11:41:58+05:30'));
  let amounts = {realised: 1234, open: -50, risk: 0};

  await page.route('**/mia-backend/**', route => route.fulfill(json({detail: 'fixture route not defined'}, 503)));
  await page.route('**/mia-backend/orchestrator/api/market/indices*', route => route.fulfill(json({
    source: 'KITE_LIVE', orchestrator: {status: 'VALID', observed_at: '2026-10-08T11:41:58+05:30'}, indices: [],
    vix: {current: 13, change: 0, percent_change: 0}, breadth: {advances: 0, declines: 0, ratio: 0},
  })));
  await page.route('**/mia-backend/athena/broker/kite/dashboard/indices*', route => route.fulfill(json({indices: []})));
  await page.route('**/mia-backend/athena/broker/kite/dashboard/members*', route => route.fulfill(json({status: 'AVAILABLE', members: []})));
  await page.route('**/mia-backend/athena/broker/kite/dashboard/quotes*', route => route.fulfill(json({quotes: []})));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/monitor*', route => route.fulfill(json({
    counts: {queue: 0, active: 0, waiting: 0}, queue: {items: []}, alerts: [], active: [],
    closed_today: {day: {trades: 1, unrealised: amounts.open, open_legs: 1}, items: [
      {id: 'fixture', net_today: amounts.realised, net_today_basis: 'gross − charges'},
    ]},
  })));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/alerts/acks*', route => route.fulfill(json({acks: []})));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/risk-budget*', route => route.fulfill(json({})));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/risk-day*', route => route.fulfill(json({open_risk: amounts.risk})));
  await page.route('**/mia-backend/athena/session/today*', route => route.fulfill(json({checks: []})));

  await page.goto('/dashboard?dash=v2');
  const desk = page.getByRole('region', {name: 'From the desk'});
  await expect(desk).toBeVisible({timeout: 30_000});
  const realised = page.getByTestId('your-day-tiles').locator('b').nth(0);
  const open = page.getByTestId('your-day-tiles').locator('b').nth(1);
  const risk = page.getByTestId('open-risk');
  await expect(realised).toHaveText('+₹1,234.00');
  await expect(realised).toHaveAttribute('data-dir', 'up');
  await expect(open).toHaveText('−₹50.00');
  await expect(open).toHaveAttribute('data-dir', 'down');
  await expect(risk).toContainText(/(^|[^+])₹0\.00/);   // T-1129: zero has no sign
  await expect(risk).not.toContainText('+₹0.00');
  await expect(risk).toHaveAttribute('data-dir', 'flat');

  amounts = {realised: -12, open: 0, risk: 42};
  await page.reload();
  await expect(realised).toHaveText('−₹12.00');
  await expect(realised).toHaveAttribute('data-dir', 'down');
  await expect(open).toHaveText('₹0.00');   // T-1129: zero has no sign
  await expect(open).toHaveAttribute('data-dir', 'flat');
  await expect(risk).toContainText('+₹42.00');
  await expect(risk).toHaveAttribute('data-dir', 'up');
});
