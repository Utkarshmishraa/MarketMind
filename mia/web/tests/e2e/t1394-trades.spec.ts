import {test, expect, type Page} from './support/test';
import {LAYOUT} from '../../lib/ui-layout.js';
import {NOW, POSITIONS, mockTrades} from './support/trades-fixtures';

// T-1402 (T-1394 spec 6.3; owner froze the one layout 22 Oct ~20:50): Trades › Today / History and Trades › Holdings on
// the one-layout template. SIMULATED backends (support/trades-fixtures), fixed clock, layout numbers from
// mia/config/ui/layout.json. FUNCTIONAL: the six KPIs from the Tracker day block / risk-day with ages, the list column
// (open trades money at risk first, closed today), the selected trade's cards, every feature of the old page reachable
// (feature inventory TRD-xx / PORT-xx). UX: nothing scrolls the page at 1366x768, 1920x1080 and 1280x720; every open
// trade is visible in the list at 1366; open risk, Kite cash and index prices are not repeated on the page (Market panel /
// Holdings). Fails on the old page: no ui-page template, a 7-tile band with "Loss if every stop fills", Kite cash line.
const SIZES = [[1366, 768, '1366'], [1920, 1080, '1920']] as const;
const kpiIds = (page: Page) => page.locator('.ui-kpis [data-kpi]').evaluateAll(els => els.map(e => e.getAttribute('data-kpi')));

async function openTrades(page: Page, path = '/personal-trades', w = 1366, h = 768) {
  await page.clock.setFixedTime(NOW);
  await page.setViewportSize({width: w, height: h});
  await page.goto(path);
  await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 40_000});
}

/** Text of the page outside the Market panel and the Alert box (where index prices, session, Kite and open risk live). */
const pageText = (page: Page) => page.evaluate(() => (document.querySelector('[data-ui-page]') as HTMLElement).innerText);

for (const [w, h, bp] of SIZES) {
  test(`T-1402 Trades › Today at ${w}x${h}: KPI strip, list column and the selected trade's cards fill the screen, nothing scrolls`, async ({page}) => {
    await mockTrades(page);
    await openTrades(page, '/personal-trades', w, h);
    const layout = LAYOUT.bp[bp as '1366' | '1920'];
    expect(await kpiIds(page)).toEqual(['net', 'wonlost', 'open', 'broken', 'giveback', 'streak']);
    await expect(page.locator('.ui-kpis')).toHaveAttribute('data-kpi-visible', String(layout.kpis));
    // every visible KPI has a value and an age (or the reason in words)
    const kpis = await page.locator('.ui-kpis [data-kpi]:not([data-kpi-hidden])').evaluateAll(els => els.map(e => ({
      id: e.getAttribute('data-kpi'), value: e.querySelector('.ui-kpi-value')!.textContent, age: e.querySelector('.ui-kpi-age')!.textContent, state: e.getAttribute('data-age'), title: e.getAttribute('title') || ''})));
    for (const k of kpis) {
      expect(k.value, `${k.id} value`).not.toBe('');
      // T-1445: a fresh figure shows no age chip (its exact time "updated HH:MM:SS" is the tooltip); stale / closed show a coarse chip
      if (k.state === 'fresh') { expect(k.age, `${k.id} age`).toBe(''); expect(k.title, `${k.id} exact time`).toMatch(/updated \d\d:\d\d:\d\d/); }
      else expect(k.age, `${k.id} age`).toMatch(/^STALE · \d+ (min|h|d)$|^Closed · \d\d:\d\d$/);
    }
    expect(kpis.find(k => k.id === 'net')!.value).toBe('−₹7,159');   // T-2113: closed + open - charges
    expect(kpis.find(k => k.id === 'wonlost')!.value).toBe('1 / 1trades');
    const wonChange = page.locator('[data-kpi="wonlost"] .ui-kpi-change');
    await expect(wonChange).toHaveText('50 % won');
    expect(await wonChange.evaluate(el => el.getBoundingClientRect().width), 'Won / lost change text must have visible width').toBeGreaterThan(0);
    expect(kpis.find(k => k.id === 'open')!.value).toBe('2trades');
    expect(kpis.find(k => k.id === 'broken')!.value).toMatch(/^\dtrades$/);
    expect(kpis.find(k => k.id === 'giveback')!.value).toBe('₹9,870');
    // the card grid: LAYOUT.rows equal rows, at most LAYOUT.maxCards cards, the list column at its width
    await expect(page.locator('.ui-grid')).toHaveAttribute('data-grid-rows', String(LAYOUT.rows));
    await expect(page.locator('.ui-grid')).toHaveAttribute('data-grid-cols', String(layout.cols.list));
    const cards = await page.locator('.ui-grid > .ui-card').evaluateAll(els => els.map(e => e.getAttribute('data-card')));
    expect(cards.length).toBeLessThanOrEqual(LAYOUT.maxCards);
    expect(cards).toEqual(expect.arrayContaining(['now', 'stop', 'targets', 'plan', 'trade', 'events', 'basis']));
    const listW = await page.locator('.ui-list').evaluate(el => el.getBoundingClientRect().width);
    expect(Math.abs(listW - layout.list)).toBeLessThanOrEqual(1);
    // money at risk first: the trade with no stop heads Open now; both open trades are fully visible without scrolling
    const open = page.getByTestId('lane-open').getByTestId('trade-row');
    await expect(open).toHaveCount(2);
    await expect(open.first()).toContainText('AXISBANK');
    const fit = await page.evaluate(() => {
      const list = document.querySelector('.ui-list')!.getBoundingClientRect();
      const rows = [...document.querySelectorAll('[data-testid="lane-open"] [data-testid="trade-row"]')].map(r => r.getBoundingClientRect());
      const se = document.scrollingElement!;
      return {rowsIn: rows.every(r => r.top >= list.top && r.bottom <= list.bottom), pageScroll: se.scrollHeight > se.clientHeight + 1 || se.scrollWidth > se.clientWidth + 1};
    });
    expect(fit.rowsIn, 'every open trade visible in the list').toBe(true);
    expect(fit.pageScroll, 'the page itself never scrolls').toBe(false);
  });
}

test('T-1402 Trades at 1280x720 (degrades from the 1366 design): the list keeps its width, both open trades and the cards fit', async ({page}) => {
  await mockTrades(page);
  await openTrades(page, '/personal-trades', 1280, 720);
  const f = await page.evaluate(() => {
    const list = document.querySelector('.ui-list')!.getBoundingClientRect();
    const rows = [...document.querySelectorAll('[data-testid="lane-open"] [data-testid="trade-row"]')].map(r => r.getBoundingClientRect());
    const grid = document.querySelector('.ui-grid')!.getBoundingClientRect();
    const cut = [...document.querySelectorAll('.ui-kpi-value')].filter(e => (e as HTMLElement).scrollWidth > (e as HTMLElement).clientWidth + 1).map(e => e.textContent);
    const se = document.scrollingElement!;
    return {rowsIn: rows.length === 2 && rows.every(r => r.bottom <= list.bottom), gridW: grid.width, pageScroll: se.scrollHeight > se.clientHeight + 1 || se.scrollWidth > se.clientWidth + 1, cut};
  });
  expect(f.rowsIn).toBe(true);
  expect(f.gridW, 'two card columns of at least 200 px').toBeGreaterThanOrEqual(400);
  expect(f.pageScroll).toBe(false);
  expect(f.cut, 'no KPI value is cut off').toEqual([]);
});

test('T-1402 one fact, one place: no open risk, Kite cash, index price or session on the Trades page (Market panel has them)', async ({page}) => {
  await mockTrades(page);
  await openTrades(page);
  const text = await pageText(page);
  expect(text).not.toMatch(/Loss if every stop fills|16,394|Kite cash|87,119|22,687\.65|NIFTY 50|IN SESSION|SHADOW/);
  await expect(page.getByTestId('market-panel').getByTestId('market-open-risk')).toHaveText('Open 3 · risk ₹16,394 at stops');
  // the old 7-tile day band and its fold toggle are gone (the KPI strip replaces them)
  await expect(page.getByTestId('band-toggle')).toHaveCount(0);
  await expect(page.getByTestId('strip-risk')).toHaveCount(0);
});

test('T-1402 KPIs open the drawer with their basis: Net today shows gross, charges and the breakdown', async ({page}) => {
  await mockTrades(page);
  await openTrades(page);
  await page.locator('[data-kpi="net"]').click();
  const drawer = page.locator('.ui-drawer[data-open="true"]');
  await expect(drawer).toHaveAttribute('data-drawer', 'kpi:net');
  await expect(drawer.getByTestId('net-today-detail')).toContainText('Charges paid today: Rs 139');
  await expect(drawer.getByTestId('charges-breakdown')).toContainText('brokerage');
  await page.keyboard.press('Escape');
  await expect(page.locator('.ui-drawer[data-open="true"]')).toHaveCount(0);
});

test('T-1910 Given back explains kept gains, recent exits and the day history', async ({page}) => {
  await mockTrades(page, {positions: {...POSITIONS, day: {
    ...POSITIONS.day, peak_realised_net: 5000, given_back_from_peak: 4000,
    entries_since_peak: 3, minutes_since_last_exit: 4.8,
    reentry_record: {within_5_minutes: 7, wins: 1},
    gave_back_days: [{day: '2026-10-22', peak_realised_net: 5000, given_back_from_peak: 4000}],
  }}});
  await openTrades(page);
  await page.locator('[data-kpi="giveback"]').click();
  const detail = page.locator('.ui-drawer[data-open="true"] [data-testid="keep-gains"]');
  await expect(detail.getByTestId('keep-today-line')).toContainText('Kept today ₹1,000 of the ₹5,000 best result');
  await expect(detail.getByTestId('just-exited-card')).toContainText('Re-entries within 5 minutes: 1 of 7 won.');
  await expect(detail.getByTestId('gave-back-history')).toContainText('2026-10-22: kept ₹1,000 of ₹5,000');
});

test('T-1402 every Trades feature of the old page is reachable (inventory TRD-xx)', async ({page}) => {
  await mockTrades(page);
  await openTrades(page);
  // TRD-14 Sync now, TRD-16/17 fills and live-prices pills, TRD-18 reconcile pill + breakdown
  await expect(page.locator('[data-control="sync"]')).toHaveText('Sync now');
  await expect(page.getByTestId('fills-sync')).toContainText('fills');
  await page.getByTestId('reconcile-state').click();
  await expect(page.getByTestId('reconcile-breakdown')).toBeVisible();
  await page.keyboard.press('Escape');
  // TRD-13 the two red chips filter the list
  await page.locator('[data-filter="nostop"]').click();
  await expect(page.getByTestId('lane-open').getByTestId('trade-row')).toHaveCount(1);
  await page.locator('[data-filter="nostop"]').click();
  // TRD-27 Set my stop on the trade with no stop (selected first: money at risk first)
  await expect(page.getByTestId('trade-head')).toContainText('AXISBANK');
  await expect(page.locator('[data-card="stop"]').getByTestId('set-stop')).toBeVisible();
  // TRD-29 chart link (F), TRD-30 Copy Kite symbol, TRD-37 Why am I seeing this?
  const head = page.getByTestId('trade-head');
  await expect(head.locator('[data-chart-link="true"]')).toHaveAttribute('href', '/chart?symbol=AXISBANK');
  await expect(head.getByRole('button', {name: /copy/i})).toHaveCount(1);
  await head.getByRole('button', {name: 'Why am I seeing this?'}).click();
  await expect(head.getByRole('note')).not.toBeEmpty();
  // TRD-26/28/31/33: the cards hold the summary, ladder, GTT, fills, events and the P&L contract
  await page.getByTestId('lane-open').getByTestId('trade-row').filter({hasText: 'KALYANKJIL'}).click();
  await expect(page.locator('[data-card="plan"]')).toContainText('Broker GTT');
  await expect(page.locator('[data-card="targets"]').getByTestId('price-ladder')).toBeVisible();
  await page.locator('[data-card="basis"] .ui-card-title').click();
  // T-1433: the contract figures sit behind "More" (the card's short sentences come first)
  await expect(page.locator('.ui-drawer[data-open="true"]').getByTestId('pnl-contract')).toBeHidden();
  await page.locator('.ui-drawer[data-open="true"] summary', {hasText: 'More'}).click();
  await expect(page.locator('.ui-drawer[data-open="true"]').getByTestId('pnl-contract')).toBeVisible();
  await expect(page.locator('.ui-drawer[data-open="true"]').getByTestId('pt-glossary')).toBeVisible();
  await page.keyboard.press('Escape');
  // closed today in the list, with its outcome (T-1472: part of the "Result and outcome" card beside Targets & stop)
  await page.getByTestId('lane-closed-today').getByTestId('trade-row').first().click();
  await expect(page.locator('[data-card="now"]').getByTestId('rule-tally')).toBeVisible();
  // the header tabs: Today · History · Holdings
  const tabs = page.getByTestId('shell-header').getByTestId('page-tabs');
  await expect(tabs.getByRole('link')).toHaveText(['Today', 'History', 'Holdings']);
  await expect(tabs.getByRole('link', {name: 'Today'})).toHaveAttribute('aria-current', 'page');
});

test('T-1525 a closed trade shows the Tracker\'s own rule review: its broken check, chip, tally and the KPI count', async ({page}) => {
  // The fixture's C1 review says the exit went past the stop (its fills carry no exit_slip): the page shows the Tracker's
  // check as sent. The old page re-judged the rules from the fills and config and called C1 kept.
  await mockTrades(page);
  await openTrades(page);
  await expect(page.locator('.ui-kpis [data-kpi="broken"] .ui-kpi-value')).toHaveText('1trades');
  const row = page.getByTestId('lane-closed-today').getByTestId('trade-row').filter({hasText: 'FEDERALBNK OCT 201 CE'});
  await expect(row).toContainText('RULE BROKEN');
  await row.click();
  await expect(page.locator('[data-card="now"]').getByTestId('rule-tally')).toHaveText('You kept 3 rules and broke 1 (exit at or before the stop); 1 could not be checked.');
  const other = page.getByTestId('lane-closed-today').getByTestId('trade-row').filter({hasText: 'FEDERALBNK OCT 200 CE'});
  await expect(other).toContainText('KEPT RULES');
});

test('T-1402 deep link ?trade= opens that trade (TRD-38)', async ({page}) => {
  await mockTrades(page);
  await openTrades(page, '/personal-trades?trade=O1');
  await expect(page.getByTestId('trade-head')).toContainText('KALYANKJIL');
});

test('T-1402 Trades › History: range, earlier trades, Performance and Journal and import (TRD-21/22/34/35/36)', async ({page}) => {
  await mockTrades(page);
  await openTrades(page, '/personal-trades?tab=history');
  await expect(page.getByTestId('shell-header').getByTestId('page-tabs').getByRole('link', {name: 'History'})).toHaveAttribute('aria-current', 'page');
  await expect(page.getByTestId('range').locator('input[type="date"]')).toHaveCount(2);
  await expect(page.locator('.ui-list').getByTestId('trade-row')).toHaveCount(4);
  await page.getByTestId('history-views').getByRole('button', {name: 'Performance'}).click();
  await expect(page.getByTestId('history-performance')).toBeVisible();
  await page.getByTestId('history-views').getByRole('button', {name: 'Journal and import'}).click();
  await expect(page.getByTestId('history-journal')).toContainText(/tradebook/i);
  await page.locator('.ui-list').getByTestId('trade-row').last().click();
  await expect(page.locator('[data-card="now"]').getByTestId('rule-tally')).toBeVisible();   // T-1472: the outcome is in the result card
});

test('T-1402 Trades › Holdings: six KPIs (value, P&L, today, count, cash, imported) and one card per Kite holding; controls kept', async ({page}) => {
  await mockTrades(page);
  await page.clock.setFixedTime(NOW);
  await page.setViewportSize({width: 1366, height: 768});
  await page.goto('/portfolio');
  await expect(page.locator('.ui-kpis [data-kpi="value"] .ui-kpi-value')).toHaveText('₹62,375', {timeout: 40_000});
  expect(await kpiIds(page)).toEqual(['value', 'pnl', 'today', 'count', 'cash', 'imported']);
  await expect(page.locator('[data-kpi="pnl"] .ui-kpi-value')).toHaveText('−₹1.78 L');
  await expect(page.locator('[data-kpi="count"] .ui-kpi-value')).toHaveText('2stocks');
  await expect(page.locator('[data-kpi="imported"] .ui-kpi-value')).toHaveText('0stocks');
  // Cash is the 5th KPI here (one place; it left the Trades band)
  await expect(page.locator('[data-kpi="cash"] .ui-kpi-value')).toHaveText('₹87,119');
  await expect(page.locator('[data-card^="h-SHIPWAVES"]')).toContainText('20000 shares');
  await expect(page.locator('[data-card="kite"]').getByTestId('kite-allocation')).toBeVisible();
  // PORT-04..12 the imported list keeps upload, add, the empty prompt; PORT-15 Run Insights; PORT-17 summary
  const imported = page.locator('[data-card="imported"]');
  await expect(imported.getByRole('button', {name: /Upload CSV/})).toHaveCount(1);
  await expect(imported.getByRole('button', {name: /Add Stock/})).toHaveCount(1);
  await expect(imported.getByTestId('portfolio-empty-import')).toBeVisible();
  // T-1576: with nothing imported, Imported list / Insights / summary take one row each, so at 1366 (12 cells) every card
  // has its own slot: Insights is a card (it was listed in a "More" card) and nothing is hidden behind More
  await expect(page.locator('[data-card="insights"]')).toContainText('Add or upload holdings in the Imported list');
  await expect(page.locator('[data-card="more"]')).toHaveCount(0);
  await expect(page.locator('[data-card="summary"]')).toBeVisible();
  // PORT-02 the P&L contract block left Holdings (one place: Trades "How the money is counted")
  await expect(page.getByTestId('portfolio-pnl-contract')).toHaveCount(0);
  await expect(page.getByTestId('shell-header').getByTestId('page-tabs').getByRole('link', {name: 'Holdings'})).toHaveAttribute('aria-current', 'page');
  const se = await page.evaluate(() => document.scrollingElement!.scrollHeight > document.scrollingElement!.clientHeight + 1);
  expect(se, 'the page never scrolls').toBe(false);
  await page.setViewportSize({width: 1920, height: 1080});
  await expect(page.locator('[data-card="insights"]')).toContainText('Add or upload holdings');
});

test('T-1402 Trades: no layout shift on load and across polls (CLS 0)', async ({page}) => {
  await mockTrades(page);
  await page.addInitScript(() => {
    const w = window as unknown as {__cls: number; __shifts: string[]};
    w.__cls = 0; w.__shifts = [];
    new PerformanceObserver(list => {
      for (const e of list.getEntries() as unknown as {value: number; hadRecentInput: boolean; sources?: {node?: Element}[]}[]) {
        if (e.hadRecentInput) continue;
        w.__cls += e.value;
        w.__shifts.push(`${e.value.toFixed(4)}: ${(e.sources || []).map(x => x.node ? `${x.node.nodeName}.${(x.node as HTMLElement).className || ''}[${(x.node as HTMLElement).dataset?.testid || (x.node as HTMLElement).dataset?.card || ''}]` : '?').join(', ')}`);
      }
    }).observe({type: 'layout-shift', buffered: true});
  });
  await page.clock.install({time: NOW});
  await page.setViewportSize({width: 1366, height: 768});
  await page.goto('/personal-trades');
  await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 40_000});
  for (let i = 0; i < 3; i++) await page.clock.runFor(15_000);
  const {cls, shifts} = await page.evaluate(() => { const w = window as unknown as {__cls: number; __shifts: string[]}; return {cls: w.__cls, shifts: w.__shifts}; });
  expect(cls, `layout shifts: ${shifts.join(' | ')}`).toBeLessThanOrEqual(0.001);
});
