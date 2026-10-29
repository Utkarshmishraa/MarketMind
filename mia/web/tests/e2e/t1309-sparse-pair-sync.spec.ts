import {test, expect} from './support/test';
import {mockDeskList, openDeskRow} from './support/chart-fixtures';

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
    await mockDeskList(page, {ideas: [idea]});   // T-1510: the Charts list is the Desk list
    await page.goto('/chart');
    await openDeskRow(page, 'LICHSGFIN NOV 500 PE');
    const pair = page.getByTestId('paired-chart');
    // T-1510: the option (the Desk row's contract) is the main chart below; its underlying reads its own candles on top
    const main = pair.getByTestId('paired-chart-contract');
    const follower = pair.getByTestId('paired-chart-underlying');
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
      const followerCanvas = follower.getByRole('img', {name: 'LICHSGFIN candles', exact: true});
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
    // T-1310: exact idea entry, stop and three targets (on the premium pane). T-1947 also draws the shown session's high /
    // low (DAY H / DAY L) by default, so the idea's own lines are read by their keys, not from the total count
    const IDEA_LEVELS = ['ENTRY 17.25@17.25', 'STOP 14.1@14.1', 'T1 19.5@19.5', 'T2 21.55@21.55', 'T3 23.75@23.75'];
    const ideaLevels = async () => String(await main.getAttribute('data-level-keys') || '').split('|').filter(k => /^(ENTRY|STOP|T\d) /.test(k));
    await expect.poll(ideaLevels).toEqual(IDEA_LEVELS);
    await expect(page.getByTestId('live-chart-last-price')).toHaveAttribute('data-age', 'DELAYED'); // T-1331: no tick means snapshot, never LIVE
    await expect(page.getByTestId('live-chart-last-price')).toContainText('SNAPSHOT');
    await expect(follower.getByTestId('paired-chart-meta')).toContainText('last closed candle · SIMULATED');
    const show = page.getByTestId('live-chart-toggles');   // T-1510 / T-2340: MIA levels is a toolbar switch

    await show.locator('[data-toggle="show:ideas"]').click();
    await expect.poll(ideaLevels).toEqual([]);
    await show.locator('[data-toggle="show:ideas"]').click();
    await expect.poll(ideaLevels).toEqual(IDEA_LEVELS);
  });
}
