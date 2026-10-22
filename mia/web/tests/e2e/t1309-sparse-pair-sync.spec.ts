import {test, expect} from './support/test';

const NOW = '2026-10-22T06:32:00Z'; // 12:02 IST
const OPEN = Date.parse('2026-10-22T03:45:00Z') / 1000;
const idea = {idea_id: 'SIMULATED-PAIR', symbol: 'LICHSGFIN', underlying: 'LICHSGFIN', kind: 'OPTION', status: 'ACTIVE',
  entry_at: NOW, opened_session: '2026-10-22', entry: 17.25, stop: 14.1, targets: [19.5, 21.55, 23.75],
  contract: {display_name: 'LICHSGFIN NOV 500 PE (fixture)', tradingsymbol: 'LICHSGFIN26NOV500PE', exchange: 'NFO'}};

for (const [width, height] of [[1366, 768], [1568, 950]]) {
  test(`sparse pair stays aligned through 5m to 15m to 5m, with both time axes visible at ${width}`, async ({page}) => {
    await page.setViewportSize({width, height});
    await page.clock.setFixedTime(new Date(NOW));
    await page.addInitScript(() => {
      class OfflineStream extends EventTarget { close() {} }
      Object.defineProperty(window, 'EventSource', {value: OfflineStream, configurable: true});
    });
    await page.route('**/api/orchestrator/ideas*', route => route.fulfill({json: {mode: 'SIMULATED', items: [idea]}}));
    await page.route('**/zerodha/candles/history*', route => {
      const query = new URL(route.request().url()).searchParams;
      const interval = query.get('interval');
      const step = interval === '15minute' ? 900 : 300;
      const older = query.get('range') === 'MAX';
      const start = older ? OPEN - 7 * 86400 : OPEN;
      const count = older ? 40 : Math.floor((Date.parse(NOW) / 1000 - OPEN) / step) + 1;
      const base = query.get('symbol')?.endsWith('PE') ? 17 : 500;
      const candles = Array.from({length: count}, (_, i) => ({time: start + i * step,
        open: base + i * .01, high: base + 1, low: base - 1, close: base + i * .01, volume: 1000}));
      return route.fulfill({json: {symbol: query.get('symbol'), source: 'SIMULATED', as_of: NOW, candles, levels: {}}});
    });
    await page.goto('/chart');
    const ideas = page.locator('[data-rail="ideas"]');
    await expect(ideas).toBeVisible();
    if (!(await ideas.evaluate(element => (element as HTMLDetailsElement).open))) await ideas.locator(':scope > summary').click();
    await ideas.getByRole('button').filter({hasText: 'LICHSGFIN NOV 500 PE'}).click();
    const pair = page.getByTestId('live-chart-pair');
    const main = pair.getByTestId('live-chart-underlying-pane');
    const follower = pair.getByTestId('live-chart-option-pane');
    for (const timeframe of ['5minute', '15minute', '5minute']) {
      await page.getByTestId('live-chart-timeframe').selectOption(timeframe);
      await expect(main).toHaveAttribute('data-timeframe', timeframe);
      await expect(follower).toHaveAttribute('data-timeframe', timeframe);
      await expect.poll(async () => ({
        mainFirst: await main.getAttribute('data-first-candle'), followerFirst: await follower.getAttribute('data-first-candle'),
        mainLast: await main.getAttribute('data-last-candle'), followerLast: await follower.getAttribute('data-last-candle'),
      // T-1106: 1D with fewer than 60 bars includes the previous session's page; the follower loads the same span.
      })).toEqual({mainFirst: String(OPEN - 7 * 86400), followerFirst: String(OPEN - 7 * 86400),
        mainLast: String(OPEN + (timeframe === '15minute' ? 10 * 900 : 32 * 300)),
        followerLast: String(OPEN + (timeframe === '15minute' ? 10 * 900 : 32 * 300))});
      const canvas = main.locator('.liveChartCanvas');
      const followerCanvas = follower.getByRole('img', {name: 'LICHSGFIN NOV 500 PE (fixture) candles', exact: true});
      await expect.poll(async () => {
        const a = await canvas.evaluate(element => ({...element.dataset}));
        const b = await followerCanvas.evaluate(element => ({...element.dataset}));
        return Boolean(a.visibleFrom && a.visibleTo && a.visibleFrom === b.visibleFrom && a.visibleTo === b.visibleTo);
      }).toBe(true);
      const overflow = await follower.evaluate(element => {
        const chart = element.querySelector('[role="img"]')!;
        const parent = element.getBoundingClientRect(), child = chart.getBoundingClientRect();
        return {outside: child.bottom > parent.bottom + 1, clipped: chart.scrollHeight > chart.clientHeight + 1};
      });
      expect(overflow, 'the complete follower canvas and time axis fit inside the panel').toEqual({outside: false, clipped: false});
    }
    await expect(follower).toHaveAttribute('data-levels', '5'); // T-1310: exact idea entry, stop and three targets
    await expect(page.getByTestId('live-chart-last-price')).toHaveAttribute('data-age', 'DELAYED'); // T-1331: no tick means snapshot, never LIVE
    await expect(page.getByTestId('live-chart-last-price')).toContainText('SNAPSHOT');
    await expect(follower.getByTestId('option-pane-meta')).toContainText('Last closed candle 12:00 IST · 2 min ago');
    const show = page.getByTestId('live-chart-overlay-menu');
    await show.locator('summary').click();
    await show.locator('[data-show="ideas"]').click();
    await expect(follower).toHaveAttribute('data-levels', '0');
    await show.locator('[data-show="ideas"]').click();
    await expect(follower).toHaveAttribute('data-levels', '5');
    await show.locator('summary').click();
    await expect(pair).toHaveScreenshot(`t1309-sparse-pair-${width}.png`);
  });
}
