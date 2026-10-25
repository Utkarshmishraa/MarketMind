import {test, expect, type Page} from './support/test';
import {LAYOUT} from '../../lib/ui-layout.js';
import {pageOrder} from '../../lib/urgency.js';
import {AT, BRIEF_AT, MONITOR, PREMARKET_PLAN, expectDrawnOrInMore, mockBackends} from './support/dashboard-fixtures';

// T-1402 P3 (T-1394 spec 6.1; owner froze the one layout 22 Oct ~20:50): the Dashboard on the one-layout template.
// SIMULATED backends (support/dashboard-fixtures), fixed clock, layout numbers from mia/config/ui/layout.json.
// FUNCTIONAL: six KPIs (Stocks up / down, Sectors up, NIFTY range today, My day net, News on your stocks, Gap at the open)
// with ages; the cards (index day charts without the price, breadth, levels, sectors, moves, news, heatmap with its
// controls, To approve); the research drawer; Morning brief before the open. UX: nothing scrolls the page; the index
// prices, India VIX and open risk are only in the Market panel (one /api/market/indices read for the whole app); no
// layout shift on load and across polls. Fails on the old page: index price KPI line, VIX KPI, open risk, CLS 0.32.
const SIZES = [[1366, 768, '1366'], [1920, 1080, '1920']] as const;
const NEWS = {fetchedAt: AT, items: [
  {id: 'n1', title: 'Reliance raises capex (SIMULATED)', publishedAt: AT, tickers: ['RELIANCE'], source: 'fixture'},
  {id: 'n2', title: 'Banks steady ahead of RBI (SIMULATED)', publishedAt: AT, tickers: [], source: 'fixture'},
]};

async function openDashboard(page: Page, {w = 1366, h = 768, at = AT, plan = PREMARKET_PLAN, hits}: {w?: number; h?: number; at?: string; plan?: typeof PREMARKET_PLAN; hits?: string[]} = {}) {
  await page.clock.setFixedTime(new Date(at));
  await mockBackends(page, MONITOR, plan, at);
  await page.route('**/api/news*', r => r.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify(NEWS)}));
  if (hits) page.on('request', r => { if (new URL(r.url()).pathname.endsWith('/api/market/indices')) hits.push(r.url()); });
  await page.setViewportSize({width: w, height: h});
  await page.goto('/dashboard');
  await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 40_000});
}

for (const [w, h, bp] of SIZES) {
  test(`T-1402 Dashboard at ${w}x${h}: six KPIs with ages, the card grid, nothing scrolls`, async ({page}) => {
    const hits: string[] = [];
    await openDashboard(page, {w, h, hits});
    const layout = LAYOUT.bp[bp as '1366' | '1920'];
    expect(await page.locator('.ui-kpis [data-kpi]').evaluateAll(els => els.map(e => e.getAttribute('data-kpi')))).toEqual(['stocks', 'sectors', 'range', 'day', 'news', 'gap']);
    await expect(page.locator('.ui-kpis')).toHaveAttribute('data-kpi-visible', String(layout.kpis));
    await expect(page.locator('[data-kpi="stocks"] .ui-kpi-value')).toHaveText('31 / 18');
    await expect(page.locator('[data-kpi="range"] .ui-kpi-value')).toHaveText('140pts');
    const kpis = await page.locator('.ui-kpis [data-kpi]:not([data-kpi-hidden])').evaluateAll(els => els.map(e => ({id: e.getAttribute('data-kpi'),
      value: e.querySelector('.ui-kpi-value')!.textContent, age: e.querySelector('.ui-kpi-age')!.textContent, avail: e.getAttribute('data-age'), title: e.getAttribute('title') || ''})));
    for (const k of kpis) {
      expect(k.value, `${k.id} value or reason`).not.toBe('');
      // T-1445: a fresh figure shows no age chip (its exact time "updated HH:MM:SS" is the tooltip); stale / closed show a coarse chip
      if (k.avail === 'fresh') { expect(k.age, `${k.id} age`).toBe(''); expect(k.title, `${k.id} exact time`).toMatch(/updated \d\d:\d\d:\d\d/); }
      else if (k.avail !== 'unavailable') expect(k.age, `${k.id} age`).toMatch(/^STALE · \d+ (min|h|d)$|^Closed · \d\d:\d\d$/);
    }
    await expect(page.locator('.ui-grid')).toHaveAttribute('data-grid-rows', String(LAYOUT.rows));
    const cards = await page.locator('.ui-grid > .ui-card').evaluateAll(els => els.map(e => e.getAttribute('data-card')));
    expect(cards.length).toBeLessThanOrEqual(LAYOUT.maxCards);
    // T-1765 (owner 24 Oct: "keep [heatmap] in center and other cards can be moved around to provide the space required"):
    // the heatmap is drawn; every other card is drawn or listed under More, never lost
    expect(cards).toContain('heat');
    expect(pageOrder('dashboard', 'session')).toContain('approve');
    await expect(page.locator('.ui-grid [data-card="approve"]')).toHaveAttribute('data-urgency', 'act');
    const placedCards = await page.locator('.ui-grid > .ui-card:not([data-card="more"])').evaluateAll(els => els.map(e => e.getAttribute('data-card')));
    expect(placedCards[0], 'the actionable Desk card leads the Dashboard').toBe('approve');
    await expectDrawnOrInMore(page, ['n50', 'bank', 'breadth', 'sectors', 'moves', 'news']);
    // one fact, one place: no index price, VIX or open risk on the page (the Market panel has them)
    const text = await page.locator('[data-ui-page]').innerText();
    expect(text).not.toMatch(/25,184\.3|India VIX|13\.12|Open risk|2,210/);
    await expect(page.getByTestId('market-panel')).toContainText('NIFTY 50');
    expect(hits.length, 'the shell reads the indices once; the page reads its copy').toBe(1);
    const scroll = await page.evaluate(() => document.scrollingElement!.scrollHeight > document.scrollingElement!.clientHeight + 1);
    expect(scroll).toBe(false);
  });
}

test('T-1402 Dashboard keeps every feature (inventory DASH-xx): heatmap controls, movers basis, research drawer, To approve, glossary, phone sections', async ({page}) => {
  await openDashboard(page);
  await expect(page.getByLabel('Heatmap index', {exact: true})).toBeVisible();
  await expect(page.getByRole('group', {name: 'Heatmap order'})).toBeVisible();
  await expect(page.getByRole('navigation', {name: 'Movers basis'})).toBeAttached();
  await expect(page.locator('[data-card="approve"]').getByTestId('to-approve')).toContainText('RELIANCE');
  await expect(page.locator('[data-card="approve"]').getByRole('link', {name: 'Open the desk'})).toHaveAttribute('href', '/orchestrator');
  await expect(page.locator('nav[aria-label="Dashboard sections"]')).toBeAttached();   // shown on the phone only
  await page.locator('[data-kpi="day"]').click();
  await expect(page.locator('.ui-drawer[data-open="true"]').getByTestId('dashboard-pnl-contract')).toBeVisible();
  await page.keyboard.press('Escape');
  await page.locator('[data-testid="heatmap"] button[aria-label*="Open research"]').first().click();
  await expect(page.getByRole('dialog').getByRole('button', {name: 'Close · Esc'})).toBeVisible();   // T-1666: in the app's one drawer
});

test('T-1402 Dashboard before the open: the Morning brief is a card (DASH-05)', async ({page}) => {
  await openDashboard(page, {at: BRIEF_AT});
  await expect(page.locator('[data-card="brief"]')).toBeVisible();
});

test('T-1926 Dashboard at 360x780: KPI labels stay whole and the scrollable strip signals more tiles', async ({page}) => {
  await openDashboard(page, {w: 360, h: 780});
  const strip = page.locator('.ui-kpis');
  const state = await strip.evaluate(el => {
    const labels = [...el.querySelectorAll<HTMLElement>('.ui-kpi-label')];
    return {
      count: labels.length,
      cut: labels.filter(label => label.scrollWidth > label.clientWidth + 1 || label.scrollHeight > label.clientHeight + 1)
        .map(label => label.textContent),
      scrollable: el.scrollWidth > el.clientWidth + 1,
      swipeHint: document.querySelector('[data-testid="dashboard-kpi-swipe-hint"]')?.textContent?.trim() || '',
    };
  });
  expect(state.count).toBe(6);
  expect(state.cut, 'every KPI label is shown in full').toEqual([]);
  expect(state.scrollable, 'the phone KPI strip can reach every tile').toBe(true);
  await expect(page.getByTestId('dashboard-kpi-swipe-hint')).toBeVisible();
  expect(state.swipeHint).toBe('Swipe for more →');
});

test('T-1402 Dashboard: no layout shift on load and across three polls (CLS 0; was 0.32)', async ({page}) => {
  await page.addInitScript(() => {
    const w = window as unknown as {__cls: number; __shifts: string[]};
    w.__cls = 0; w.__shifts = [];
    new PerformanceObserver(list => {
      for (const e of list.getEntries() as unknown as {value: number; hadRecentInput: boolean; sources?: {node?: Element; previousRect: DOMRect; currentRect: DOMRect}[]}[]) {
        if (e.hadRecentInput) continue;
        w.__cls += e.value;
        w.__shifts.push(`${e.value.toFixed(4)}: ${(e.sources || []).map(x => x.node ? `${x.node.nodeName}.${(x.node as HTMLElement).className || ''}@${((x.node.nodeType === 1 ? x.node : x.node.parentElement) as HTMLElement)?.closest('[data-card],[data-kpi]')?.getAttribute('data-card') || ((x.node.nodeType === 1 ? x.node : x.node.parentElement) as HTMLElement)?.closest('[data-kpi]')?.getAttribute('data-kpi') || ''} ${Math.round(x.previousRect.x)},${Math.round(x.previousRect.y)},${Math.round(x.previousRect.width)}x${Math.round(x.previousRect.height)}->${Math.round(x.currentRect.x)},${Math.round(x.currentRect.y)},${Math.round(x.currentRect.width)}x${Math.round(x.currentRect.height)}` : '?').join(', ')}`);
      }
    }).observe({type: 'layout-shift', buffered: true});
  });
  await page.clock.install({time: new Date(AT)});
  await mockBackends(page, MONITOR, PREMARKET_PLAN, AT);
  await page.route('**/api/news*', r => r.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify(NEWS)}));
  await page.setViewportSize({width: 1366, height: 768});
  await page.goto('/dashboard');
  await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 40_000});
  for (let i = 0; i < 3; i++) await page.clock.runFor(15_000);
  const {cls, shifts} = await page.evaluate(() => { const w = window as unknown as {__cls: number; __shifts: string[]}; return {cls: w.__cls, shifts: w.__shifts}; });
  expect(cls, `layout shifts: ${shifts.join(' | ')}`).toBeLessThanOrEqual(0.001);
});
