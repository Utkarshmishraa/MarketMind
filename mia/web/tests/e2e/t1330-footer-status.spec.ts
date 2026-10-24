import {test, expect} from './support/test';
import {BOARD_AI_ON, BOARD_AT} from './support/ops-board-fixture';
import {SHELL_HEALTH_PATH, shellHealth} from '../../lib/shell-health';

test('T-1399 the Market panel details and System share degraded health even when all readiness checks pass', async ({page}) => {
  await page.clock.setFixedTime(new Date(BOARD_AT));
  const board = {...BOARD_AI_ON, header: {...BOARD_AI_ON.header,
    incidents_today: {...BOARD_AI_ON.header.incidents_today, count: 4}}};
  let reads = 0;
  await page.route('**/api/operations/board', route => {reads++; return route.fulfill({json: board});});
  // T-1697: the pill reads the web server's lean view of the same board (app/api/shell/health)
  await page.route(`**${SHELL_HEALTH_PATH}`, route => route.fulfill({json: shellHealth(board)}));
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
  // T-1394 port: the System overview header became the KPI strip. DEGRADED reads "Slow" on the Overall KPI (its drawer,
  // board-overall, names the slow part); the incident count is the "Incidents today" KPI (was board-incidents "4 today").
  await expect(page.locator('[data-kpi="overall"] .ui-kpi-value')).toHaveText('Slow', {timeout: 30_000});
  await expect(page.locator('[data-kpi="overall"]')).toHaveAttribute('data-state', 'act');
  await expect(page.getByTestId('system-card-jobs')).toHaveAttribute('data-health', 'WARN');
  await expect(page.locator('[data-kpi="incidents"] .ui-kpi-value')).toHaveText('4');
  await page.locator('[data-kpi="overall"]').click();
  await expect(page.locator('.ui-drawer[data-open="true"]').getByTestId('board-overall')).toContainText('Slow: ');
  await page.keyboard.press('Escape');
  await expect(pill).not.toContainText('all pass');
  expect(reads, 'System reads the full board once; the shell never reads it (T-1697: its lean view)').toBe(1);
  await pill.click();
  await expect(page).toHaveURL(/\/system$/);
});
