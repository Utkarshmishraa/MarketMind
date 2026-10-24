import {test, expect} from './support/test';
import {type DeskFixture, openNew, readyNew, startDeskFixture} from './support/react-desk';

let fx: DeskFixture;
test.beforeAll(async () => { fx = await startDeskFixture(); });
test.afterAll(async () => { await fx.close(); });
test.use({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});

test('desk NIFTY drawer explains a failed context read in plain words', async ({page}) => {
  await openNew(page, fx, {override: u => u.pathname.endsWith('/nifty-context')
    ? {__fulfill: {status: 503, contentType: 'application/json', body: JSON.stringify({detail: 'T-409 internal route error'})}}
    : undefined});
  await readyNew(page);
  await page.locator('[data-testid="react-desk"] [data-kpi="nifty"]').click();
  const card = page.locator('.ui-drawer[data-open="true"] [data-testid="nifty-context"]');
  await expect(card).toBeVisible();
  await expect(card).toContainText('NIFTY context is unavailable right now');
  await expect(card).toContainText('The latest NIFTY context could not be loaded. Nothing is inferred.');
  await expect(card).not.toContainText(/GET \/api\/orchestrator\/nifty-context|HTTP 503|T-409/);
});
