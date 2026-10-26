import {test, expect, type Page} from './support/test';
import {type DeskFixture, T0, openNew, readyNew, startDeskFixture, noFramedDeskPaths} from './support/react-desk';

// T-2009 (owner 26 Oct: "option buying and selling option should come under option and we have another section for stock
// equity"): the Desk list is two top-level sections, "Options" then "Stocks (equity)", each with the same lanes in the same
// order and its own counts; every row says "Option" or "Stock"; every lane lists its cards newest trigger first; Take with
// care is the last lane of each section, folded by default with its one line, and remembers being opened. T-1951: every
// Desk control is at least 44 px on a touch screen. Fails on the old Desk: each lane held its own Options / Stocks
// subgroups, Ready to take listed the oldest card first, Take with care sat second and never folded, and on a coarse
// pointer the Review / Watching buttons were ~20 px. SIMULATED fixture (tests/e2e support desk fixture) on its fixed clock.

let fx: DeskFixture;
test.beforeAll(async () => { fx = await startDeskFixture(); });
test.afterAll(async () => { await fx.close(); });
test.afterEach(() => noFramedDeskPaths(fx));
test.use({timezoneId: 'Asia/Kolkata'});

const at = (min: number) => new Date(T0 - min * 60_000).toISOString();
const card = (id: string, stock: boolean, minAgo = 4, optionType = 'CE') => ({event_id: `E-${id}`, status: 'PENDING_APPROVAL', event_at: at(minAgo), created_at: at(minAgo),
  category: stock ? 'STOCK_IDEA' : 'OPTION_IDEA', segment: stock ? 'STOCK' : 'FNO', title: `SIMULATED ${id}`, risk_gate: {verdict: 'N/A'},
  payload: stock ? {idea_id: id, event_type: 'ACTIVATED', symbol: 'RELIANCE', side: 'BUY', kind: 'EQUITY', price: 1400}
    : {idea_id: id, event_type: 'ACTIVATED', symbol: 'NIFTY', side: optionType === 'PE' ? 'SELL' : 'BUY', price: 100,
      contract: {tradingsymbol: `NIFTY26O2725300${optionType}`, exchange: 'NFO', display_name: `NIFTY OCT 25300 ${optionType} (SIMULATED ${id})`, underlying: 'NIFTY', option_type: optionType}}});
const position = (id: string, stock: boolean) => ({key: id, position_id: id, side: 'BUY', opened_at: at(20), quantity: stock ? 10 : 75,
  ...(stock ? {tradingsymbol: 'TCS', name: 'TCS (SIMULATED)', exchange: 'NSE', avg_price: 3400, ltp: 3410}
    : {tradingsymbol: 'NIFTY26O2725200CE', name: 'NIFTY OCT 25200 CE (SIMULATED)', exchange: 'NFO', option_type: 'CE', avg_price: 118.6, ltp: 121.4})});
// My trades: 1 option + 1 stock; Ready to take: an older CE card (12 min ago), a newer bearish PE card (3 min ago), a stock card
const mixed = () => ({...fx.snapshot, alerts: [], waiting: [], active: [position('t2009-opt', false), position('t2009-stk', true)],
  queue: {...fx.snapshot.queue, items: [card('T2009-O', false, 12), card('T2009-S', true), card('T2009-PE', false, 3, 'PE')], blocked: [], held: [], hard_to_exit: [], notices: [], watch: []}});

// T-2018: the decisions service stamps an option idea held to paper only (mia/orchestrator/ideas/paper_only.py)
const PAPER_REASON = 'Paper only: option ideas are being rebuilt; no option idea can be approved until a family proves itself';
const paperCard = () => ({...card('T2018-P', false), paper_only: {label: 'PAPER ONLY', reason: PAPER_REASON}, approval: {state: 'REFUSED', never: [PAPER_REASON]}});
const withPaper = () => { const m = mixed(); return {...m, queue: {...m.queue, items: [...m.queue.items, paperCard()]}}; };

const LANE_ORDER = ['active', 'decide', 'entry', 'watch', 'done', 'care'];
const section = (page: Page, asset: string) => page.locator(`[data-testid="desk-list"] > [data-testid="desk-asset-section"][data-asset="${asset}"]`);
const laneIn = (page: Page, asset: string, lane: string) => section(page, asset).locator(`> section[data-lane="${lane}"]`);

async function open(page: Page, snapshot: () => unknown = mixed) {
  await openNew(page, fx, {override: u => (u.pathname.endsWith('/monitor') && u.searchParams.get('view') === 'desk' ? snapshot() : undefined)});
  await readyNew(page);
}
/** the two sections, Options first, each with every lane in the same order; a lane's rows all carry the section's label */
async function expectSections(page: Page, counts: Record<string, [number, number]>) {
  const sections = page.locator('[data-testid="desk-list"] > [data-testid="desk-asset-section"]');
  expect(await sections.evaluateAll(ns => ns.map(n => n.getAttribute('data-asset')))).toEqual(['option', 'stock']);
  await expect(section(page, 'option').getByRole('heading')).toHaveText(/^Options \d+$/);
  await expect(section(page, 'stock').getByRole('heading')).toHaveText(/^Stocks \(equity\) \d+$/);
  const ids = (asset: string) => section(page, asset).locator('> section[data-lane]').evaluateAll(ns => ns.map(n => n.getAttribute('data-lane')));
  const shown = await ids('option');
  expect(shown).toEqual(LANE_ORDER.filter(id => shown.includes(id)));
  expect(await ids('stock')).toEqual(shown);
  for (const [asset, word] of [['option', 'Option'], ['stock', 'Stock']] as const) {
    expect(new Set(await section(page, asset).getByTestId('row-asset').allTextContents())).toEqual(new Set([word]));
  }
  for (const [lane, [option, stock]] of Object.entries(counts)) {
    await expect(laneIn(page, 'option', lane).getByTestId('desk-row')).toHaveCount(option);
    await expect(laneIn(page, 'stock', lane).getByTestId('desk-row')).toHaveCount(stock);
    await expect(laneIn(page, 'option', lane).locator('[data-field="count"]')).toHaveText(String(option));
    await expect(laneIn(page, 'stock', lane).locator('[data-field="count"]')).toHaveText(String(stock));
  }
  await expect(page.getByTestId('desk-asset-group')).toHaveCount(0);   // the per-lane subgroups are gone
}
async function noSideScroll(page: Page) {
  const over = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(over).toBeLessThanOrEqual(0);
  for (const h of await page.locator('[data-testid="desk-asset-section"] h2').all()) {
    if (!(await h.isVisible())) continue;
    expect(await h.evaluate(n => n.scrollWidth > n.clientWidth + 1)).toBe(false);
  }
}

test.describe('desktop', () => {
  test.use({viewport: {width: 1366, height: 768}});
  test('T-2009 Options then Stocks (equity), the same lanes in each with their own counts; CE and PE are Options; an empty lane keeps one line', async ({page}) => {
    await open(page);
    await expectSections(page, {active: [1, 1], decide: [2, 1]});
    await expect(laneIn(page, 'option', 'decide').getByTestId('desk-row').filter({hasText: 'PE'})).toHaveCount(1);
    const watch = laneIn(page, 'stock', 'watch');
    if (await watch.count()) {
      await expect(watch.getByTestId('desk-row')).toHaveCount(0);
      await expect(watch.locator('p')).toHaveCount(1);
    }
    await noSideScroll(page);
  });

  test('T-2009 every lane lists the newest trigger first, and j walks the rows in the order on screen', async ({page}) => {
    test.setTimeout(120_000);
    await open(page);
    const keys = await laneIn(page, 'option', 'decide').getByTestId('desk-row').evaluateAll(ns => ns.map(n => n.getAttribute('data-key')));
    expect(keys).toEqual(['q:E-T2009-PE', 'q:E-T2009-O']);   // 3 min ago above 12 min ago
    const onScreen = await page.locator('[data-testid="desk-list"] [data-testid="desk-row"]').evaluateAll(ns => ns.map(n => n.getAttribute('data-key') || ''));
    await page.locator(`[data-testid="desk-row"][data-key="${onScreen[0]}"]`).click();
    // j also steps through the folded sections' rows (Finished holds the fixture's history), so walk until j stops moving
    const walked = [onScreen[0]];
    for (let i = 0; i < 400 && !walked.includes(onScreen.at(-1)!); i++) {
      await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
      await page.locator('body').press('j');
      const prev = walked.at(-1);
      const moved = await expect.poll(() => page.getByTestId('react-desk').getAttribute('data-case'), {timeout: 2_000}).not.toBe(prev).then(() => true, () => false);
      if (!moved) break;   // the end of the list: j never wraps
      walked.push(await page.getByTestId('react-desk').getAttribute('data-case') || '');
    }
    expect([...new Set(walked)].filter(k => onScreen.includes(k))).toEqual(onScreen);
  });

  test('T-2009 Take with care is the last lane of each section, folded with its one line; opening it is remembered', async ({page}) => {
    await open(page);
    for (const asset of ['option', 'stock']) {
      const care = section(page, asset).locator('> section[data-lane]').last();
      await expect(care).toHaveAttribute('data-lane', 'care');
      await expect(care).toHaveAttribute('data-folded', 'true');
      await expect(care.getByTestId('lane-note')).toHaveText('Not calibrated yet — shown folded until these ideas are calibrated.');
      await expect(care.locator('> button[aria-expanded="false"]')).toContainText('Take with care');
    }
    await laneIn(page, 'option', 'care').locator('> button').press('Enter');
    for (const asset of ['option', 'stock']) await expect(laneIn(page, asset, 'care')).not.toHaveAttribute('data-folded', 'true');
    await page.reload();
    await readyNew(page);
    for (const asset of ['option', 'stock']) await expect(laneIn(page, asset, 'care')).not.toHaveAttribute('data-folded', 'true');
    await expect(laneIn(page, 'option', 'done')).toHaveAttribute('data-folded', 'true');   // Finished is not remembered open
  });

  test('T-2018 a paper-only option idea is Watch only (not Ready to take) with a PAPER ONLY chip, says why in its case and has no approve button', async ({page}) => {
    await open(page, withPaper);
    await expectSections(page, {decide: [2, 1]});
    await expect(page.locator('[data-testid="desk-list"] section[data-lane="decide"] [data-testid="desk-row"]', {hasText: 'PAPER ONLY'})).toHaveCount(0);
    const row = laneIn(page, 'option', 'watch').getByTestId('desk-row').filter({hasText: 'PAPER ONLY'});
    await expect(row).toHaveCount(1);
    await expect(row.getByTestId('row-asset')).toHaveText('Option');
    await row.click();
    await expect(page.getByTestId('paper-only-note')).toHaveText(PAPER_REASON);
    await expect(page.getByTestId('case-decision').getByRole('button', {name: 'Monitor this idea'})).toHaveCount(0);
  });
});

test.describe('phone 360 px', () => {
  test.use({viewport: {width: 360, height: 780}});
  test('T-2009 on a 360 px phone both tabs show Options above Stocks (equity), nothing scrolls sideways', async ({page}) => {
    await open(page);
    await expectSections(page, {active: [1, 1]});
    await noSideScroll(page);
    await page.getByTestId('desk-phone-tabs').getByRole('button', {name: /^Ideas \d+$/}).click();
    await expectSections(page, {decide: [2, 1]});
    await noSideScroll(page);
  });
});

test.describe('touch phone 384 px (coarse pointer)', () => {
  test.use({viewport: {width: 384, height: 800}, hasTouch: true, isMobile: true});
  test('T-1951 every Desk control a finger taps is at least 44 px tall and wide', async ({page}) => {
    await open(page);
    expect(await page.evaluate(() => matchMedia('(pointer: coarse)').matches)).toBe(true);
    const small = await page.locator('[data-testid="react-desk"]').evaluate(root => [...root.querySelectorAll('button, summary, [role="button"], a.ui-btn')]
      .filter(n => (n as HTMLElement).offsetParent && n.getAttribute('data-testid') !== 'desk-listgrip')
      .map(n => { const b = n.getBoundingClientRect(); return {text: (n.textContent || n.getAttribute('aria-label') || '').trim().slice(0, 30), h: Math.round(b.height), w: Math.round(b.width), minH: getComputedStyle(n).minHeight}; })
      .filter(b => b.h < 44 || b.w < 44));
    expect(small, JSON.stringify(small)).toEqual([]);
    for (const id of ['desk-review-open', 'desk-watching-open']) {
      const b = await page.getByTestId(id).boundingBox();
      expect(b && b.height).toBeGreaterThanOrEqual(44);
    }
  });
});
