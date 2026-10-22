import {expect, test, type Page} from './support/test';

const sizes = [[1366, 768], [1673, 908]] as const;
const embeddedDesk = `<!doctype html><html><head><style>
html,body{height:100%;margin:0;background:#10120f;color:#f0f2e9;font:14px sans-serif}
#first-lane-row{height:40px;display:flex;align-items:center;padding:0 12px;background:#171a16}
</style></head><body><div id="first-lane-row" data-testid="first-lane-row">Active · fixture lane</div></body></html>`;

async function mockFrame(page: Page) {
  await page.route('**/mia-backend/orchestrator/health', route => route.fulfill({status: 200, body: 'ok'}));
  await page.route('**/orchestrator-ui', route => route.fulfill({status: 200, contentType: 'text/html', body: embeddedDesk}));
}

test('T-650 frame fills the shell and Orchestrator help moves into the ? menu', async ({page}) => {
  await mockFrame(page);
  for (const [width, height] of sizes) {
    await page.setViewportSize({width, height});
    await page.goto('/orchestrator');
    const frame = page.frameLocator('iframe[title="Market Orchestrator dashboard"]');
    await expect(page.locator('iframe[title="Market Orchestrator dashboard"]')).toHaveAttribute('src', /\/orchestrator-ui$/);   // T-771
    const lane = frame.getByTestId('first-lane-row');
    await expect(lane).toBeVisible();
    await expect(page.getByText('About', {exact: true})).toHaveCount(0);
    await expect(page.getByTestId('orchestrator-frame-page').getByRole('link', {name: 'Open Orchestrator standalone'})).toBeVisible();

    const shell = await page.locator('[data-shell="app"] > header').boundingBox();
    const laneBox = await lane.boundingBox();
    const frameBox = await page.locator('iframe[title="Market Orchestrator dashboard"]').boundingBox();
    expect(shell && laneBox && frameBox).toBeTruthy();
    expect(laneBox!.y - (shell!.y + shell!.height)).toBeLessThanOrEqual(60);
    // T-1324: the standalone link has its own row above the frame (it used to cover the Desk's buttons); the frame
    // fills everything below that row.
    const linkBox = await page.getByTestId('orchestrator-frame-page').getByRole('link', {name: 'Open Orchestrator standalone'}).boundingBox();
    const linkRow = frameBox!.y - linkBox!.y;
    expect(linkRow).toBeLessThanOrEqual(40);
    expect(frameBox!.height).toBeGreaterThan(height - shell!.height - linkRow - 80);

    await page.getByRole('button', {name: 'Explain this information'}).click();
    await expect(page.getByText(/Where trade ideas are checked by the rules and you decide\./)).toBeVisible();
    await expect(page.getByRole('note').getByRole('link', {name: 'Open Orchestrator standalone'})).toBeVisible();
  }
});
