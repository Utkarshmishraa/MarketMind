import {test, expect, type Page} from './support/test';
import {configContextFixture, isConfigContext} from './support/config-context';
import {type DeskFixture, T0, openNew, readyNew, startDeskFixture, noFramedDeskPaths} from './support/react-desk';

// T-1281 / T-1923: Day replay's home is Backtest › Test a day (owner-approved Desk Review cut, 25 Oct 2026). Fails on
// 80d7ae9d: the Desk Review cut deleted Day replay and no page drew it. A recorded NIFTY session from Kite candles on the
// app's chart, the replay time, the detail lines and the overlay toggles; nothing loads by itself. SIMULATED fixture
// (tests/e2e/desk-fixture.cjs), fixed clock 11:30 IST.

let fx: DeskFixture;
test.beforeAll(async () => { fx = await startDeskFixture(); });
test.afterAll(async () => { await fx.close(); });
test.afterEach(() => noFramedDeskPaths(fx));
test.use({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});

async function dayReplay(page: Page) {
  await page.goto('/backtesting?tab=test-day');
  return page.getByTestId('backtest-day-replay');
}

test('Day replay on Backtest: nothing loads by itself; Load draws the session, the replay time moves the detail lines', async ({page}) => {
  const posts: string[] = [];
  page.on('request', r => { if (r.method() === 'POST' && r.url().includes('/replay/kite')) posts.push(String(r.postDataJSON()?.session_date)); });
  // the offered session comes from the served exchange days (config/context schedule.session_days), so serve them
  const schedule = configContextFixture().schedule;
  await openNew(page, fx, {override: u => (isConfigContext(u) ? {staleSeconds: 60, schedule} : undefined)});
  await readyNew(page);
  const sec = await dayReplay(page);
  await expect(sec.getByTestId('replay-summary')).toHaveText('Pick a session date and press "Load session from Kite". The chart opens then (on demand); nothing loads by itself.');
  expect(posts).toEqual([]);
  const before = new Date(T0 - 86400000);
  while ([0, 6].includes(before.getUTCDay())) before.setUTCDate(before.getUTCDate() - 1);
  await expect(sec.getByLabel('Session date')).toHaveValue(before.toISOString().slice(0, 10));   // the weekday before the fixture's day
  await sec.getByLabel('Session date').fill('2026-10-23');
  await sec.getByTestId('replay-load').click();
  await expect(sec.getByTestId('replay-summary')).toContainText('2026-10-23 · 4 candles · 1 recorded alerts');
  expect(posts).toEqual(['2026-10-23']);
  await expect(sec.getByTestId('replay-chart')).toBeVisible();
  await expect(sec.getByTestId('replay-detail')).toContainText('NIFTY 25108');   // the last bar (spot = open + 2)
  await sec.getByLabel('Replay time').fill('1');
  await expect(sec.getByTestId('replay-detail')).toContainText('NIFTY 25104');
  await expect(sec.getByTestId('replay-detail')).toContainText('Missing evidence: SIMULATED option history');
});

test('Day replay on Backtest: the chart overlays (EMAs, VWAP, Bollinger) switch on and off on the replayed bars', async ({page}) => {
  await openNew(page, fx);
  await readyNew(page);
  const sec = await dayReplay(page);
  await sec.getByLabel('Session date').fill('2026-10-23');
  await sec.getByTestId('replay-load').click();
  await expect(sec.getByTestId('replay-chart')).toBeVisible();
  const toggles = sec.getByTestId('replay-overlays').locator('input[type="checkbox"]');
  expect(await toggles.evaluateAll(ns => ns.map(n => n.getAttribute('data-overlay')))).toEqual(['ema9', 'ema20', 'ema50', 'ema200', 'vwap', 'bb']);
  const drawn = sec.getByTestId('replay-chart').locator('[data-overlays]').first();
  await expect(drawn).not.toHaveAttribute('data-overlays', '0');   // the catalogue's defaults are on
  for (const box of await toggles.all()) await box.uncheck();
  await expect(drawn).toHaveAttribute('data-overlays', '0');
  await sec.getByTestId('replay-overlays').locator('input[data-overlay="ema20"]').check();
  await expect(drawn).toHaveAttribute('data-overlays', '1');
});
