import {test, expect} from './support/test';
import {BOARD_AI_ON, BOARD_AT} from './support/ops-board-fixture';

for (const input of ['wheel', 'keyboard']) {
  test(`T-1384 Service health is reachable by ${input} at 1366x768`, async ({page}) => {
    await page.setViewportSize({width: 1366, height: 768});
    await page.clock.setFixedTime(new Date(BOARD_AT));
    await page.route('**/api/{broker,ideas,trades}/**', route => route.fulfill({json: {
      mode: 'SIMULATED', status: 'UNKNOWN', items: [], checks: [], jobs: [], settings: [],
    }}));
    await page.route('**/api/ideas/operations/board', route => route.fulfill({json: BOARD_AI_ON}));
    // T-3274: System › Jobs is one prepared read; its server jobs card holds the Research scans
    await page.route('**/api/ideas/view/system/jobs', route => route.fulfill({json: {schema: 'mm.system_view.v1', view: 'jobs', parts: {
      jobs: {status: 'AVAILABLE', reason: null, built_at: BOARD_AT, body: {jobs: [], alerts: []}},
      server_jobs: {status: 'AVAILABLE', reason: null, built_at: BOARD_AT, body: {jobs: []}}}}}));
    await page.route('**/api/ideas/health', route => route.fulfill({json: {
      platform: 'UP', orchestrator: 'UP', server: 'UP', insight: 'UP', tracker: 'UP', zerodha: 'UP',
    }}));
    await page.goto('/system?view=jobs');
    // T-1403: the research scans (with Service health) open from the Nightly jobs card of System › Health into the
    // drawer; its body is the scroll owner, reached by wheel or keyboard
    const card = page.locator('[data-card="jobs-other"]');   // T-2507: the scans open from the Other jobs card's foot
    await card.getByRole('button', {name: 'Research scans', exact: true}).click();
    const drawer = page.locator('.ui-drawer');
    const root = drawer.locator('.ui-drawer-body');
    const health = drawer.getByTestId('session-services');
    await expect(health).toBeVisible();
    // Start from the top after opening the scans. Only user input may bring the card into view.
    await root.evaluate(el => { el.scrollTop = 0; });
    // (the card may already show it on a tall card; the loop below then stops at once: reachable either way)
    await root.locator('button, summary, a[href]').first().focus();
    for (let step = 0; step < 12; step++) {
      const visible = await health.evaluate(el => {
        const r = el.getBoundingClientRect();
        return r.top >= 80 && r.bottom <= innerHeight - 35;
      });
      if (visible) break;
      if (input === 'wheel') {
        const box = (await root.boundingBox())!;
        await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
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
