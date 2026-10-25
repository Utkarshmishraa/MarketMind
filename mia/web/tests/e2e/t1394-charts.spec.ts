import {test, expect} from './support/test';
import {LAYOUT} from '../../lib/ui-layout.js';
import {AT, mockBackends} from './support/chart-fixtures';

// T-1403 P8 (T-1394 section 6.5): Charts on the one-layout template - the page's KPI strip over the chart workspace
// (picker rail, one toolbar, the chart, the context cards). SIMULATED trades, journal, ideas and candles
// (support/chart-fixtures), fixed clock (Thu 8 Oct 2026 11:41 IST), layout numbers from the one config. Fails on the old
// page: no KPI strip, a "Charts" page title row, the loading banner above the chart pushed it down when data arrived
// (CLS 0.51 live). FUNCTIONAL: Premium now with its age, To your stop / To Target 1 in rupees for the open position,
// Day range, Volume, Last candle; every tool the toolbar had (Range, Timeframe, Indicators, Levels, Show, Refresh).
// UX: one screen at 1366 and 1920, controls first, nothing moves when the data arrives, every "?" has a size.
for (const [size, bp] of [[LAYOUT.viewports.laptop, '1366'], [LAYOUT.viewports.desktop, '1920']] as const) {
  test(`T-1403 Charts at ${size.w}x${size.h}: KPI strip over the chart, levels in rupees, one screen, no shift`, async ({page}) => {
    await page.setViewportSize({width: size.w, height: size.h});
    await page.clock.setFixedTime(new Date(AT));
    await page.addInitScript(() => {
      (window as any).__cls = 0;
      new PerformanceObserver(l => { for (const e of l.getEntries() as any[]) if (!e.hadRecentInput) (window as any).__cls += e.value; }).observe({type: 'layout-shift', buffered: true});
    });
    await mockBackends(page);
    await page.goto('/chart');
    await page.getByTestId('live-chart-load').click();
    await expect(page.getByTestId('live-chart-toolbar').getByRole('heading', {level: 2, name: /NIFTY 13th w OCT 25200 CE/})).toBeVisible({timeout: 60_000});
    await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 30_000});
    await expect(page.locator('.ui-kpi:not([data-kpi-hidden])')).toHaveCount(LAYOUT.bp[bp].kpis);
    await expect(page.locator('[data-kpi="price"]')).toContainText('Premium now');
    await expect(page.locator('[data-kpi="price"] .ui-kpi-value')).not.toHaveText('Not available');
    await expect(page.getByRole('link', {name: 'Open in Trades', exact: true})).toBeVisible();
    await expect(page.getByRole('link', {name: 'Open in Personal trades', exact: true})).toHaveCount(0);
    // the open leg: BUY 130, stop now 112, Target 1 131.6 -> rupees for the 130 shown with a sign
    await expect(page.locator('[data-kpi="stop"]')).toContainText('-₹');
    await page.locator('[data-kpi="stop"]').click();
    await expect(page.locator('.ui-drawer')).toContainText(/Stop now 112(\.00)?; rupees for 130/);
    await page.keyboard.press('Escape');
    await page.locator('[data-kpi="t1"]').click();
    await expect(page.locator('.ui-drawer')).toContainText(/Target 1 131\.60?; rupees for 130/);
    await page.keyboard.press('Escape');
    await expect(page.locator('[data-kpi="range"] .ui-kpi-value')).not.toHaveText('Not available');
    // the old page title row is gone (the header names the page); every toolbar tool is still there, controls first
    await expect(page.getByRole('heading', {level: 1, name: 'Charts'})).toHaveClass(/ui-sr/);
    const order = await page.getByTestId('live-chart-toolbar').evaluate(t => [...t.querySelectorAll('[data-testid]')].map(e => e.getAttribute('data-testid')));
    // T-1510: timeframe, the quick switches, the price, then ONE More menu (range, other indicators and levels, refresh)
    expect(order.slice(0, 4)).toEqual(['live-chart-timeframe', 'live-chart-quick', 'live-chart-last-price', 'live-chart-more-menu']);
    await page.getByTestId('live-chart-more-menu').getByRole('button', {name: 'More chart settings'}).click();
    await expect(page.getByTestId('live-chart-toolbar').getByRole('button', {name: /Refresh|Loading/})).toBeVisible();
    // the KPI drawer explains a figure
    await page.locator('[data-kpi="range"]').click();
    await expect(page.locator('.ui-drawer')).toHaveAttribute('data-open', 'true');
    await expect(page.locator('.ui-drawer [data-fact="source"] dd')).toHaveText('Candles high / low');   // T-1512: a fact row
    await page.keyboard.press('Escape');
    const f = await page.evaluate(() => ({
      scroll: document.scrollingElement!.scrollHeight > innerHeight + 1,
      wide: document.documentElement.scrollWidth > innerWidth + 1,
      zero: [...document.querySelectorAll<HTMLElement>('button, [role="button"], .ui-q')].filter(e => /^\s*[?ⓘ]\s*$/.test(e.textContent || '') && e.offsetParent !== null)
        .filter(e => { const r = e.getBoundingClientRect(); return r.width < 1 || r.height < 1; }).map(e => e.outerHTML.slice(0, 80)),
      cls: (window as any).__cls as number,
    }));
    expect(f.scroll, 'nothing scrolls the page').toBe(false);
    expect(f.wide, 'no sideways scroll').toBe(false);
    expect(f.zero, 'no 0x0 "?" control').toEqual([]);
    // measured 0.012 on this fixture (was 0.09 here, 0.51 live): the rest is the second (underlying) pane of an option
    // trade drawing itself; the single-chart decision (spec 6.5 "one chart") removes it
    expect(f.cls, 'layout shift on load').toBeLessThanOrEqual(0.02);
  });
}

test('T-1281 Charts manual watch saves and reopens a chart on this browser only', async ({page}) => {
  await page.addInitScript(() => {
    if (!sessionStorage.getItem('t1281-manual-watch-clean')) {
      localStorage.removeItem('marketmind.chart.manual-watch.v1');
      sessionStorage.setItem('t1281-manual-watch-clean', '1');
    }
  });
  await page.clock.setFixedTime(new Date(AT));
  await mockBackends(page);
  await page.setViewportSize({width: LAYOUT.viewports.laptop.w, height: LAYOUT.viewports.laptop.h});
  await page.goto('/chart');
  const indices = page.locator('[data-rail="indices"]');
  await indices.getByRole('button', {name: 'Bank NIFTY'}).click();
  await page.getByRole('button', {name: 'Add current chart to manual watch'}).click();
  const watch = page.locator('[data-rail="manual-watch"]');
  await expect(watch.getByRole('button', {name: 'Bank NIFTY', exact: true})).toBeVisible();
  await expect(page.getByTestId('manual-watch-tools')).toContainText('watch only; never approval');
  await page.reload();
  await expect(page.locator('[data-rail="manual-watch"]').getByRole('button', {name: 'Bank NIFTY', exact: true})).toBeVisible();
  const reloadedWatch = page.locator('[data-rail="manual-watch"]');
  await reloadedWatch.getByRole('button', {name: 'Remove Bank NIFTY from manual watch'}).click();
  await expect(reloadedWatch).toContainText('No charts saved yet');
});

test('T-1281 Charts can manually watch a listed contract without treating it as an approval', async ({page}) => {
  await page.clock.setFixedTime(new Date(AT));
  await mockBackends(page);
  await page.setViewportSize({width: LAYOUT.viewports.laptop.w, height: LAYOUT.viewports.laptop.h});
  await page.goto('/chart?symbol=NIFTY26OCT25200CE&exchange=NFO');
  await expect(page.getByRole('heading', {level: 2, name: 'NIFTY26OCT25200CE'})).toBeVisible();
  await page.getByRole('button', {name: 'Add current chart to manual watch'}).click();
  const watch = page.locator('[data-rail="manual-watch"]');
  await expect(watch.getByRole('button', {name: 'NIFTY26OCT25200CE', exact: true})).toBeVisible();
  await expect(page.getByTestId('manual-watch-tools')).toContainText('watch only; never approval');
});

test('T-1281 Charts loads the option-alert workspace only when opened and shows the alert facts', async ({page}) => {
  let reads = 0;
  await page.clock.setFixedTime(new Date(AT));
  await mockBackends(page);
  await page.route('**/history/latest?limit=50', async route => {
    reads += 1;
    await route.fulfill({json: {items: [{decision: 'ALERT_CE', mode: 'PAPER', risk: {status: 'ALLOWED'}, decision_id: 'entry-1',
      created_at: '2026-10-08T06:11:00Z', trade_setup: {provider_symbol: 'NIFTY26OCT25200CE', display_name: 'NIFTY 25,200 CE', underlying: 'NIFTY',
        option_type: 'CE', strike: 25200, expiry: '2026-10-28', entry_trigger_level: 25210, underlying_invalidation: 25120}}]}});
  });
  await page.setViewportSize({width: LAYOUT.viewports.laptop.w, height: LAYOUT.viewports.laptop.h});
  await page.goto('/chart');
  await expect(page.getByTestId('chart-option-alert-disclosure').locator('summary')).toBeVisible();
  await expect(page.getByTestId('chart-option-alerts')).toHaveCount(0);
  expect(reads).toBe(0);
  await page.getByTestId('chart-option-alert-disclosure').locator('summary').click();
  const alerts = page.getByTestId('chart-option-alerts');
  await expect(alerts.getByTestId('chart-entry-alert')).toHaveCount(1);
  await expect(alerts).toContainText('NIFTY trigger: 25210 | Underlying invalidation: 25120 | CE · strike 25200 · expiry 2026-10-28');
  await expect(alerts).toContainText('reference charts only; watching is never approval');
  expect(reads).toBe(1);
});
