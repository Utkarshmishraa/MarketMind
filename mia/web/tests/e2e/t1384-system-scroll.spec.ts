import {test, expect} from './support/test';
import {BOARD_AI_ON, BOARD_AT} from './support/ops-board-fixture';

for (const input of ['wheel', 'keyboard']) {
  test(`T-1384 Service health is reachable by ${input} at 1366x768`, async ({page}) => {
    await page.setViewportSize({width: 1366, height: 768});
    await page.clock.setFixedTime(new Date(BOARD_AT));
    await page.route('**/mia-backend/**', route => route.fulfill({json: {
      mode: 'SIMULATED', status: 'UNKNOWN', items: [], checks: [], jobs: [], settings: [],
    }}));
    await page.route('**/api/operations/board', route => route.fulfill({json: BOARD_AI_ON}));
    await page.route('**/orchestrator/health', route => route.fulfill({json: {
      platform: 'UP', orchestrator: 'UP', server: 'UP', insight: 'UP', tracker: 'UP', zerodha: 'UP',
    }}));
    await page.goto('/system');
    const root = page.locator('[data-system-page]');
    await root.getByText('Research scans', {exact: true}).click();
    const health = root.getByTestId('session-services');
    await expect(health).toBeVisible();
    // Start from the top after opening the scans. Only user input may bring the card into view.
    await root.evaluate(el => { el.scrollTop = 0; });
    await expect(health).not.toBeInViewport();
    await root.focus();
    for (let step = 0; step < 12; step++) {
      const visible = await health.evaluate(el => {
        const r = el.getBoundingClientRect();
        return r.top >= 80 && r.bottom <= innerHeight - 35;
      });
      if (visible) break;
      if (input === 'wheel') {
        await page.mouse.move(700, 650);   // T-1399: x 1300 is the right rail now; wheel over the page
        await page.mouse.wheel(0, 160);
      } else {
        await page.keyboard.press('ArrowDown');
        await page.keyboard.press('ArrowDown');
        await page.keyboard.press('ArrowDown');
        await page.keyboard.press('ArrowDown');
      }
    }
    await expect(health).toBeInViewport({ratio: 0.9});
    await expect(health).toContainText('Service health');
  });
}
