import {test, expect} from './support/test';
import {mockConfigContext} from './support/config-context';

// T-864: /orchestrator showed a black content area. Root cause: the Desk frame was loading="lazy", so a browser that
// treated the tab as not visible left it at about:blank. The frame is the page's main content and now loads at once.
test('T-864 the Desk frame is not lazy and loads the Desk', async ({page}) => {
  await mockConfigContext(page, {body: {}});   // T-1208: no config (the old shell context body carried none)
  await page.route('**/orchestrator-ui*', route => route.fulfill({status: 200, contentType: 'text/html',
    body: '<!doctype html><html><head><meta charset="utf-8"></head><body><main id="desk-fixture">Desk fixture</main></body></html>'}));
  await page.goto('/orchestrator', {waitUntil: 'domcontentloaded'});
  const frame = page.locator('iframe[title="Market Orchestrator dashboard"]');
  await expect(frame).toBeAttached({timeout: 20_000});
  expect(await frame.getAttribute('loading'), 'the main content frame is never lazy').not.toBe('lazy');
  await expect(page.frameLocator('iframe[title="Market Orchestrator dashboard"]').locator('#desk-fixture')).toHaveText('Desk fixture');
});
