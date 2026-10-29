// T-1944 / T-1218 (lead decision 26 Oct): before the open the market bias is shown once, in the Morning brief; the NIFTY
// plan card keeps its NIFTY levels and links to the brief. Live 29 Oct: both cards showed the same Bias line with the
// internal name "Orchestrator regime snapshot". Mocked SIMULATED data, fixed clock.
import {test, expect} from './support/test';
import {BASE_URL} from './support/env';
import {BRIEF_AT, PREMARKET_PLAN, mockBackends} from './support/dashboard-fixtures';

test.use({channel: process.platform === 'win32' ? 'msedge' : undefined});

const bias = {value: 'TREND_UP', source: 'Orchestrator regime snapshot', as_of: BRIEF_AT, stale: false};
const PLAN = {...PREMARKET_PLAN, morning_brief: {...PREMARKET_PLAN.morning_brief, bias},
  session_plan: {bias, today: null, history: [], reason: 'no NIFTY plan recorded today yet'}};

for (const size of [{width: 1366, height: 768}, {width: 384, height: 800}]) {
  test(`T-1944 pre-open: one bias, in the Morning brief, at ${size.width}x${size.height}`, async ({page}) => {
    await page.setViewportSize(size);
    await page.clock.setFixedTime(new Date('2026-10-08T09:05:00+05:30'));
    await mockBackends(page, undefined, PLAN as typeof PREMARKET_PLAN, BRIEF_AT);
    await page.goto(`${BASE_URL}/dashboard`);
    const brief = page.getByTestId('morning-brief');
    await expect(brief.getByTestId('brief-bias')).toHaveText('Trend up');
    const card = page.locator('[data-card="niftyplan"]');
    await expect(card).toBeVisible();
    await expect(card.getByTestId('nifty-plan-bias')).toHaveCount(0);
    await expect(page.locator('main')).not.toContainText('Orchestrator');
    await card.getByTestId('nifty-plan-brief-link').getByRole('button', {name: 'Morning brief'}).click();
    await expect(page.locator('[data-card="brief"]')).toBeInViewport();
  });
}
