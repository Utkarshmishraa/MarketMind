import {test, expect, type Page} from './support/test';
import {BASE_URL} from './support/env';
import {LAYOUT} from '../../lib/ui-layout.js';
import {SHELL_NOW, mockShell} from './support/shell-fixtures';
import {BOARD_AI_OFF, BOARD_AI_ON} from './support/ops-board-fixture';

// T-1403 P7 (T-1394 section 6.6): News › India and News › World on the one-layout template (Knowledge: t1394-ai.spec.ts).
// SIMULATED feed and operations board, fixed clock (Fri 23 Oct 2026 12:03 IST), layout numbers from the one config.
// Ports the behaviour of news-labels (T-807/T-664), t1097-news-defaults and t1223-news-under-ai. Fails on the old page:
// a filter row, a Feed status card with its counts and one scrolling column of story cards, no KPI strip, a Region
// select instead of India / World tabs. FUNCTIONAL: KPIs from the stories, one story per card with its source labels,
// newest first (undated last, two India-effect stories pinned), the India default of NSE-linked stories, the World tab,
// stored headlines while AI is off. UX: one screen, no shift, at most LAYOUT.maxCards cards.
const iso = (msAgo: number) => new Date(SHELL_NOW.getTime() - msAgo).toISOString();
const story = (id: string, title: string, msAgo: number | null, extra: Record<string, unknown> = {}) => ({id, title, url: `https://publisher.test/${id}`,
  source: 'Wire | Publisher', ...(msAgo === null ? {} : {publishedAt: iso(msAgo)}), region: 'IN', verification: {sourceCount: 1}, ...extra});
const FEED = {
  items: [
    story('rates', 'Rates and currency update (fixture)', 20 * 60_000, {source: 'Google News RSS | The Economic Times', description: 'A news report used to verify visible source labels.',
      tickers: ['RELIANCE'], indiaImpact: [{channel: 'Rates / currency / capital flows', interpretation: 'Global rates may affect the rupee and foreign flows.'}], verification: {sourceCount: 3}}),
    story('bank', 'Bank results beat estimates (fixture)', 50 * 60_000, {tickers: ['SBIN']}),
    story('old', 'Older India report (fixture)', 26 * 3600_000, {tickers: ['INFY']}),
    story('undated', 'Undated India report (fixture)', null, {tickers: ['TCS']}),
    story('plain', 'India story with no stock (fixture)', 30 * 60_000),
    story('global', 'Global markets steady (fixture)', 3 * 3600_000, {region: 'Global'}),
    story('oil', 'Oil inventories (fixture)', 2 * 3600_000, {region: 'Global'}),
  ],
  total: 7, page: {hasMore: false, nextOffset: null},
  ingestion: {sourceCount: 4, activeSources: 7, sourcesCompleted: 7, refreshing: false}, fetchedAt: iso(60_000),
};

async function open(page: Page, path: string, {size = LAYOUT.viewports.laptop, board = BOARD_AI_ON as unknown, feed = FEED,
  onNewsRead, setClock = true, session}: {size?: {w: number; h: number}; board?: unknown; feed?: unknown; onNewsRead?: () => void; setClock?: boolean; session?: unknown} = {}) {
  await page.setViewportSize({width: size.w, height: size.h});
  if (setClock) await page.clock.setFixedTime(SHELL_NOW);
  await mockShell(page, {session});
  const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});
  await page.route('**/api/operations/board', route => route.fulfill(json(board)));
  await page.route(u => /\/(api|mia-backend\/server)\/news$/.test(u.pathname), route => { onNewsRead?.(); return route.fulfill(json(feed)); });
  await page.addInitScript(() => {
    (window as any).__cls = 0;
    new PerformanceObserver(l => { for (const e of l.getEntries() as any[]) if (!e.hadRecentInput) (window as any).__cls += e.value; }).observe({type: 'layout-shift', buffered: true});
  });
  await page.goto(path);
  await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 30_000});
}
const titles = (page: Page) => page.locator('[data-testid="news-story"] a').allTextContents();

test('T-1474 News › verified closed session labels the last feed read as history, not stale', async ({page}) => {
  await open(page, '/news', {session: {mode: 'CLOSED', session: 'CLOSED', calendar_verified: true, label: 'Closed'}});
  await expect(page.locator('.ui-kpi[data-kpi="newest"] .ui-kpi-age')).toHaveText(/Closed ·/);
  await expect(page.locator('.ui-kpi[data-age="stale"]')).toHaveCount(0);
});

test('T-1792 newest-story age advances while the feed is idle', async ({page}) => {
  await page.clock.install({time: SHELL_NOW});
  const feed = {...FEED, items: FEED.items.map((item, i) => i === 0 ? {...item, publishedAt: iso(19 * 60_000 + 29_000)} : item)};
  let reads = 0;
  await open(page, '/news', {feed, onNewsRead: () => { reads += 1; }, setClock: false});
  await expect(page.locator('[data-kpi="newest"] .ui-kpi-value')).toHaveText('19min ago');
  const readsBeforeAgeUpdate = reads;

  await page.clock.runFor(31_000);

  await expect(page.locator('[data-kpi="newest"] .ui-kpi-value')).toHaveText('20min ago');
  expect(reads).toBe(readsBeforeAgeUpdate);
});

for (const [size, bp] of [[LAYOUT.viewports.laptop, '1366'], [LAYOUT.viewports.desktop, '1920']] as const) {
  test(`T-1403 News › India at ${size.w}x${size.h}: KPIs from the stories, one story per card, one screen, no shift`, async ({page}) => {
    await open(page, '/news', {size});
    await expect(page.getByTestId('page-tabs').getByRole('link', {name: 'India'})).toHaveAttribute('aria-current', 'page');
    await expect(page.getByTestId('page-tabs').getByRole('link', {name: 'World'})).toHaveAttribute('href', '/news?tab=world');
    await expect(page.locator('.ui-kpi:not([data-kpi-hidden])')).toHaveCount(LAYOUT.bp[bp].kpis);
    await expect(page.locator('[data-kpi="today"]')).toContainText('3');        // India stories published today (one is from yesterday, one undated)
    await expect(page.locator('[data-kpi="today"]')).toContainText('+3 in 1 h');
    await expect(page.locator('[data-kpi="stocks"]')).toContainText('RELIANCE, SBIN');
    await expect(page.locator('[data-kpi="newest"]')).toContainText('20');
    await expect(page.locator('[data-kpi="newest"] .ui-kpi-age')).toHaveText('');   // T-1445: fresh = no ticking age (was '1 min')
    await expect(page.locator('[data-kpi="newest"]')).toHaveAttribute('title', /updated \d\d:\d\d:\d\d/);
    await expect(page.locator('[data-kpi="outlets"]')).toContainText('3 on the top story');
    await expect(page.getByLabel('NSE-linked stories')).toBeChecked();   // T-1097: India + NSE-linked by default
    // pinned India-effect story first, then newest first, undated last; the story with no stock is filtered out
    expect(await titles(page)).toEqual(['Rates and currency update (fixture)', 'Bank results beat estimates (fixture)', 'Older India report (fixture)', 'Undated India report (fixture)']);
    expect(await page.locator('.ui-card').count()).toBeLessThanOrEqual(LAYOUT.maxCards);
    const f = await page.evaluate(() => ({scroll: document.scrollingElement!.scrollHeight > innerHeight + 1, cls: (window as any).__cls as number,
      cut: [...document.querySelectorAll<HTMLElement>('.ui-kpi:not([data-kpi-hidden]) .ui-kpi-value')].filter(e => e.scrollWidth > e.clientWidth + 1).map(e => e.textContent)}));
    expect(f.scroll, 'nothing scrolls the page').toBe(false);
    expect(f.cut, 'no KPI value is cut off').toEqual([]);
    expect(f.cls, 'no layout shift').toBeLessThanOrEqual(0.001);
    await expect(page.getByText('Feed status')).toHaveCount(0);   // the old Feed card: its state is the Feed KPI
  });
}

test('T-1403 News story labels: the feed, outlets as reported (not verification), keyword matches, India context in the drawer', async ({page}) => {
  await open(page, '/news');
  // T-1394 owner 23 Oct: a card lists many compact story rows (t1450-news-compact-rows.spec.ts); the pinned story is in the first
  const card = page.locator('[data-card^="stories-"]:has-text("Rates and currency update")').first();
  await expect(card.getByTestId('news-symbol-chip').filter({hasText: 'RELIANCE'})).toBeVisible();   // T-1485: a chip, no "mentions" text
  await expect(card).toContainText('The Economic Times');
  await expect(card).toContainText('Pinned');
  await card.locator('.ui-card-title').click();
  const drawer = page.locator('.ui-drawer');
  await expect(drawer).toHaveAttribute('data-open', 'true');
  await expect(drawer.getByText('Reported by 3 outlets (not fact verification)', {exact: true}).first()).toBeVisible();
  await expect(drawer.getByText(/MarketMind keyword rule · possible channel: Rates \/ currency \/ capital flows · not proven cause\./).first()).toBeVisible();
  await expect(drawer.getByRole('link', {name: 'Read original source'}).first()).toHaveAttribute('href', 'https://publisher.test/rates');
  await page.keyboard.press('Escape');
  await page.locator('[data-kpi="feed"]').click();
  await expect(drawer.getByTestId('news-feed-state')).toHaveAttribute('data-ai', 'on');
  await expect(drawer).toContainText('4 of 7 feeds responded');
});

test('T-1403 News › World shows the global stories, newest first; unticking NSE-linked shows every India story', async ({page}) => {
  await open(page, '/news?tab=world');
  await expect(page.getByTestId('page-tabs').getByRole('link', {name: 'World'})).toHaveAttribute('aria-current', 'page');
  await expect(page.getByLabel('NSE-linked stories')).not.toBeChecked();
  expect(await titles(page)).toEqual(['Oil inventories (fixture)', 'Global markets steady (fixture)']);
  await page.goto('/news');
  await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 30_000});
  await page.getByLabel('NSE-linked stories').uncheck();
  await expect.poll(() => titles(page)).toContain('India story with no stock (fixture)');
  await page.getByLabel('Search headlines').fill('bank');
  await expect.poll(() => titles(page)).toEqual(['Bank results beat estimates (fixture)']);
});

test('T-1403 while AI is off the stored headlines show and the Feed KPI says so; old links land on News', async ({page}) => {
  await open(page, '/news', {board: BOARD_AI_OFF});
  await expect(page.locator('[data-kpi="feed"]')).toContainText('Stored');
  await expect(page.locator('[data-kpi="feed"]')).toHaveAttribute('data-state', 'act');
  await expect(page.locator('[data-testid="news-story"]').first()).toBeVisible();
  await page.locator('[data-kpi="feed"]').click();
  await expect(page.locator('.ui-drawer').getByTestId('news-feed-state')).toHaveAttribute('data-ai', 'off');
  await expect(page.locator('.ui-drawer')).toContainText('AI is off: start it on System');
  await page.goto('/ai/news');
  await expect(page).toHaveURL(/\/news$/);
  await expect(page).toHaveTitle('News · MarketMind');
});

async function openHoldingAnalysis(page: Page, board: unknown) {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.install({time: SHELL_NOW});
  await mockShell(page);
  const base = new URL(BASE_URL);
  await page.route('**/*', async route => {
    const url = new URL(route.request().url());
    if (url.origin === base.origin && !url.pathname.startsWith('/api/') && !url.pathname.startsWith('/mia-backend/')) return route.continue();
    if (route.request().method() !== 'GET') return route.abort();
    if (url.pathname.endsWith('/api/operations/board')) return route.fulfill({json: board});
    if (url.pathname.endsWith('/broker/kite/status')) return route.fulfill({json: {connected: true}});
    if (url.pathname.endsWith('/zerodha/holdings/manual')) return route.fulfill({json: {rows: [
      {id: 'holding-1', instrument: 'RELIANCE', qty: 3, avgCost: 100, ltp: 125, invested: 300, curVal: 375, pnl: 75, netChg: 25, dayChg: 1.25},
    ], count: 1, rupees: true}});
    if (url.pathname.endsWith('/zerodha/holdings')) return route.fulfill({json: []});
    if (url.pathname.endsWith('/zerodha/live-prices')) return route.fulfill({json: {items: []}});
    if (url.pathname.endsWith('/zerodha/holdings/RELIANCE/analysis')) return route.fulfill({status: 503, json: {detail: 'analysis store did not answer'}});
    return route.fulfill({status: 503, json: {detail: 'T-1873 fixture: endpoint not used'}});
  });
  const boardResponse = page.waitForResponse(response => response.url().includes('/api/operations/board'));
  await page.goto('/portfolio');
  await boardResponse;
  // A naturally sized page may show every row without an overflow footer; its title always opens the details.
  await page.locator('[data-card="imported"] .ui-card-title').click();
  await page.locator('.ui-drawer').getByRole('button', {name: 'Analyze RELIANCE', exact: true}).click();
}

test('T-1873 Holdings explains when AI is off', async ({page}) => {
  await openHoldingAnalysis(page, BOARD_AI_OFF);
  await expect(page.getByText('AI is off: start it on System', {exact: true})).toBeVisible();
  await expect(page.getByText(/Make sure the AI server is running/)).toHaveCount(0);
});

test('T-1873 Holdings keeps a real analysis-read failure reason when AI is on', async ({page}) => {
  await openHoldingAnalysis(page, BOARD_AI_ON);
  await expect(page.getByText('Could not load analysis: analysis store did not answer', {exact: true})).toBeVisible();
  await expect(page.getByText('AI is off: start it on System', {exact: true})).toHaveCount(0);
});
