import {expect, test, type Page} from './support/test';

const sizes = [[1366, 768], [1673, 908]] as const;
const embeddedDesk = `<!doctype html><html><head><style>
html,body{height:100%;margin:0;background:#10120f;color:#f0f2e9;font:14px sans-serif}
#first-lane-row{height:40px;display:flex;align-items:center;padding:0 12px;background:#171a16}
</style></head><body><div id="first-lane-row" data-testid="first-lane-row">Active · fixture lane</div></body></html>`;

async function mockFrame(page: Page) {
  await page.route('**/mia-backend/orchestrator/health', route => route.fulfill({status: 200, body: 'ok'}));
  await page.route('http://127.0.0.1:8001/', route => route.fulfill({status: 200, contentType: 'text/html', body: embeddedDesk}));
}

test('T-650 frame fills the shell and Orchestrator help moves into the ? menu', async ({page}) => {
  await mockFrame(page);
  for (const [width, height] of sizes) {
    await page.setViewportSize({width, height});
    await page.goto('/orchestrator');
    const frame = page.frameLocator('iframe[title="Market Orchestrator dashboard"]');
    const lane = frame.getByTestId('first-lane-row');
    await expect(lane).toBeVisible();
    await expect(page.getByText('About', {exact: true})).toHaveCount(0);

    const shell = await page.locator('.topbar').boundingBox();
    const laneBox = await lane.boundingBox();
    const frameBox = await page.locator('iframe[title="Market Orchestrator dashboard"]').boundingBox();
    expect(shell && laneBox && frameBox).toBeTruthy();
    expect(laneBox!.y - (shell!.y + shell!.height)).toBeLessThanOrEqual(60);
    expect(frameBox!.height).toBeGreaterThan(height - shell!.height - 80);

    await page.getByRole('button', {name: 'Explain this information'}).click();
    await expect(page.getByText('Where trade ideas are checked by the rules and you decide.', {exact: true})).toBeVisible();
    await expect(page.getByRole('link', {name: 'Open Orchestrator standalone'})).toBeVisible();
  }
});
