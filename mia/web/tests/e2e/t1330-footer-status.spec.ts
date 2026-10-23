import {test, expect} from './support/test';
import {BOARD_AI_ON, BOARD_AT} from './support/ops-board-fixture';

test('T-1399 the Market panel details and System share degraded health even when all readiness checks pass', async ({page}) => {
  await page.clock.setFixedTime(new Date(BOARD_AT));
  const board = {...BOARD_AI_ON, header: {...BOARD_AI_ON.header,
    incidents_today: {...BOARD_AI_ON.header.incidents_today, count: 4}}};
  let reads = 0;
  await page.route('**/api/operations/board', route => {reads++; return route.fulfill({json: board});});
  await page.route('**/session/today', route => route.fulfill({json: {
    checks: Array.from({length: 5}, (_, i) => ({name: `SIMULATED check ${i}`, status: 'PASS'})),
  }}));
  await page.goto('/system');
  // T-1399: the footer's System pill moved into the Market panel's top line (always visible). It is one fixed width
  // (OK or one mark, next to the session countdown); its full words are its data-short, title and aria-label.
  const pill = page.getByTestId('market-panel').locator('[data-chip="system"]');
  await expect(pill).toHaveAttribute('data-tone', 'act');
  await expect(pill).toHaveAttribute('title', /System DEGRADED · 4 incidents today/);
  await expect(pill).toHaveText('!');
  await expect(pill).toHaveAttribute('data-short', 'System DEGRADED');
  await expect(pill).toHaveAccessibleName(/System DEGRADED/);
  await expect(page.getByTestId('board-overall')).toContainText('DEGRADED');
  await expect(page.getByTestId('system-card-jobs')).toHaveAttribute('data-health', 'WARN');
  await expect(page.getByTestId('board-incidents')).toContainText('4 today');
  await expect(pill).not.toContainText('all pass');
  expect(reads, 'shell and System reuse one React Query cache read').toBe(1);
  await pill.click();
  await expect(page).toHaveURL(/\/system$/);
});
