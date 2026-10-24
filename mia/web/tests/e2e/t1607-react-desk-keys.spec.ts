import {test, expect, type Page} from './support/test';
import {type DeskFixture, openNew, openOld, readyNew, selectNew, startDeskFixture, noFramedDeskPaths} from './support/react-desk';

// T-1607 (3, 4, 6): the old Desk's keys, tab title and help / tour in the React Desk (/orchestrator?desk=new), on the old
// Desk's SIMULATED fixture (tests/e2e/desk-fixture.cjs) with its fixed clock (11:30 IST, in session). The checks follow
// desk-v2-cases.cjs (j / k, g then 1-6, a acknowledges the selected row's CRITICAL, the "(N)" tab title). Fails on the old
// React Desk: no key but F did anything, the tab title had no CRITICAL count, and there was no ? sheet and no tour.

let fx: DeskFixture;
test.beforeAll(async () => { fx = await startDeskFixture(); });
test.afterAll(async () => { await fx.close(); });
test.afterEach(() => noFramedDeskPaths(fx));
test.use({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});

const caseKey = (page: Page) => page.getByTestId('react-desk').getAttribute('data-case');
const laneKeys = (page: Page, lane: string) => page.locator(`[data-testid="desk-list"] section[data-lane="${lane}"] [data-testid="desk-row"]`)
  .evaluateAll(ns => ns.map(n => n.getAttribute('data-key')));

test('keys: j / k walk the sections, g then 1-6 jumps to a section (a folded one opens), typing in a field is ignored', async ({page}) => {
  await openNew(page, fx);
  await readyNew(page);
  const active = await laneKeys(page, 'active');
  const decide = await laneKeys(page, 'decide');
  expect(active.length).toBeGreaterThan(1);
  await selectNew(page, active[active.length - 1]!);
  await page.locator('body').press('j');
  await expect.poll(() => caseKey(page)).toBe(decide[0]);   // j steps from My trades into Ready to take
  await page.locator('body').press('k');
  await expect.poll(() => caseKey(page)).toBe(active[active.length - 1]);
  await page.locator('body').press('g'); await page.locator('body').press('1');
  await expect.poll(() => caseKey(page)).toBe(active[0]);
  await page.locator('body').press('g'); await page.locator('body').press('2');
  await expect.poll(() => caseKey(page)).toBe(decide[0]);
  // g then 6 = Finished, folded by default: it opens and its first row is selected
  await expect(page.locator('[data-testid="desk-list"] section[data-lane="done"]')).toHaveAttribute('data-folded', 'true');
  await page.locator('body').press('g'); await page.locator('body').press('6');
  await expect(page.locator('[data-testid="desk-list"] section[data-lane="done"]')).not.toHaveAttribute('data-folded', 'true');
  const done = await laneKeys(page, 'done');
  await expect.poll(() => caseKey(page)).toBe(done[0]);
  // Enter moves into the case file (its first action)
  await page.locator('body').press('g'); await page.locator('body').press('2');
  await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
  await page.keyboard.press('Enter');
  await expect.poll(() => page.evaluate(() => Boolean(document.activeElement?.closest('[data-testid="desk-case"]')))).toBe(true);
  // a key typed in a field acts on nothing
  await page.evaluate(() => { const i = document.createElement('input'); i.id = 'probe'; document.querySelector('[data-testid="desk-switch"]')?.appendChild(i); });
  await page.locator('#probe').pressSequentially('jjg1');
  await expect.poll(() => caseKey(page)).toBe(decide[0]);
});

test('keys 1-7 bring that step\'s card into view and flash it; Esc clears the flash', async ({page}) => {
  await openNew(page, fx);
  await readyNew(page);
  await selectNew(page, 'q:25100');
  await page.locator('body').press('1');
  const flashed = page.locator('[data-testid="react-desk"] [data-flash="true"]');
  await expect(flashed).toHaveCount(1);
  await expect(flashed).toHaveAttribute('data-card', 'alert');
  await page.keyboard.press('Escape');
  await expect(flashed).toHaveCount(0);
});

test('a acknowledges the selected row\'s CRITICAL alert; the tab title counts the CRITICAL alerts like the old Desk', async ({page, context}) => {
  const old = await context.newPage();
  await openOld(old, fx);
  const oldTitle = await old.title();
  const n = Number(/^\((\d+)\) Orchestrator desk$/.exec(oldTitle)?.[1] || 0);
  expect(n).toBeGreaterThan(0);
  await old.close();
  await openNew(page, fx);
  await readyNew(page);
  await expect(page).toHaveTitle(`(${n}) Desk · MarketMind`);
  await selectNew(page, 'pos:p3');
  await page.locator('body').press('a');
  await expect.poll(() => fx.posts.some(p => p.path.endsWith('/alerts/ack') && p.key === 'al-crit')).toBe(true);
  await expect(page).toHaveTitle(n > 1 ? `(${n - 1}) Desk · MarketMind` : 'Desk · MarketMind');
});

test('? opens the help sheet (keys, glossary, the tour); the tour waits as a chip in session, runs Next / Back / Skip', async ({page}) => {
  await openNew(page, fx);
  await readyNew(page);
  // in session (11:30 IST) the tour never starts by itself: a Tour chip offers it
  await expect(page.getByTestId('desk-tour')).toHaveCount(0);
  await expect(page.getByTestId('desk-tour-chip')).toBeVisible();
  await page.locator('body').press('?');
  const help = page.locator('.ui-drawer[data-open="true"] [data-testid="desk-help"]');
  await expect(help).toContainText('Keys (no key approves or rejects)');
  await expect(help).toContainText('acknowledge all ACTION alerts (never CRITICAL)');
  await expect(help.getByTestId('desk-glossary')).toContainText('In MarketMind:');
  await help.getByTestId('desk-tour-start').click();
  const tour = page.getByTestId('desk-tour');
  await expect(tour).toContainText('Tour 1 of 6 · Key figures');
  await expect(page.locator('[data-testid="react-desk"] .ui-kpis')).toHaveAttribute('data-tour-target', 'true');
  await tour.getByRole('button', {name: 'Next'}).click();
  await expect(tour).toContainText('Tour 2 of 6 · Every idea at its stage');
  await expect(page.getByTestId('desk-list')).toHaveAttribute('data-tour-target', 'true');
  await tour.getByRole('button', {name: 'Back'}).click();
  await expect(tour).toContainText('Tour 1 of 6');
  await tour.getByRole('button', {name: 'Skip'}).click();
  await expect(tour).toHaveCount(0);
  await expect(page.getByTestId('desk-tour-chip')).toHaveCount(0);   // taken: not offered again (one preference with the old Desk)
  expect(await page.evaluate(() => localStorage.getItem('mia.desk.tour'))).toBe('desk-v2-tour-1');
});
