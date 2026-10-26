import {test, expect, type Page} from './support/test';
import {type DeskFixture, T0, openNew, readyNew, startDeskFixture, noFramedDeskPaths} from './support/react-desk';

// T-2009 (owner 26 Oct: stock and option buying ideas were mixed in one Desk list; T-1348 removed the filters, so none
// come back): every Desk lane shows two always-visible groups, "Options" then "Stocks", each with its count, and every
// row says "Option" or "Stock". Fails on the old Desk: a lane was one mixed list with no group heads or row label.
// SIMULATED fixture (tests/e2e support desk fixture) on its fixed clock, with one option + one stock in My trades and in
// Ready to take.

let fx: DeskFixture;
test.beforeAll(async () => { fx = await startDeskFixture(); });
test.afterAll(async () => { await fx.close(); });
test.afterEach(() => noFramedDeskPaths(fx));
test.use({timezoneId: 'Asia/Kolkata'});

const at = (min: number) => new Date(T0 - min * 60_000).toISOString();
const card = (id: string, stock: boolean) => ({event_id: `E-${id}`, status: 'PENDING_APPROVAL', event_at: at(4), created_at: at(4),
  category: stock ? 'STOCK_IDEA' : 'OPTION_IDEA', segment: stock ? 'STOCK' : 'FNO', title: `SIMULATED ${id}`, risk_gate: {verdict: 'N/A'},
  payload: stock ? {idea_id: id, event_type: 'ACTIVATED', symbol: 'RELIANCE', side: 'BUY', kind: 'EQUITY', price: 1400}
    : {idea_id: id, event_type: 'ACTIVATED', symbol: 'NIFTY', side: 'BUY', price: 100,
      contract: {tradingsymbol: 'NIFTY26O2725300CE', exchange: 'NFO', display_name: 'NIFTY OCT 25300 CE (SIMULATED)', underlying: 'NIFTY', option_type: 'CE'}}});
const position = (id: string, stock: boolean) => ({key: id, position_id: id, side: 'BUY', opened_at: at(20), quantity: stock ? 10 : 75,
  ...(stock ? {tradingsymbol: 'TCS', name: 'TCS (SIMULATED)', exchange: 'NSE', avg_price: 3400, ltp: 3410}
    : {tradingsymbol: 'NIFTY26O2725200CE', name: 'NIFTY OCT 25200 CE (SIMULATED)', exchange: 'NFO', option_type: 'CE', avg_price: 118.6, ltp: 121.4})});
const mixed = () => ({...fx.snapshot, alerts: [], waiting: [], active: [position('t2009-opt', false), position('t2009-stk', true)],
  queue: {...fx.snapshot.queue, items: [card('T2009-O', false), card('T2009-S', true)], blocked: [], held: [], hard_to_exit: [], notices: [], watch: []}});

// T-2018: the decisions service stamps an option idea held to paper only (mia/orchestrator/ideas/paper_only.py)
const PAPER_REASON = 'Paper only: option ideas are being rebuilt; no option idea can be approved until a family proves itself';
const paperCard = () => ({...card('T2018-P', false), paper_only: {label: 'PAPER ONLY', reason: PAPER_REASON}, approval: {state: 'REFUSED', never: [PAPER_REASON]}});
const withPaper = () => { const m = mixed(); return {...m, queue: {...m.queue, items: [...m.queue.items, paperCard()]}}; };

async function open(page: Page, snapshot: () => unknown = mixed) {
  await openNew(page, fx, {override: u => (u.pathname.endsWith('/monitor') && u.searchParams.get('view') === 'desk' ? snapshot() : undefined)});
  await readyNew(page);
}
async function expectGroups(page: Page, lane: string, option: number, stock: number) {
  const groups = page.locator(`[data-testid="desk-list"] section[data-lane="${lane}"] [data-testid="desk-asset-group"]`);
  await expect(groups).toHaveCount(2);
  await expect(groups.nth(0)).toHaveAttribute('data-asset', 'option');
  await expect(groups.nth(0).getByRole('heading')).toHaveText(`Options ${option}`);
  await expect(groups.nth(1).getByRole('heading')).toHaveText(`Stocks ${stock}`);
  await expect(groups.nth(0).getByTestId('desk-row')).toHaveCount(option);
  await expect(groups.nth(1).getByTestId('desk-row')).toHaveCount(stock);
  for (const [g, word] of [[0, 'Option'], [1, 'Stock']] as const) {
    const labels = await groups.nth(g).getByTestId('row-asset').allTextContents();
    expect(labels.length).toBeGreaterThan(0);
    expect(new Set(labels)).toEqual(new Set([word]));
  }
}
async function noSideScroll(page: Page) {
  const over = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(over).toBeLessThanOrEqual(0);
  for (const h of await page.locator('[data-testid="desk-asset-group"] h3').all()) {
    if (!(await h.isVisible())) continue;
    const clipped = await h.evaluate(n => n.scrollWidth > n.clientWidth + 1);
    expect(clipped).toBe(false);
  }
}

test.describe('desktop', () => {
  test.use({viewport: {width: 1366, height: 768}});
  test('T-2009 My trades and Ready to take each show Options then Stocks with their counts; a lane with no rows keeps its one empty line', async ({page}) => {
    await open(page);
    await expectGroups(page, 'active', 1, 1);
    await expectGroups(page, 'decide', 1, 1);
    const watch = page.locator('[data-testid="desk-list"] section[data-lane="watch"]');
    if (await watch.count()) {
      await expect(watch.getByTestId('desk-asset-group')).toHaveCount(0);
      await expect(watch).toContainText('Nothing to watch only.');
    }
    await noSideScroll(page);
  });
  test('T-2018 a paper-only option idea is Watch only (not Ready to take) with a PAPER ONLY chip, says why in its case and has no approve button', async ({page}) => {
    await open(page, withPaper);
    await expectGroups(page, 'decide', 1, 1);
    await expect(page.locator('[data-testid="desk-list"] section[data-lane="decide"] [data-testid="desk-row"]', {hasText: 'PAPER ONLY'})).toHaveCount(0);
    const row = page.locator('[data-testid="desk-list"] section[data-lane="watch"] [data-testid="desk-row"]', {hasText: 'PAPER ONLY'});
    await expect(row).toHaveCount(1);
    await row.click();
    await expect(page.getByTestId('paper-only-note')).toHaveText(PAPER_REASON);
    await expect(page.getByTestId('case-decision').getByRole('button', {name: 'Monitor this idea'})).toHaveCount(0);
  });
});

test.describe('phone 360 px', () => {
  test.use({viewport: {width: 360, height: 780}});
  test('T-2009 on a 360 px phone both tabs show the Options and Stocks groups, nothing scrolls sideways', async ({page}) => {
    await open(page);
    await expectGroups(page, 'active', 1, 1);
    await noSideScroll(page);
    await page.getByTestId('desk-phone-tabs').getByRole('button', {name: /^Ideas \d+$/}).click();
    await expectGroups(page, 'decide', 1, 1);
    await noSideScroll(page);
  });
});
