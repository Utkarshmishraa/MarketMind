import {test, expect} from './support/test';
import {ALL_CARDS_VIEWPORT, AT, MONITOR, PREMARKET_PLAN, expectInMore, mockBackends} from './support/dashboard-fixtures';

// T-1536 (dataviz review 23 Oct, section 4): the Dashboard visuals finished. SIMULATED backends, fixed clock.
// FUNCTIONAL: each index day line ends in a dot with its value (the last five-minute close, not the live price, which
// lives once in the Market panel); the range bar's marks have a key (low · prev close · open · now · high); the heatmap
// has a one-line diverging colour key with a symmetric cap (−2 % … 0 … +2 %); the breadth segments have a 2 px gap;
// the Evening recap and the NIFTY plan show IST HH:MM, never a raw ISO stamp.
// UX: the trader reads where NIFTY is now off the line itself: the value sits level with the end dot.
// Fails on the old page: no end value, no range key, no heat key, no breadth gap, "as of 2026-10-08T11:41:00.5+05:30".
const PLAN = {...PREMARKET_PLAN, evening_recap: {visible: true, session: '2026-10-08', ideas: 3, hits: 1, stops: 1, total_r: 0.4,
  biggest_mover: {symbol: 'RELIANCE', r: 1.2, source: 'Orchestrator session outcomes', as_of: '2026-10-08T11:30:12.082928+05:30'},
  source: 'Orchestrator session outcomes', as_of: '2026-10-08T11:41:00.5+05:30', reasons: {}},
  session_plan: {source: 'Orchestrator inbox (INDEX_PLAN by event id)', as_of: '2026-10-08T09:09:00+05:30', history: [], today: null,
    status: 'UNAVAILABLE', reason: 'no NIFTY plan recorded today (fixture)',
    bias: {value: 'TREND_UP', source: 'Orchestrator regime snapshot', as_of: '2026-10-08T10:55:00.123+05:30', stale: false}}};
const ISO = /\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/;

async function open(page: import('@playwright/test').Page, plan: typeof PREMARKET_PLAN) {
  await page.setViewportSize({width: 1920, height: 1080});
  await page.clock.setFixedTime(new Date(AT));
  await mockBackends(page, MONITOR, plan);
  await page.goto('/dashboard');
  await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 40_000});
}

test('T-1536 dashboard visuals: end value on the day lines, range and heat keys, breadth gap', async ({page}) => {
  await open(page, PREMARKET_PLAN);

  const n50 = page.locator('[data-card="n50"]');
  const end = n50.getByTestId('idx-spark-end');
  await expect(end).toHaveText(/^25,1\d\d\.\d$/);   // the fixture line's last close (25,179.x), not the live 25,184.3
  await expect(end).not.toHaveText('25,184.3');
  const dot = await n50.locator('[data-testid="idx-day-line"] i').boundingBox();
  const label = await end.boundingBox();
  expect(dot && label, 'end dot and value drawn').toBeTruthy();
  expect(Math.abs((dot!.y + dot!.height / 2) - (label!.y + label!.height / 2)), 'value level with the end dot').toBeLessThanOrEqual(8);
  expect(label!.x, 'value to the right of the line end').toBeGreaterThan(dot!.x);
  const key = n50.getByTestId('index-range-key');
  for (const word of ['low', 'prev close', 'open', 'now', 'high']) await expect(key).toContainText(word);

  const heatKey = page.getByTestId('heat-key');
  await expect(heatKey).toContainText('−2 %');
  await expect(heatKey).toContainText('+2 %');
  await expect(heatKey).toContainText('full colour at ±2 % or more');
  await expect(heatKey.locator('i')).toHaveCount(6);

  // T-1765 (owner 24 Oct: "keep [heatmap] in center and other cards can be moved around to provide the space required"):
  // at 1920 NIFTY BANK and Breadth are listed under More; their day line end and bar gap are checked where they are drawn
  await expectInMore(page, ['bank', 'breadth']);
  await page.setViewportSize(ALL_CARDS_VIEWPORT);
  await expect(page.locator('[data-card="bank"]').getByTestId('idx-spark-end')).toHaveText(/^56,\d{3}\.\d$/);
  expect(await page.getByTestId('breadth-bar').evaluate(el => getComputedStyle(el).columnGap)).toBe('2px');
});

test('T-1536 the Evening recap and the NIFTY plan show IST HH:MM, never a raw ISO stamp', async ({page}) => {
  await open(page, PLAN as typeof PREMARKET_PLAN);
  const recap = page.getByTestId('evening-recap');
  await expect(recap).toContainText('as of 11:41 IST');
  await expect(recap).toContainText('as of 11:30 IST');
  await expect(page.getByTestId('nifty-plan')).toContainText('Orchestrator regime snapshot · as of 10:55 IST');
  const text = await page.evaluate(() => document.body.innerText);
  expect(text, 'no raw ISO stamp anywhere on the page').not.toMatch(ISO);
});
