import {test, expect, type Page} from './support/test';
import {mockShell} from './support/shell-fixtures';
import * as F from '../market-insight-fixtures.js';
import {mockInsightContext} from './support/config-context';

// T-1439: the first client navigation to Options took 5.4 s live (the other pages 0.4-0.6 s). Root cause (client side;
// the bundle is 61 kB, not the cause): the page asked for eight reads at once (OI 135 KB, ATM +-2, option chain, rule
// decision, smart money, context, lots, session) beside the shell's own streams on a browser with six connections per
// origin, and the card grid waited for the slowest of OI / ATM / session before anything but the KPI strip was drawn.
// Now: KPIs and the OI ladder come from the OI read alone; the chain, decision and smart-money reads (drawer content) start
// once OI has answered; each card says "loading" until its own read lands and keeps its box (CLS 0).
// SIMULATED payloads with the delays of a slow live relay (OI 500 ms, ATM +-2 1.8 s, the rest 300 ms - 1.2 s), a fixed clock.
// Timings (23 Oct, WSL, production build, 3 workers): before = KPIs 0.62 s, ladder 1.95 s (waited for ATM); after: see
// tests/e2e/README.md (T-1439).
const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});
const sleep = (ms: number) => new Promise(r => setTimeout(r, ms));
const slow = (body: unknown, ms: number) => async (r: {fulfill: (o: unknown) => Promise<void>}) => { await sleep(ms); await r.fulfill(json(body)); };

async function mockSlowOptions(page: Page) {
  await mockShell(page, {});
  await mockInsightContext(page, F.CONTEXT_CONFIG, {handle: (route, body) => slow(body, 300)(route)});
  await page.route('**/api/market-data/market/session*', slow(F.OPEN, 300));
  await page.route('**/api/market-data/oi/analytics/*', slow(F.OI, 500));
  await page.route('**/api/market-data/signals/atm-signals*', slow(F.ATM, 1800));
  await page.route('**/api/market-data/signals/smart-money/*', slow(F.SMART_MONEY, 1200));
  await page.route('**/api/market-data/market/option-chain/*', slow(F.CHAIN, 1200));
  await page.route('**/api/market-data/signals/decision/*', slow(F.DECISION, 800));
}

test('T-1439 Options first client navigation: KPI strip and OI ladder from the OI read alone, no layout shift @timing', async ({page}) => {
  await page.addInitScript(() => {
    const w = window as unknown as {__cls: number};
    w.__cls = 0;
    // this page's own content only (the Market panel's index prices are the shell's)
    new PerformanceObserver(list => { for (const e of list.getEntries() as unknown as {value: number; hadRecentInput: boolean; sources?: {node?: Node}[]}[]) {
      const own = (e.sources || []).some(x => { const n = x.node; const el = n && n.nodeType === 3 ? n.parentElement : (n as Element | undefined); return Boolean(el?.closest('[data-ui-page]')); });
      if (!e.hadRecentInput && own) w.__cls += e.value;
    } })
      .observe({type: 'layout-shift', buffered: true});
  });
  await page.clock.setFixedTime(new Date(F.NOW));
  await mockSlowOptions(page);
  await page.setViewportSize({width: 1366, height: 768});
  await page.goto('/dashboard');
  await expect(page.getByTestId('shell-header')).toBeVisible({timeout: 40_000});
  await page.waitForLoadState('networkidle');

  const t0 = Date.now();
  await page.getByTestId('shell-header').getByRole('link', {name: 'Options'}).click();
  await expect(page.locator('[data-kpi="atm"] .ui-kpi-value')).toBeVisible({timeout: 10_000});
  const kpiMs = Date.now() - t0;
  await expect(page.getByTestId('mi-ladder').locator('[data-strike]').first()).toBeVisible({timeout: 10_000});
  const ladderMs = Date.now() - t0;
  console.log(`T-1439 timings: KPI strip ${kpiMs} ms, OI ladder ${ladderMs} ms`);
  expect(kpiMs, 'KPI strip visible within 1.5 s').toBeLessThanOrEqual(1500);
  expect(ladderMs, 'the ladder does not wait for the ATM +-2 read (1.8 s here)').toBeLessThanOrEqual(1500);

  const boxBefore = await page.locator('[data-card]').evaluateAll(els => els.map(e => { const r = e.getBoundingClientRect(); return [e.getAttribute('data-card'), Math.round(r.x), Math.round(r.y), Math.round(r.width), Math.round(r.height)].join(':'); }));
  // T-2582: the two ATM ±2 cards are placed with the ladder and hold their skeleton boxes until the ATM read lands
  await expect(page.locator('[data-card="change"] [data-reserved-rows] [role="status"]')).toHaveCount(1);
  await expect(page.locator('[data-card="signals"] [data-reserved-lines] [role="status"]')).toHaveCount(1);
  // everything lands (the ATM ±2 rows and lines fill the reserved boxes); the cards keep their boxes
  await expect(page.locator('[data-card="change"] [data-reserved-rows] [data-strike]').first()).toBeVisible({timeout: 10_000});
  await expect(page.locator('[data-card="signals"] [data-reserved-lines] [data-testid="near-price"]')).toBeVisible({timeout: 10_000});
  const boxAfter = await page.locator('[data-card]').evaluateAll(els => els.map(e => { const r = e.getBoundingClientRect(); return [e.getAttribute('data-card'), Math.round(r.x), Math.round(r.y), Math.round(r.width), Math.round(r.height)].join(':'); }));
  expect(boxAfter, 'no card moved or changed size when the slower reads landed').toEqual(boxBefore);
  const cls = await page.evaluate(() => (window as unknown as {__cls: number}).__cls);
  console.log(`T-1439 CLS across the first open (ATM ±2 landed): ${cls}`);
  expect(cls, 'CLS across the first open').toBeLessThanOrEqual(0.01);
});
