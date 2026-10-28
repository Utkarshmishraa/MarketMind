import {expect, test} from './support/test';
import {AT, mockBackends, openDeskRow} from './support/chart-fixtures';

// T-1947 (owner 26 Oct): the Charts page opens on 15-minute candles and marks the levels to watch for the next day by
// itself: previous day high / low / close, the shown session's high / low, and an open idea's levels, each a labelled
// line with its source. SIMULATED backends (chart-fixtures), fixed clock, behaviour only. Fails on the old code (5-minute
// default, no DAY H / DAY L line, no source under a level).
test('T-1947 Charts opens on 15-minute candles with the levels to watch drawn and labelled', async ({page}) => {
  test.setTimeout(120_000);
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(AT));
  const asked: Array<{symbol: string | null; exchange: string | null; interval?: string | null}> = [];
  await mockBackends(page, asked);
  await page.goto('/chart');

  const timeframe = page.getByTestId('live-chart-timeframe');
  await expect(timeframe).toHaveValue('15minute', {timeout: 60_000});
  await expect.poll(() => asked.some(r => r.symbol === 'NIFTY' && r.interval === '15minute'), {message: 'the first read is 15-minute candles'}).toBe(true);
  expect(asked.some(r => r.interval === '5minute'), 'no 5-minute read before the user asks for one').toBe(false);

  // the open leg's underlying pane carries the market levels: previous day and the session's own high / low
  const under = page.getByTestId('paired-chart-underlying');
  await expect(under).toHaveAttribute('data-level-keys', /PDH 25,201@25201/, {timeout: 60_000});
  await expect(under).toHaveAttribute('data-level-keys', /PDL 25,061@25061/);
  await expect(under).toHaveAttribute('data-level-keys', /DAY H [\d,.]+@\d/);
  await expect(under).toHaveAttribute('data-level-keys', /DAY L [\d,.]+@\d/);

  // an open card adds its idea levels (the option leg's MIA invalidation on the underlying pane, beside the market levels)
  await openDeskRow(page, 'NIFTY 13th w OCT 25200 CE', 'desk-active');
  await expect(page.getByTestId('paired-chart-underlying')).toHaveAttribute('data-level-keys', /INVALIDATION 25,110\.00 \(underlying points\)@25110/, {timeout: 60_000});
  await expect(page.getByTestId('paired-chart-underlying')).toHaveAttribute('data-level-keys', /DAY H /);
  await expect(timeframe).toHaveValue('15minute');

  // a stock: its lines are listed in the Levels card with where they come from and the session
  await page.getByRole('searchbox').fill('RELIANCE');
  await page.getByRole('search').getByRole('button', {name: 'Go'}).click();
  const dayHigh = page.getByRole('button', {name: /^Focus chart on DAY H /});
  await expect(dayHigh).toBeVisible({timeout: 60_000});
  await expect(dayHigh.getByTestId('live-chart-level-source')).toHaveText('session 8 Oct · closed candles · watch next session');
  await expect(page.getByRole('button', {name: /^Focus chart on PDH 25,201/}).getByTestId('live-chart-level-source')).toContainText('previous session');

});
