import {test, expect, type Page} from './support/test';
import {BOARD_AI_OFF, BOARD_AT} from './support/ops-board-fixture';

// T-1562 (live sweep 23 Oct): card titles rendered at zero width. Root cause: the chips on the right of a card head
// were `flex: none` while the title could shrink to 0, so a long chip (System AI "AI · <model> · local · not advice")
// pushed the title "Local model" out entirely. A title never gives way to its chips: it keeps its words (or at least
// 9em) and a long chip ends in "…". Mocked data, fixed clock; at the owner's 1366 and the phone's 390.
const LONG_MODEL = 'SIMULATED qwen2.5:14b-instruct-q4_K_M local model';

async function mockAi(page: Page) {
  await page.route('**/api/operations/board', route => route.fulfill({json: BOARD_AI_OFF}));
  await page.route('**/ai/model', route => route.fulfill({json: {state: 'loaded', checked_at: BOARD_AT, models: [{name: LONG_MODEL}]}}));
}

/** Every card title on the page with its drawn width and the width its words need. */
async function titles(page: Page) {
  return page.locator('.ui-card-title, [data-ui="card"] h3').evaluateAll(els => els
    .filter(el => (el as HTMLElement).offsetParent !== null)
    .map(el => {
      const fontPx = parseFloat(getComputedStyle(el).fontSize) || 14;
      return {text: (el.textContent || '').trim(), width: el.getBoundingClientRect().width, need: Math.min(el.scrollWidth, 9 * fontPx),
        head: (el.closest('header') as HTMLElement | null)?.getBoundingClientRect().width ?? 0};
    }));
}

for (const [width, height] of [[1366, 768], [390, 844]] as const) {
  test(`T-1562 System AI: the "Local model" title keeps its width next to a long AI label at ${width}px`, async ({page}) => {
    await page.setViewportSize({width, height});
    await page.clock.setFixedTime(new Date(BOARD_AT));
    await mockAi(page);
    await page.goto('/system?tab=ai');
    const card = page.locator('[data-card="start"]');
    await expect(card.locator('[data-ai-label="on"]')).toBeVisible();
    const title = card.locator('.ui-card-title');
    await expect(title).toHaveText('Local model');
    const box = await title.evaluate(el => ({width: el.getBoundingClientRect().width, need: el.scrollWidth}));
    expect(box.width, 'the title shows all of "Local model"').toBeGreaterThanOrEqual(box.need - 1);
    // the long label gives way instead: it ends in "…" with its full text in the tooltip, inside the card
    const label = card.locator('[data-ai-label="on"]');
    await expect(label).toHaveAttribute('title', new RegExp(LONG_MODEL.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')));
    const fits = await card.evaluate(el => {
      const c = el.getBoundingClientRect();
      const l = el.querySelector('[data-ai-label="on"]')!.getBoundingClientRect();
      return l.right <= c.right + 1;
    });
    expect(fits, 'the AI label stays inside the card').toBe(true);

    for (const t of await titles(page)) {
      expect(t.width, `"${t.text}" is drawn at its width (head ${Math.round(t.head)} px)`).toBeGreaterThanOrEqual(Math.min(t.need, t.head) - 1);
    }
  });
}

for (const [width, height] of [[1366, 768], [390, 844]] as const) {
  test(`T-1562 System Health: no card title is squeezed by its chips at ${width}px`, async ({page}) => {
    await page.setViewportSize({width, height});
    await page.clock.setFixedTime(new Date(BOARD_AT));
    await page.route('**/broker/kite/status', route => route.fulfill({json: {connected: true, hasApiKey: true, hasAccessToken: true}}));
    await page.route('**/api/orchestrator/batch-health', route => route.fulfill({json: {observed_at: BOARD_AT, alerts: [], jobs: []}}));
    await page.route('**/api/operations/board', route => route.fulfill({json: BOARD_AI_OFF}));
    await page.goto('/system');
    await expect(page.locator('[data-card="kite"] .ui-card-title')).toBeVisible();
    const all = await titles(page);
    expect(all.length).toBeGreaterThan(1);
    for (const t of all) {
      expect(t.width, `"${t.text}" is drawn at its width (head ${Math.round(t.head)} px)`).toBeGreaterThanOrEqual(Math.min(t.need, t.head) - 1);
    }
  });
}
