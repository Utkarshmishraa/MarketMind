import {test, expect, type Page} from './support/test';
import {type DeskFixture, noFramedDeskPaths, openNew, readyNew, startDeskFixture} from './support/react-desk';

// T-1645: the React Desk's list column can be widened like the old Desk's (T-1348 desk-v2.js .dv-listgrip): drag the
// handle on its right edge, arrow keys step 20 px, double-click resets to the layout's width, and the width is
// remembered per viewer (the old Desk's key, mia-dv-listw). Every read goes through the app's orchestrator proxy.
// Fails on the old React Desk: it had no handle ([data-testid="desk-listgrip"] missing), so the list stayed at --list-w.
// SIMULATED fixture (tests/e2e/desk-fixture.cjs), fixed clock 11:30 IST.

let fx: DeskFixture;
test.beforeAll(async () => { fx = await startDeskFixture(); });
test.afterAll(async () => { await fx.close(); });
test.afterEach(() => noFramedDeskPaths(fx));
test.use({viewport: {width: 1920, height: 1080}, timezoneId: 'Asia/Kolkata'});

const listWidth = (page: Page) => page.locator('[data-testid="react-desk"] .ui-list').evaluate(n => Math.round(n.getBoundingClientRect().width));

test('the list widens by drag, steps by arrow keys, is remembered and resets on double-click', async ({page}) => {
  await openNew(page, fx);
  await readyNew(page);
  const grip = page.getByTestId('desk-listgrip');
  await expect(grip).toBeVisible();
  const start = await listWidth(page);
  const box = await grip.boundingBox();
  if (!box) throw new Error('no grip box');
  // the handle sits in the gap right of the list, below the KPI strip
  const list = await page.locator('[data-testid="react-desk"] .ui-list').boundingBox();
  expect(Math.abs(box.x - (list!.x + list!.width))).toBeLessThan(12);

  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width / 2 + 120, box.y + box.height / 2, {steps: 4});
  await page.mouse.up();
  const wide = await listWidth(page);
  expect(wide).toBeGreaterThan(start + 100);
  expect(wide).toBeLessThan(start + 140);

  await grip.focus();
  await page.keyboard.press('ArrowLeft');
  await expect.poll(() => listWidth(page)).toBe(wide - 20);
  const saved = await page.evaluate(() => Number(localStorage.getItem('mia-dv-listw')));
  expect(saved).toBe(wide - 20);

  // never narrower than the Desk's minimum
  for (let i = 0; i < 30; i++) await page.keyboard.press('ArrowLeft');
  await expect.poll(() => listWidth(page)).toBe(340);

  await page.keyboard.press('ArrowRight');
  await page.reload();
  await readyNew(page);
  await expect.poll(() => listWidth(page)).toBe(360);   // remembered

  await page.getByTestId('desk-listgrip').dblclick();
  await expect.poll(() => listWidth(page)).toBe(start);
  expect(await page.evaluate(() => localStorage.getItem('mia-dv-listw'))).toBeNull();
});
