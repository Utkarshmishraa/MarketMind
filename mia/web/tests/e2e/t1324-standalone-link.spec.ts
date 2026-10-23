// T-1324: SIMULATED Desk header, fixed clock. The shell must leave the frame's controls clickable.
import {expect, test} from './support/test';

const DESK = `<!doctype html><html><head><style>
  * {box-sizing:border-box} body {margin:0;background:#151b24;color:#f1f3f5;font:14px Arial}
  header {height:48px;display:flex;align-items:center;justify-content:space-between;padding:0 12px;border-bottom:1px solid #667080}
  button {font:inherit;padding:5px 9px;margin-left:6px} main {padding:12px}
</style></head><body><header><b>SIMULATED Desk</b><div>
  <button onclick="this.textContent='Refreshed'">Refresh now</button>
  <button onclick="this.setAttribute('aria-pressed','true')" aria-pressed="false">Live</button>
  <button>TEST</button><button aria-label="Desk help">?</button>
</div></header><main>Fixture data only · no live market connection</main></body></html>`;

for (const [width, height] of [[1366, 768], [1920, 1080]]) {
  test(`Desk Refresh and Live stay clickable through the shell at ${width}`, async ({page}) => {
    await page.setViewportSize({width, height});
    await page.clock.setFixedTime(new Date('2026-10-22T06:00:00Z'));
    await page.route('**/orchestrator-ui', route => route.fulfill({contentType: 'text/html', body: DESK}));
    await page.route('**/mia-backend/orchestrator/health', route => route.fulfill({json: {ok: true}}));
    await page.goto('/orchestrator');
    const frame = page.frameLocator('iframe[title="Market Orchestrator dashboard"]');
    await frame.getByRole('button', {name: 'Refresh now', exact: true}).click();
    await expect(frame.getByRole('button', {name: 'Refreshed', exact: true})).toBeVisible();
    await frame.getByRole('button', {name: 'Live', exact: true}).click();
    await expect(frame.getByRole('button', {name: 'Live', exact: true})).toHaveAttribute('aria-pressed', 'true');
    // T-1401 / T-1394 (owner 23 Oct: "no standalone application opening"): the "Open Orchestrator standalone" link and
    // its row were retired with the stand-alone Desk. Replaced by: no such link, and the frame starts right under the
    // header, so nothing of the shell covers the Desk's own controls (the clicks above prove they work).
    await expect(page.getByRole('link', {name: 'Open Orchestrator standalone', exact: true})).toHaveCount(0);
    const header = await page.getByTestId('shell-header').boundingBox();
    const iframe = await page.locator('iframe').boundingBox();
    expect(header).not.toBeNull();
    expect(iframe).not.toBeNull();
    expect(iframe!.y, 'the Desk frame starts below the shell header').toBeGreaterThanOrEqual(header!.y + header!.height - 1);
  });

  // T-1394: the link row is gone; the baseline shows the Desk frame directly under the header (re-taken, layout change T-1394)
  test(`@visual Desk shell frames the Desk under the header at ${width}`, async ({page}) => {
    await page.setViewportSize({width, height});
    await page.clock.setFixedTime(new Date('2026-10-22T06:00:00Z'));
    await page.route('**/orchestrator-ui', route => route.fulfill({contentType: 'text/html', body: DESK}));
    await page.route('**/mia-backend/orchestrator/health', route => route.fulfill({json: {ok: true}}));
    await page.goto('/orchestrator');
    await expect(page.frameLocator('iframe').getByText('SIMULATED Desk')).toBeVisible();
    await expect(page.getByTestId('orchestrator-frame-page')).toHaveScreenshot(`t1324-desk-shell-${width}.png`);
  });
}
