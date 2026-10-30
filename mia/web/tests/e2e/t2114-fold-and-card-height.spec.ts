import {test, expect, type Page} from './support/test';
import {settle} from './support/visible-text';
import {PAGES} from './support/sweep-pages';

// T-2114 / T-2115 (owner 28-29 Oct 2026, docs/reviews/2026-10-28-ui-rethink.md B5, B6), SIMULATED data, fixed clock:
// - every lane, list section and card folds and opens, a folded one shows its count / newest time, and the choice
//   survives a reload (old code: only the Desk's Finished folded, in component state; cards and Trades lists never folded);
// - every card is exactly as tall as its content and never wider than its column (old code: a 4-row grid stretched each
//   card to fill its cells: a two-line card was a quarter of the screen tall);
// - on a wide screen cards reorder by keyboard and by drag, the order survives a reload, and Reset puts it back.
const SIZES = [{w: 384, h: 800}, {w: 1366, h: 768}, {w: 1920, h: 1080}];
const page$ = (name: string) => PAGES.find(p => p.name === name)!;
const CARD_PAGES = ['Dashboard', 'System /system?view=services', 'Trades › Today', 'Desk'];

async function open(page: Page, name: string, size: {w: number; h: number}) {
  const p = page$(name);
  await page.setViewportSize({width: size.w, height: size.h});
  await page.clock.setFixedTime(new Date(p.when));
  await p.mock(page);
  await page.goto(p.path);
  await settle(page);
}

/** Each visible card: its height against the sum of its children (borders included), and its width against its column. */
async function cardFit(page: Page) {
  return page.evaluate(() => [...document.querySelectorAll<HTMLElement>('.ui-grid > .ui-card[data-card]')].filter(el => el.getClientRects().length).map(el => {
    const cs = getComputedStyle(el);
    const content = [...el.children].reduce((n, c) => { const s = getComputedStyle(c); return n + c.getBoundingClientRect().height + parseFloat(s.marginTop) + parseFloat(s.marginBottom); }, 0)
      + parseFloat(cs.borderTopWidth) + parseFloat(cs.borderBottomWidth) + parseFloat(cs.paddingTop) + parseFloat(cs.paddingBottom);
    const grid = el.parentElement!;
    const cols = Number(grid.dataset.gridCols) || 1;
    const gap = parseFloat(getComputedStyle(grid).columnGap) || 0;
    const span = Number(el.dataset.cols) || 1;
    const colW = (grid.clientWidth - (cols - 1) * gap) / cols;
    return {id: el.dataset.card, height: el.getBoundingClientRect().height, content, width: el.getBoundingClientRect().width, room: colW * span + gap * (span - 1)};
  }));
}

for (const size of SIZES) {
  for (const name of CARD_PAGES) {
    test(`T-2115 ${name} at ${size.w}x${size.h}: every card is as tall as its content and fits its column`, async ({page}) => {
      test.setTimeout(90_000);
      await open(page, name, size);
      const row = page.getByTestId('desk-row').first();
      if (name === 'Desk' && await row.count()) await row.click();
      const cards = await cardFit(page);
      for (const c of cards) {
        expect(Math.abs(c.height - c.content), `${name}: card ${c.id} is ${c.height} px tall for ${c.content} px of content`).toBeLessThanOrEqual(2);
        expect(c.width, `${name}: card ${c.id} is no wider than its column`).toBeLessThanOrEqual(c.room + 1);
      }
      if (name !== 'Desk') expect(cards.length, `${name}: the page draws cards`).toBeGreaterThan(0);
    });
  }

  test(`T-2114 Dashboard at ${size.w}x${size.h}: a card folds, shows its summary, and stays folded after a reload`, async ({page}) => {
    test.setTimeout(90_000);
    await open(page, 'Dashboard', size);
    const card = page.locator('.ui-card[data-card="n50"]');
    const fold = card.locator('[data-card-fold]');
    await expect(fold).toHaveAttribute('aria-expanded', 'true');
    const before = (await card.boundingBox())!.height;
    await fold.click();
    await expect(fold).toHaveAttribute('aria-expanded', 'false');
    await expect(card).toHaveAttribute('data-folded', 'true');
    await expect(card.locator('.ui-card-body')).toHaveCount(0);
    await expect(card.locator('[data-fold-summary]')).toContainText(/newest \d\d:\d\d/);
    expect((await card.boundingBox())!.height, 'a folded card is only its head').toBeLessThan(before);
    await page.reload();
    await settle(page);
    await expect(page.locator('.ui-card[data-card="n50"] [data-card-fold]')).toHaveAttribute('aria-expanded', 'false');
    await page.locator('.ui-card[data-card="n50"] [data-card-fold]').click();
    await expect(page.locator('.ui-card[data-card="n50"] .ui-card-body')).toBeVisible();
  });

  test(`T-2114 Desk at ${size.w}x${size.h}: every lane and section folds, phone defaults, remembered after a reload`, async ({page}) => {
    test.setTimeout(90_000);
    await open(page, 'Desk', size);
    const phone = size.w < 780;
    const lane = (asset: string, id: string) => page.locator(`[data-asset="${asset}"] section[data-lane="${id}"] [data-testid="desk-lane-head"]`);
    // the phone Desk lists one tab of lanes at a time (My trades first); every lane drawn has its default
    await expect(lane('option', 'active')).toHaveAttribute('aria-expanded', 'true');
    const want: Record<string, string> = {decide: 'true', watch: phone ? 'false' : 'true', done: 'false'};
    for (const [id, open] of Object.entries(want)) {
      if (phone && !(await lane('option', id).count())) continue;
      await expect(lane('option', id), `${id} default`).toHaveAttribute('aria-expanded', open);
    }
    await lane('option', 'active').click();
    await expect(lane('option', 'active')).toHaveAttribute('aria-expanded', 'false');
    await expect(lane('option', 'active')).toContainText('0');   // a folded lane still shows its count
    await expect(lane('stock', 'active'), 'each section keeps its own lanes').toHaveAttribute('aria-expanded', 'true');
    const stocks = page.locator('[data-asset="stock"] [data-testid="desk-asset-head"]');
    await stocks.click();
    await expect(page.locator('[data-asset="stock"] section[data-lane]')).toHaveCount(0);
    await page.reload();
    await settle(page);
    await expect(lane('option', 'active')).toHaveAttribute('aria-expanded', 'false');
    await expect(page.locator('[data-asset="stock"] [data-testid="desk-asset-head"]')).toHaveAttribute('aria-expanded', 'false');
  });

  test(`T-2114 Trades at ${size.w}x${size.h}: a list section folds with its count and stays folded after a reload`, async ({page}) => {
    test.setTimeout(90_000);
    await open(page, 'Trades › Today', size);
    const head = page.getByTestId('lane-closed-today').locator('[data-fold-head]');
    await expect(head).toHaveAttribute('aria-expanded', 'true');
    await head.click();
    await expect(head).toHaveAttribute('aria-expanded', 'false');
    await expect(head.locator('[data-fold-summary]')).toHaveText(/^\d+/);
    await page.reload();
    await settle(page);
    await expect(page.getByTestId('lane-closed-today').locator('[data-fold-head]')).toHaveAttribute('aria-expanded', 'false');
  });
}

for (const size of SIZES.filter(s => s.w >= 1366)) {
  test(`T-2115 Dashboard at ${size.w}x${size.h}: cards reorder by keyboard and drag, saved per viewer, Reset restores`, async ({page}) => {
    test.setTimeout(90_000);
    await open(page, 'Dashboard', size);
    const ids = () => page.locator('.ui-grid > .ui-card[data-card]').evaluateAll(els => els.map(e => (e as HTMLElement).dataset.card));
    const start = await ids();
    expect(start.length).toBeGreaterThan(2);
    await expect(page.locator('[data-grid-reset]')).toHaveCount(0);
    // keyboard: the second card's grip, one step earlier
    const second = page.locator(`.ui-card[data-card="${start[1]}"] [data-card-grip]`);
    await second.focus();
    await page.keyboard.press('ArrowLeft');
    await expect.poll(ids).toEqual([start[1], start[0], ...start.slice(2)]);
    await expect(page.locator(`.ui-card[data-card="${start[1]}"] [data-card-grip]`)).toBeFocused();
    // pointer: drag the third card's grip onto the first card
    const grip = (await page.locator(`.ui-card[data-card="${start[2]}"] [data-card-grip]`).boundingBox())!;
    const target = (await page.locator(`.ui-card[data-card="${start[1]}"]`).boundingBox())!;
    await page.mouse.move(grip.x + grip.width / 2, grip.y + grip.height / 2);
    await page.mouse.down();
    await page.mouse.move(target.x + target.width / 2, target.y + 20, {steps: 6});
    await page.mouse.up();
    await expect.poll(ids).toEqual([start[2], start[1], start[0], ...start.slice(3)]);
    await page.reload();
    await settle(page);
    await expect.poll(ids, 'the order survives a reload').toEqual([start[2], start[1], start[0], ...start.slice(3)]);
    await page.locator('[data-grid-reset]').click();
    await expect.poll(ids, 'Reset puts the page order back').toEqual(start);
    await expect(page.locator('[data-grid-reset]')).toHaveCount(0);
  });
}

// live check 29 Oct #25: a phone held sideways (800 x 384) kept the desktop layout (296 px of content beside the rail)
test('T-2115 a landscape phone (800x384) gets the phone layout: one card column, the list above the cards', async ({page}) => {
  await open(page, 'Dashboard', {w: 800, h: 384});
  await expect(page.locator('.ui-grid')).toHaveAttribute('data-grid-cols', '1');
  await open(page, 'Trades › Today', {w: 800, h: 384});
  const cols = await page.locator('.ui-content').first().evaluate(el => getComputedStyle(el).gridTemplateColumns.split(' ').length);
  expect(cols, 'the list column stacks over the main column, as on a phone').toBe(1);
});

test('T-2085 the Desk shows the one tone legend over its list', async ({page}) => {
  await open(page, 'Desk', {w: 1366, h: 768});
  await expect(page.getByTestId('desk-legend')).toContainText('in profit or T1');
  await expect(page.getByTestId('desk-legend')).toContainText('near the stop');
  await expect(page.getByTestId('desk-legend')).toContainText('at or through the stop');
});

test('T-2115 the phone has no drag grip (one column)', async ({page}) => {
  await open(page, 'Dashboard', {w: 384, h: 800});
  await expect(page.locator('.ui-card').first()).toBeVisible();
  await expect(page.locator('[data-card-grip]')).toHaveCount(0);
});
