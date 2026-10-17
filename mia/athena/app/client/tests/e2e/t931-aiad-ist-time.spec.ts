import {expect, test} from '@playwright/test';

const AIAD_BASE = process.env.AIAD_WEB_BASE_URL || 'http://127.0.0.1:3110';

test('AIAD Market shows decision time as a readable IST stamp', async ({page}) => {
  await page.clock.setFixedTime(new Date('2026-10-08T10:00:00+05:30'));
  await page.route('**/api/aiad/market/status', route => route.fulfill({json: {
    reachable: true,
    mia_url: 'SIMULATED',
    decision: {
      decision: 'WAIT',
      instrument: 'NIFTY',
      mode: 'SIMULATED',
      created_at: '2026-10-07T05:10:00+00:00',
      data_quality: {level: 'NON_LIVE', reasons: ['SIMULATED fixture']},
      setup_state: 'none',
      regime: 'unknown',
      risk_status: 'unknown',
      data_confidence: 'unknown',
      reasons: ['SIMULATED fixture'],
    },
  }}));
  await page.route('**/api/aiad/market/analytics', route => route.fulfill({json: {
    overall: {n_closed: 0, wins: 0, losses: 0, win_rate: null, win_rate_ci95: null, expectancy_points: null,
      avg_win_points: null, avg_loss_points: null, profit_factor: null, max_drawdown_points: null,
      longest_losing_streak: 0, total_points: null, avg_r: null, r_trades: 0,
      reliability: {label: 'insufficient', note: 'SIMULATED fixture'}},
    breakdowns: {}, excluded: {}, warnings: [], records_pulled: 0, records_unreadable: 0, note: 'SIMULATED fixture',
  }}));

  await page.goto(`${AIAD_BASE}/?tab=market`, {waitUntil: 'domcontentloaded'});
  await expect(page.getByText('7 Oct 2026, 10:40 IST', {exact: true})).toBeVisible();
  await expect(page.getByText('2026-10-07T05:10:00+00:00', {exact: true})).toHaveCount(0);
});
