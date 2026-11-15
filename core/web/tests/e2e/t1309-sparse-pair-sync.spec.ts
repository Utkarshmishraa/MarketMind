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
    // T-3272: one chart view read answers both panes; a 1D view carries the 40 older bars before the session (T-1106)
    const series = (symbol: string, step: number) => {
      const base = symbol.endsWith('PE') ? 17 : 500;
      const bar = (time: number, i: number) => ({time, open: base + i * .01, high: base + 1, low: base - 1, close: base + i * .01, volume: 1000});
      const older = Array.from({length: 40}, (_, i) => bar(OPEN - 7 * 86400 + i * step, i));
      const today = Array.from({length: Math.floor((Date.parse(NOW) / 1000 - OPEN) / step) + 1}, (_, i) => bar(OPEN + i * step, i));
      return {symbol, source: 'SIMULATED', as_of: NOW, candles: [...older, ...today], levels: {}, range_start: OPEN};
    };
    await page.route(url => /\/zerodha\/chart\/view(\/mine)?$/.test(url.pathname), route => {
      const query = new URL(route.request().url()).searchParams;
      const step = query.get('interval') === '15minute' ? 900 : 300;
      return route.fulfill({json: {chart: series(query.get('symbol') || '', step), underlying: {status: 'AVAILABLE', reason: '', ...series(query.get('underlying') || '', step)},
        alerts: {status: 'AVAILABLE', reason: '', items: [idea]}, journal: null, oi: null}});
    });
    await page.goto('/charts?symbol=LICHSGFIN26NOV500PE&exchange=NFO');
    const pair = page.getByTestId('paired-chart');
    // T-1510: the option is the main chart below; its underlying (from the same view read) on top
    const main = pair.getByTestId('paired-chart-contract');
    const follower = pair.getByTestId('paired-chart-underlying');
    for (const timeframe of ['5minute', '15minute', '5minute']) {
      await page.getByTestId('live-chart-timeframe').selectOption(timeframe);
      await expect(main).toHaveAttribute('data-timeframe', timeframe);
      await expect(follower).toHaveAttribute('data-timeframe', timeframe);
      await expect.poll(async () => ({
        mainFirst: await main.getAttribute('data-first-candle'), followerFirst: await follower.getAttribute('data-first-candle'),
        mainLast: await main.getAttribute('data-last-candle'), followerLast: await follower.getAttribute('data-last-candle'),
      // T-1106: 1D with fewer than 60 bars includes the sessions before it; the follower has the same span.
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
  });
}
