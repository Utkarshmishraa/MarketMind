import {test, expect, type Page} from './support/test';
import {AT, mockBackends, openDeskRow, sec, iso} from './support/chart-fixtures';

// T-1452 (owner 19 Oct 09:30: "chart ws not working not fetching correct value"): a recorded Kite stream tape (SIMULATED
// packets, every backend mocked, fixed clock) replayed into the Charts page. The drawn last candle must close on the
// stream LTP and keep the forming bar's real open / high / low from the history read. Fails on the old code:
// - the underlying pane opened the 11:40 bar at the first tick (open 25190, high 25195.5, low 25188.25) instead of the
//   read's 11:40 bar (open 25187.1, high 25200.6, low 25182.6), because it fed the stream only the CLOSED candles;
// - on 1m (`minute`) no live candle was built at all (the live table was keyed `1minute`), so the chart kept the history.

const TAPE: Array<[string, number, number]> = [['11:41:10', 25190, 122], ['11:41:30', 25195.5, 124.6], ['11:41:55', 25188.25, 123.45]];

async function replayTape(page: Page) {
  const packets = TAPE.map(([at, nifty, option]) => ({source: 'KITE_WEBSOCKET', ws: {connected: true}, prices: [
    {symbol: 'NIFTY', exchange: 'NSE', ltp: nifty, priceAt: iso(at)},
    {symbol: 'NIFTY26O1325200CE', exchange: 'NFO', ltp: option, priceAt: iso(at)}]}));
  await page.addInitScript(p => { (window as any).__miaPriceStreamFixture = {packets: p}; }, packets);   // after mockBackends' default
}

test.beforeEach(async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(AT));
  await mockBackends(page);
  await replayTape(page);
});

test('T-1452 the underlying pane: the forming bar keeps the read\'s open / high / low and closes on the stream LTP', async ({page}) => {
  await page.goto('/chart');
  await page.getByTestId('live-chart-load').click();
  await expect(page.getByTestId('chart')).toBeVisible({timeout: 60_000});
  await openDeskRow(page, 'NIFTY 13th w OCT 25200 CE', 'desk-active');
  const under = page.getByTestId('paired-chart-underlying');
  await expect(under).toHaveAttribute('data-live-ohlc', `${sec('11:40:00')} 25187.1 25200.6 25182.6 25188.25`, {timeout: 20_000});
  await expect(under.getByTestId('paired-chart-meta')).toContainText('25,188.25');   // the price line says the same LTP
});

test('T-1452 the 1m chart follows the stream: the 11:41 candle is built from the ticks and ends on the last LTP', async ({page}) => {
  await page.goto('/chart');
  await page.getByTestId('live-chart-load').click();
  await expect(page.getByTestId('chart')).toBeVisible({timeout: 60_000});
  await page.getByTestId('live-chart-timeframe').selectOption('minute');
  const frame = page.getByTestId('live-chart-frame');
  await expect(frame).toHaveAttribute('data-live-ohlc', `${sec('11:41:00')} 122 124.6 122 123.45`, {timeout: 20_000});
  await expect(page.getByTestId('live-chart-last-price')).toContainText('123.45');
});
