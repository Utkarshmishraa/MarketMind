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
  await page.route('**/mia-backend/server/broker/kite/dashboard/indices*', route => route.fulfill(json({indices: []})));
  await page.route('**/mia-backend/server/broker/kite/dashboard/members*', route => route.fulfill(json({status: 'AVAILABLE', members: []})));
  await page.route('**/mia-backend/server/broker/kite/dashboard/quotes*', route => route.fulfill(json({quotes: []})));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/monitor*', route => route.fulfill(json({
    counts: {queue: 0, active: 0, waiting: 0}, queue: {items: []}, alerts: [], active: [],
    // T-2113: My day, net = the Tracker's day net (closed + open - charges paid today), here realised + open
    closed_today: {day: {trades: 1, unrealised: amounts.open, open_legs: 1, day_net: {value: amounts.realised + amounts.open,
      realised: amounts.realised, unrealised: amounts.open, charges: 0, legs: 2, open_legs: 1, state: 'LIVE', stale: false,
      as_of: '2026-10-08T11:41:58+05:30', label: 'live'}}, items: [
      {id: 'fixture', net_today: amounts.realised, net_today_basis: 'gross − charges'},
    ]},
  })));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/alerts/acks*', route => route.fulfill(json({acks: []})));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/risk-budget*', route => route.fulfill(json({})));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/risk-day*', route => route.fulfill(json({open_risk: amounts.risk})));
  await page.route('**/mia-backend/server/session/today*', route => route.fulfill(json({checks: []})));

  await page.goto('/dashboard');
  // T-1394 port: the desk money moved. Realised net -> the KPI "My day, net" (whole rupees, sign, result colour state);
  // the open trades' gross -> that KPI's drawer; open risk -> the Market & status panel (one place, never a P&L figure).
  const realised = page.locator('[data-kpi="day"]');
  const value = realised.locator('.ui-kpi-value');
  const risk = page.getByTestId('market-open-risk');
  const openLine = () => page.locator('.ui-drawer[data-open="true"]').getByTestId('dashboard-pnl-contract').locator('p').first();
  await expect(value).toHaveText('+₹1,184', {timeout: 30_000});
  await expect(realised.locator('.ui-kpi-change')).toHaveAttribute('data-tone', 'ok');   // money in your favour
  await realised.click();
  await expect(openLine()).toHaveText('Open trades (gross, before exit charges): −₹50.00');
  await page.keyboard.press('Escape');
  await expect(risk).toContainText(/(^|[^+])₹0(\D|$)/);   // T-1129: zero has no sign
  await expect(risk).not.toContainText('+₹0');
  await expect(risk).not.toHaveAttribute('data-tone', 'crit');

  amounts = {realised: -12, open: 0, risk: 42};
  await page.reload();
  await expect(value).toHaveText('−₹12', {timeout: 30_000});
  await expect(realised.locator('.ui-kpi-change')).toHaveAttribute('data-tone', 'crit');
  await realised.click();
  await expect(openLine()).toHaveText('Open trades (gross, before exit charges): ₹0.00');   // T-1129: zero has no sign
  await page.keyboard.press('Escape');
  await expect(risk).toContainText('₹42');
  await expect(risk).not.toContainText('+₹42');   // a risk is an amount at stake, not a gain
  await expect(risk).toHaveAttribute('data-tone', 'crit');
});
