import {test, expect} from './support/test';
import {AT, POSITIONS, mockBackends} from './support/chart-fixtures';

// T-1311 / T-1327 on the Charts page (backend commit 87ed114e: /personal/positions carries level_sources and one price
// block per leg). MIA's rule stop and targets are labelled MIA, the broker GTT triggers and your own stop YOUR (never
// "MY": that word is for your fills), and the open leg's price reads from the Tracker's price block (label and age), the
// same one the Desk shows. SIMULATED positions on the chart fixtures, fixed clock. Fails on the old chart: every level was
// "MY STOP NOW / MY T1 ..." and the position showed no price source.
const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});

test('T-1311 Charts: MIA levels and your GTT levels carry their owner; the position price carries its source and age', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(AT));
  await mockBackends(page);
  const open = {...POSITIONS[0],
    level_sources: {rule: 'MIA stop and targets: MIA_RULE; your GTT and own stop: yours',
      mia: {source: 'MIA_RULE', status: 'AVAILABLE', stop: 112, initial_stop: 108, trailed: true, targets: [131.6, 140]},
      yours: {source: 'BROKER_GTT', gtt_status: 'AVAILABLE', gtt_stop: 104.5, gtt_target: 150, own_stop: 110, own_stop_source: 'USER_PLAN'}},
    price: {ltp: 121.4, price_at: new Date(Date.parse(AT) - 40_000).toISOString(), source: 'KITE_WS_TICK_LAST', state: 'last trade', age_seconds: 40, delayed: false, label: 'last trade 11:20:05 · Kite stream (no trade since)'}};
  await page.route('**/mia-backend/tracker/api/tracker/personal/positions*', route => route.fulfill(json({items: [open, ...POSITIONS.slice(1)]})));
  await page.goto('/chart');
  await page.getByTestId('live-chart-load').click();
  await expect(page.getByTestId('live-chart-toolbar').getByRole('heading', {level: 2, name: /NIFTY 13th w OCT 25200 CE/})).toBeVisible({timeout: 60_000});
  // the levels list: every MIA level says MIA, the GTT and own stop say YOUR, the fills stay MY
  const levels = page.getByTestId('live-chart-level');
  await expect(levels.filter({hasText: 'MIA STOP NOW'}).first()).toBeAttached({timeout: 30_000});
  const titles = await levels.evaluateAll(els => els.map(e => e.getAttribute('aria-label') || ''));
  const has = (re: RegExp) => titles.some(t => re.test(t));
  expect(has(/MIA STOP NOW 112\.00 \(trailed\)/), 'MIA stop (trailed)').toBe(true);
  expect(has(/MIA STOP AT ENTRY 108\.00/) && has(/MIA T1 131\.60/) && has(/MIA T2 140\.00/), 'MIA entry stop and targets').toBe(true);
  expect(has(/YOUR GTT STOP 104\.50/) && has(/YOUR GTT TARGET 150\.00/) && has(/YOUR OWN STOP 110\.00/), 'your GTT and own levels').toBe(true);
  expect(has(/MY STOP|MY T\d/), 'no MIA level is called MY').toBe(false);
  expect(has(/YOUR OPEN AVG/), 'your fills are YOURS (T-1510)').toBe(true);
  // the "On this symbol" card: the one price block and the two level owners side by side
  const card = page.locator('section[aria-labelledby="live-chart-on"]');
  await expect(card.getByTestId('live-chart-position-price')).toContainText('121.40');
  await expect(card.getByTestId('live-chart-position-price')).toContainText('last trade · 40 s old');   // T-1720: the Tracker's state word, its label is the title
  await expect(card).toContainText('MIA stop now');
  await expect(card.getByTestId('live-chart-your-levels')).toContainText('GTT stop 104.50 · GTT target 150.00 · own stop 110.00');
});
