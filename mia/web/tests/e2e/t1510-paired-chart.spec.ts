import {test, expect, type Page, type Locator} from './support/test';
import {mockBackends, mockDeskList, openDeskRow} from './support/chart-fixtures';   // mockDeskList: t1309-style own mocks
import {NOW, OPEN_A, POSITIONS, mockTrades} from './support/trades-fixtures';
import {expectBelow, expectInside, viewport} from './support/layout-relations';

// T-1510 (owner 23 Oct 22:05: "chart should always show underlying and option charts together... a generic component";
// 22:10: "the charts level and timeframe are not getting synced properly"): the ONE paired chart on Charts and in the
// Contract quick view. SIMULATED candles only, every backend mocked, fixed clock. The candle mock answers like the server:
// Kite intervals only (interval=week is a 422), day candles at IST midnight, and an option can have minutes without a trade.
// Fails on the old code (reproduced 23 Oct on 943a9982): 1W left the option pane on "bad interval week"; a sparse option
// was drawn at 29.8 px per bar under a 16.4 px underlying (candles of one time not under each other) and no crosshair was
// shared; an option trade's underlying pane missed the trade's invalidation and sat BELOW the premium chart.

const DAY = 86400;
const midnight = (d: string) => Math.floor(Date.parse(`${d}T00:00:00+05:30`) / 1000);
const sessionDays = (end: string, n: number) => {
  const out: number[] = [];
  for (let t = midnight(end); out.length < n; t -= DAY) { const wd = new Date((t + 19800) * 1000).getUTCDay(); if (wd !== 0 && wd !== 6) out.unshift(t); }
  return out;
};
const STEP: Record<string, number> = {minute: 60, '5minute': 300, '15minute': 900, '60minute': 3600};

async function candleRoute(page: Page, {today, nowHm, sparse = false, asked = []}: {today: string; nowHm: string; sparse?: boolean; asked?: string[]}) {
  await page.route('**/zerodha/candles/history*', route => {
    const q = new URL(route.request().url()).searchParams;
    asked.push(route.request().url());
    const symbol = q.get('symbol') || 'NIFTY', interval = q.get('interval') || '5minute', range = q.get('range') || '1D';
    const option = /\d(CE|PE)$/.test(symbol) || /PESIM$/.test(symbol);
    if (![...Object.keys(STEP), 'day'].includes(interval)) return route.fulfill({status: 422, contentType: 'application/json', body: JSON.stringify({detail: `bad interval ${interval}`})});
    const base = option ? 112 : 25080;
    let times: number[] = [];
    if (interval === 'day') times = sessionDays(today, range === '5D' ? 5 : 70);
    else if (range !== 'MAX') {
      const open = Math.floor(Date.parse(`${today}T09:15:00+05:30`) / 1000), end = Math.floor(Date.parse(`${today}T${nowHm}:00+05:30`) / 1000);
      for (let t = open; t <= end && t < open + 375 * 60; t += STEP[interval]) times.push(t);
      if (option && sparse) times = times.filter((_, i, all) => i % 3 !== 1 || i === all.length - 1);   // no trade in every third bar
    }
    const candles = times.map((time, i) => ({time, open: base + i, high: base + i + 2, low: base + i - 2, close: base + i + 1, volume: 100 + i}));
    return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({symbol, source: 'fixture', is_index: !option && symbol.includes('NIFTY'),
      candles, levels: option ? {} : {pdh: 25201, pdl: 25061}})});
  });
}

const pane = (page: Page | Locator, role: string) => page.getByTestId(`paired-chart-${role}`);
const canvasOf = (p: Locator) => p.locator('[data-visible-from], .liveChartCanvas').first();
async function paneState(p: Locator) {
  return {timeframe: await p.getAttribute('data-timeframe'), last: await p.getAttribute('data-last-bar'), count: Number(await p.getAttribute('data-candle-count')),
    bars: await p.getAttribute('data-bars'), levels: await p.getAttribute('data-level-keys')};
}
async function openOptionIdea(page: Page) {
  await page.goto('/chart');
  await expect(page.getByTestId('chart')).toBeVisible({timeout: 60_000});
  await openDeskRow(page, 'NIFTY 13th w OCT 25200 CE');   // the idea's row in the Desk list (Ready to take)
  await expect(page.getByTestId('paired-chart')).toHaveAttribute('data-mode', 'pair');
}
async function expectAligned(page: Page) {
  const under = pane(page, 'underlying'), contract = pane(page, 'contract');
  await expect.poll(async () => {
    const [a, b] = [await paneState(under), await paneState(contract)];
    return {sameTimeframe: a.timeframe === b.timeframe, sameLast: Boolean(a.last) && a.last === b.last, sameBars: Boolean(a.bars) && a.bars === b.bars, both: a.count > 0 && b.count > 0};
  }, {timeout: 20_000}).toEqual({sameTimeframe: true, sameLast: true, sameBars: true, both: true});
  // the same bar spacing and the same bar-index window on both canvases (both carry the same bar times): a candle stands
  // under the underlying's candle of its time
  await expect.poll(async () => {
    const a = await canvasOf(under).evaluate(e => ({...(e as HTMLElement).dataset}));
    const b = await canvasOf(contract).evaluate(e => ({...(e as HTMLElement).dataset}));
    return Boolean(a.barSpacing && a.logicalFrom) && a.barSpacing === b.barSpacing && a.logicalFrom === b.logicalFrom && a.logicalTo === b.logicalTo;
  }, {timeout: 20_000}).toBe(true);
}
async function hoverSync(page: Page, from: Locator, to: Locator) {
  // T-2141 made the main container the page's one scroller: picking the idea in the rail scrolls the page, so the pane
  // is brought into view first, as a trader scrolls to it (the mouse cannot hover a pane above the viewport)
  await canvasOf(from).scrollIntoViewIfNeeded();
  const box = (await canvasOf(from).boundingBox())!;
  await page.mouse.move(box.x + box.width * 0.6, box.y + box.height * 0.5);
  await expect.poll(async () => {
    const a = await canvasOf(from).getAttribute('data-hover-time'), b = await canvasOf(to).getAttribute('data-hover-time');
    return Boolean(a) && a === b;
  }, {message: 'hovering one pane puts the other pane on the same candle time'}).toBe(true);
  await page.mouse.move(box.x - 40, box.y - 40);   // leaving clears both
  await expect(canvasOf(to)).not.toHaveAttribute('data-hover-time', /.+/);
}

test.describe('T-1510 Charts: an option idea', () => {
  test('underlying on top, option below; sparse option bars aligned; one crosshair; one timeframe through 5m, 15m, 1W and back', async ({page}) => {
    await page.setViewportSize({width: 1366, height: 768});
    await page.clock.setFixedTime(new Date('2026-10-08T11:41:58+05:30'));
    await mockBackends(page);
    await candleRoute(page, {today: '2026-10-08', nowHm: '11:41', sparse: true});
    await openOptionIdea(page);
    const under = pane(page, 'underlying'), contract = pane(page, 'contract');
    await expectBelow(contract, under, 'the option chart under the underlying chart');
    await expect(under.getByRole('heading')).toContainText('NIFTY 50 · underlying');
    await expect(contract.getByRole('heading')).toContainText('NIFTY 13th w OCT 25200 CE (fixture) · suggested option');
    await expectAligned(page);
    await hoverSync(page, under, contract);
    await hoverSync(page, contract, under);
    const levels0 = {u: (await paneState(under)).levels, c: (await paneState(contract)).levels};
    expect(levels0.u).toContain('INVALIDATION 25,110@25110');   // the idea's underlying level on the underlying pane

    for (const timeframe of ['15minute', 'week', '5minute']) {
      await page.getByTestId('live-chart-timeframe').selectOption(timeframe);
      await expect(under).toHaveAttribute('data-timeframe', timeframe);
      await expect(contract).toHaveAttribute('data-timeframe', timeframe);
      await expectAligned(page);
      await expect(under.getByTestId('paired-chart-meta')).not.toContainText('unavailable');   // the pane that reads its own candles
    }
    // back on 5m the same idea lines, once each: nothing stale from 15m / 1W, nothing missing
    const keys = (s: string | null) => (s || '').split('|').filter(k => /INVALIDATION|ENTRY|STOP|T\d|TRIGGER/.test(k));
    expect(keys((await paneState(under)).levels)).toEqual(keys(levels0.u));
    expect(keys((await paneState(contract)).levels)).toEqual(keys(levels0.c));
  });
});

test('T-1510 Charts: an option trade shows its underlying on top with the trade invalidation, MIA vs YOUR lines on the premium', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date('2026-10-08T11:41:58+05:30'));
  await mockBackends(page);
  await candleRoute(page, {today: '2026-10-08', nowHm: '11:41'});
  await page.goto('/chart');
  await expect(page.getByTestId('chart')).toBeVisible({timeout: 60_000});
  await openDeskRow(page, 'NIFTY 13th w OCT 25200 CE', 'desk-active');   // T-1510: your leg in the Desk list (My trades)
  const under = pane(page, 'underlying'), contract = pane(page, 'contract');
  await expect(page.getByTestId('paired-chart')).toHaveAttribute('data-mode', 'pair');
  await expect(under).toHaveAttribute('data-symbol', 'NIFTY');
  await expect(contract).toHaveAttribute('data-symbol', 'NIFTY26O1325200CE');
  await expectBelow(contract, under, 'the option chart under the underlying chart');
  await expect(under).toHaveAttribute('data-level-keys', /MIA INVALIDATION 25,110\.00 \(underlying points\)@25110/);
  await expect(contract).toHaveAttribute('data-level-keys', /MIA STOP AT ENTRY 108\.00@108/);
  await expect(contract).toHaveAttribute('data-level-keys', /YOUR OPEN AVG 118\.60/);
  await expect(contract).not.toHaveAttribute('data-level-keys', /\bMY /);   // nothing is "MY" any more: MIA's or YOURS
  await expect(page.getByRole('button', {name: 'Underlying', exact: true})).toHaveCount(0);   // the old Premium / Underlying switch is gone
  await expectAligned(page);
  for (const timeframe of ['15minute', '5minute']) {
    await page.getByTestId('live-chart-timeframe').selectOption(timeframe);
    await expectAligned(page);
    await expect(under).toHaveAttribute('data-level-keys', /MIA INVALIDATION 25,110\.00/);
  }
});

test('T-1510 Charts: a failing underlying read says so and offers Retry, then draws', async ({page}) => {
  test.setTimeout(90_000);
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date('2026-10-08T11:41:58+05:30'));
  await mockBackends(page);
  await candleRoute(page, {today: '2026-10-08', nowHm: '11:41'});
  let fail = true;
  await page.route('**/zerodha/candles/history*', route => {   // registered last: wins for NIFTY while `fail`
    const q = new URL(route.request().url()).searchParams;
    if (fail && q.get('symbol') === 'NIFTY') return route.fulfill({status: 503, contentType: 'application/json', body: JSON.stringify({detail: 'Zerodha session expired. Reconnect Kite in Settings.'})});
    return route.fallback();
  });
  await page.goto('/chart?trade=P1');
  const under = pane(page, 'underlying');
  await expect(under.getByRole('alert')).toContainText('NIFTY 50 chart unavailable: Zerodha session expired', {timeout: 40_000});
  fail = false;
  await under.getByTestId('paired-chart-retry').click();
  await expect.poll(async () => Number(await under.getAttribute('data-candle-count')), {timeout: 20_000}).toBeGreaterThan(0);
});

test('T-1510 quick view: an option shows its underlying on top in compact height, aligned and with one crosshair', async ({page}) => {
  await page.clock.setFixedTime(NOW);
  await page.setViewportSize({width: 1366, height: 768});
  await mockTrades(page, {positions: {...POSITIONS, items: [OPEN_A, ...POSITIONS.items.slice(1)]}});
  await candleRoute(page, {today: '2026-10-23', nowHm: '12:00', sparse: true});
  await page.route('**/api/orchestrator/ideas*', r => r.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({ideas: []})}));
  await page.goto('/personal-trades');
  await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 40_000});
  await page.getByTestId('trade-row').filter({hasText: 'KALYANKJIL'}).locator('[data-quick-view="name"]').click();
  const drawer = page.locator('.ui-drawer[data-drawer="quick-view"]');
  const chart = drawer.getByTestId('paired-chart');
  await expect(chart).toHaveAttribute('data-mode', 'pair');
  await expect(chart).toHaveAttribute('data-compact', 'true');
  const under = pane(drawer, 'underlying'), contract = pane(drawer, 'contract');
  await expect(under).toHaveAttribute('data-symbol', 'KALYANKJIL');
  await expect(contract).toHaveAttribute('data-symbol', 'KALYANKJILOCT530PESIM');
  await expectBelow(contract, under, 'the option chart under the underlying chart');
  await expect.poll(async () => {
    const [a, b] = [await paneState(under), await paneState(contract)];
    return a.count > 0 && b.count > 0 && Boolean(a.last) && a.last === b.last && a.bars === b.bars;
  }, {timeout: 20_000}).toBe(true);
  await expect(under).toHaveAttribute('data-level-keys', /MIA INVALIDATION 520\.00 \(underlying points\)@520/);
  const h = (await under.boundingBox())!.height;
  expect(h, 'compact panes').toBeLessThan(300);
  await hoverSync(page, under, contract);
  await expect(under.getByTestId('paired-chart-meta')).not.toContainText(/\d+ s ago/);   // T-1445: no ticking age
});

// T-1510 / T-2340 (owner 29 Oct 23:05: "options name is getting hidden on top ... the options to show hide trends and all
// others are sitting under one menu, it should be displayed as independent buttons"): the index picker and the search sit
// in one bar above the charts; every line and level is its own switch in one toolbar (no menu); each pane's title
// (contract and underlying) is never cut on a phone, a phone held sideways or a laptop. Fails on the old page: the switches
// sat in a More popover and the toolbar title was cut with an ellipsis at 1366 px.
async function expectTitlesWhole(page: Page, label: string) {
  const titles = page.getByTestId('paired-chart-title');
  await expect(titles).toHaveCount(2);
  for (const t of await titles.all()) {
    await t.scrollIntoViewIfNeeded();
    const m = await t.evaluate(el => {
      const r = el.getBoundingClientRect(), pane = el.closest('[data-pane]')!.getBoundingClientRect();
      return {text: el.textContent || '', cutX: el.scrollWidth > el.clientWidth + 1, cutY: el.scrollHeight > el.clientHeight + 1,
        inside: r.left >= pane.left - 0.5 && r.right <= pane.right + 0.5 && r.top >= pane.top - 0.5 && r.bottom <= pane.bottom + 0.5,
        inScreen: r.left >= -0.5 && r.right <= innerWidth + 0.5, style: getComputedStyle(el).textOverflow + '/' + getComputedStyle(el).whiteSpace};
    });
    expect(m.cutX || m.cutY, `${label}: "${m.text}" is cut`).toBe(false);
    expect(m.inside, `${label}: "${m.text}" stays inside its pane`).toBe(true);
    expect(m.inScreen, `${label}: "${m.text}" stays on the screen`).toBe(true);
    expect(m.style, `${label}: no ellipsis, the title wraps`).toBe('clip/normal');
  }
  await expect(titles.filter({hasText: 'NIFTY 13th w OCT 25200 CE'})).toContainText('on NIFTY 50');
  await expect(titles.filter({hasText: /^NIFTY 50/})).toContainText('underlying');
}

test('T-2340 the chart toolbar: pick bar on top, every switch a button with its state, pane titles never cut', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date('2026-10-08T11:41:58+05:30'));
  await mockBackends(page);
  await page.goto('/chart');
  await expect(page.locator('[data-shell="app"]:not([data-local="unknown"])')).toBeAttached({timeout: 30_000});
  await expect(page.getByTestId('paired-chart')).toHaveAttribute('data-mode', 'pair', {timeout: 60_000});
  const bar = page.getByTestId('live-chart-toolbar');
  const pick = page.getByTestId('chart-pick-bar');
  await expect(pick.getByRole('group', {name: 'Indices'}).getByRole('button')).toHaveText(['NIFTY 50', 'Bank NIFTY', 'Fin NIFTY', 'Midcap NIFTY']);
  await expect(pick.getByRole('searchbox', {name: 'Search stocks or options'})).toBeVisible();
  await expect(page.locator('nav[aria-label="Symbols"]').getByRole('searchbox')).toHaveCount(0);
  await expectBelow(page.getByTestId('live-chart-frame'), pick, 'the pick bar sits above the charts');
  for (const gone of ['live-chart-more-menu', 'live-chart-quick', 'live-chart-indicators-menu', 'live-chart-levels-menu']) await expect(page.getByTestId(gone)).toHaveCount(0);
  // a switch is pressed and released on its own, and it keeps its state for this viewer after a reload
  const trend = bar.getByRole('button', {name: 'Trend lines', exact: true});
  const rsi = bar.getByRole('button', {name: 'RSI 14', exact: true});
  await expect(trend).toHaveAttribute('aria-pressed', 'true');
  await expect(rsi).toHaveAttribute('aria-pressed', 'false');
  await trend.click();
  await rsi.click();
  await expect(trend).toHaveAttribute('aria-pressed', 'false');
  await expect(rsi).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByTestId('live-chart-frame')).toHaveAttribute('data-panes', '1');
  await page.reload();
  await expect(page.getByTestId('paired-chart')).toHaveAttribute('data-mode', 'pair', {timeout: 60_000});
  await expect(trend).toHaveAttribute('aria-pressed', 'false');
  await expect(rsi).toHaveAttribute('aria-pressed', 'true');
  await rsi.click();
  await trend.click();
  // picking 1W on a 1D range switches the range instead of refusing the timeframe
  await page.getByTestId('live-chart-timeframe').selectOption('week');
  await expect(page.getByTestId('live-chart-range')).toHaveValue('3M');
  await page.getByTestId('live-chart-timeframe').selectOption('15minute');
  await expectTitlesWhole(page, '1366x768');
  // a phone and a phone held sideways: the switches wrap inside the screen and the titles stay whole
  for (const [w, h] of [[384, 853], [800, 384]]) {
    await page.setViewportSize({width: w, height: h});
    await expectInside(page.getByTestId('live-chart-toggles'), viewport(page), `${w}x${h}: the switches end inside the screen`, 'x');
    await expectInside(pick, viewport(page), `${w}x${h}: the pick bar ends inside the screen`, 'x');
    await expectTitlesWhole(page, `${w}x${h}`);
  }
});
