import {test, expect, type Page} from './support/test';
import {type DeskFixture, openNew, readyNew, selectNew, startDeskFixture, noFramedDeskPaths} from './support/react-desk';

// T-1607 (3, 4, 6): the old Desk's keys, tab title and help / tour in the React Desk (/orchestrator; ?desk=new until T-1645), on the old
// Desk's SIMULATED fixture (tests/e2e/desk-fixture.cjs) with its fixed clock (11:30 IST, in session). The checks follow
// desk-v2-cases.cjs (j / k, g then 1-3 since T-2507 B2 (no My trades lane), a acknowledges the selected row's CRITICAL, the "(N)" tab title). Fails on the old
// React Desk: no key but F did anything, the tab title had no CRITICAL count, and there was no ? sheet and no tour.

let fx: DeskFixture;
test.beforeAll(async () => { fx = await startDeskFixture(); });
test.afterAll(async () => { await fx.close(); });
test.afterEach(() => noFramedDeskPaths(fx));
test.use({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});

const caseKey = (page: Page) => page.getByTestId('react-desk').getAttribute('data-case');
const laneKeys = (page: Page, lane: string) => page.locator(`[data-testid="desk-list"] section[data-lane="${lane}"] [data-testid="desk-row"]`)
  .evaluateAll(ns => ns.map(n => n.getAttribute('data-key')));

test('keys: j / k walk the sections, g then 1-3 jumps to a section (a folded one opens), typing in a field is ignored', async ({page}) => {
  await openNew(page, fx);
  await readyNew(page);
  expect(await page.locator('[data-testid="desk-list"] section[data-lane="active"]').count(), 'T-2507 B2: no My trades lane').toBe(0);
  const decide = await laneKeys(page, 'decide');
  // owner 5 Nov 2026: Being tested on paper starts folded; g then 2 opens it
  await page.locator('body').press('g'); await page.locator('body').press('2');
  const watch = await laneKeys(page, 'watch');
  expect(decide.length).toBeGreaterThan(0);
  expect(watch.length).toBeGreaterThan(0);
  await selectNew(page, decide[decide.length - 1]!);
  await page.locator('body').press('j');
  await expect.poll(() => caseKey(page)).toBe(watch[0]);   // j steps from Ready - verified into Being tested on paper
  await page.locator('body').press('k');
  await expect.poll(() => caseKey(page)).toBe(decide[decide.length - 1]);
  await page.locator('body').press('g'); await page.locator('body').press('1');
  await expect.poll(() => caseKey(page)).toBe(decide[0]);
  await page.locator('body').press('g'); await page.locator('body').press('2');
  await expect.poll(() => caseKey(page)).toBe(watch[0]);
  // g then 3 = Done today (the last of three lanes), folded by default: it opens (in every asset
  // section) and its first row is selected
  for (const [n, id] of [['3', 'done']] as const) {
    const lanes = page.locator(`[data-testid="desk-list"] [data-asset] section[data-lane="${id}"]`);
    // T-2951: every asset section of the list (Index options first, then Options and Stocks) has its own Done today
    const sections = await page.locator('[data-testid="desk-list"] [data-testid="desk-asset-section"]').count();
    expect(sections, 'the Desk list has its asset sections').toBeGreaterThanOrEqual(2);
    await expect(lanes).toHaveCount(sections);
    for (const l of await lanes.all()) await expect(l).toHaveAttribute('data-folded', 'true');
    await page.locator('body').press('g'); await page.locator('body').press(n);
    for (const l of await lanes.all()) await expect(l).not.toHaveAttribute('data-folded', 'true');
    const keys = await laneKeys(page, id);
    expect(keys.length, `${id} has rows in the fixture`).toBeGreaterThan(0);
    await expect.poll(() => caseKey(page)).toBe(keys[0]);
  }
  // Enter moves into the case file (its first action)
  await page.locator('body').press('g'); await page.locator('body').press('1');
  await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
  await page.keyboard.press('Enter');
  await expect.poll(() => page.evaluate(() => Boolean(document.activeElement?.closest('[data-testid="desk-case"]')))).toBe(true);
  // a key typed in a field acts on nothing
  await page.evaluate(() => { const i = document.createElement('input'); i.id = 'probe'; document.querySelector('[data-testid="desk-switch"]')?.appendChild(i); });
  await page.locator('#probe').pressSequentially('jjg1');
  await expect.poll(() => caseKey(page)).toBe(decide[0]);
});

test('keys 1-9 bring the case file\'s card in that place into view and flash it; Esc clears the flash', async ({page}) => {
  await openNew(page, fx);
  await readyNew(page);
  await selectNew(page, 'q:25100');
  // T-2578: the keys follow the cards as shown (an idea's case: Decision, Size, Trade levels, ...; its alert / idea /
  // evidence steps are in the Decision card's drawer, T-2507), not the old step numbers
  const shown = await page.locator('[data-testid="react-desk"] article.ui-card[data-card]').evaluateAll(els => els.map(e => e.getAttribute('data-card')));
  expect(shown.length).toBeGreaterThan(1);
  const flashed = page.locator('[data-testid="react-desk"] [data-flash="true"]');
  for (const n of [1, 2]) {
    await page.locator('body').press(String(n));
    await expect(flashed).toHaveCount(1);
    await expect(flashed).toHaveAttribute('data-card', shown[n - 1]);
  }
  await page.keyboard.press('Escape');
  await expect(flashed).toHaveCount(0);
});

// T-2507 B2: the fixture's CRITICAL alert is on your trade p3, which is on Trades now (no Desk row to acknowledge from)
test('the tab title counts the unacknowledged CRITICAL alerts, a trade\'s too; the trade has no Desk row', async ({page}) => {
  await openNew(page, fx);
  await readyNew(page);
  // T-1645: the old Desk this was compared with is deleted; the count is the fixture's CRITICAL alerts (al-crit among them)
  await expect(page).toHaveTitle(/^\(\d+\) Desk · MarketMind$/);
  const n = Number(/^\((\d+)\)/.exec(await page.title())?.[1] || 0);
  expect(n).toBeGreaterThan(0);
  await expect(page.locator('[data-testid="desk-row"][data-key="pos:p3"]')).toHaveCount(0);
});

test('? opens the help sheet (keys, glossary, the tour); the tour waits as a chip in session, runs Next / Back / Skip', async ({page}) => {
  await page.setViewportSize({width: 360, height: 780});
  await openNew(page, fx);
  await readyNew(page);
  // in session (11:30 IST) the tour never starts by itself: a Tour chip offers it
  await expect(page.getByTestId('desk-tour')).toHaveCount(0);
  await expect(page.getByTestId('desk-tour-chip')).toBeVisible();
  await page.locator('body').press('?');
  const help = page.locator('.ui-drawer[data-open="true"] [data-testid="desk-help"]');
  await expect(help).toContainText('Keys (no key approves or rejects)');
  await expect(help).toContainText('acknowledge all ACTION alerts (never CRITICAL)');
  await expect(help.getByTestId('desk-glossary')).toContainText('Lots the cash covers');   // T-2551: the one glossary's Desk entries
  await help.getByTestId('desk-tour-start').click();
  const tour = page.getByTestId('desk-tour');
  await expect(tour).toContainText('Tour 1 of 6 · Key figures');
  for (const name of ['Back', 'Next', 'Skip']) {
    const button = tour.getByRole('button', {name});
    const box = await button.boundingBox();
    expect(box, `${name} should have a measurable hit target`).not.toBeNull();
    expect(box!.width, `${name} width`).toBeGreaterThanOrEqual(44);
    expect(box!.height, `${name} height`).toBeGreaterThanOrEqual(44);
  }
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
