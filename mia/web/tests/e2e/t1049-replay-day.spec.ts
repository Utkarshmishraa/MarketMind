import {test, expect} from './support/test';
import {BASE_URL} from './support/env';
import {expectAtMostFraction, viewport} from './support/layout-relations';

// T-1049 (owner 18 Oct: "I still don't see how I can verify this on UI"): the Backtest page replays a recorded day
// through the alert service and lists raised vs expected alerts (fixture figures, replay-labelled).
const FIXED_NOW = new Date('2026-10-19T17:00:00+05:30');
const DAYS = ['2026-10-16', '2026-10-15'];
const LAST = {
  label: 'TEST / HISTORICAL REPLAY', sessions: ['2026-10-16'], generated_at: '2026-10-19T11:34:00Z', ideas: 4, queue_rows: 6,
  raised: 2, expected: 2, verdicts: {MATCH: 2, 'NO-ALERT-AS-EXPECTED': 3, 'SUPPRESSED-AS-EXPECTED': 1}, failing: 0, result: 'PASS',
  state_checks: {ok: 2, total: 2}, quiet_rows: 3, elapsed_s: 211.4,
  outcomes: {target: 1, stopped: 1, open_at_end: 1, other: 0},
  idea_list: [
    {idea_id: 'i1', symbol: 'RELIANCE', family: 'BREAKOUT', side: 'BUY', fired_at: '2026-10-16 10:15:00 IST', fired_at_iso: '2026-10-16T04:45:00+00:00', entry: 1410, stop: 1395, targets: [1440], outcome: 'TARGET_HIT', outcome_at: '2026-10-16 12:30:00 IST', alerted: true, held_out: null},
    {idea_id: 'i2', symbol: 'TCS', family: 'BREAKDOWN', side: 'SELL', fired_at: '2026-10-16 11:00:00 IST', fired_at_iso: '2026-10-16T05:30:00+00:00', entry: 3050, stop: 3080, targets: [3000], outcome: 'STOP_HIT', outcome_at: '2026-10-16 11:40:00 IST', alerted: true, held_out: null},
    {idea_id: 'i3', symbol: 'APOLLO', family: 'BREAKOUT', side: 'BUY', fired_at: '2026-10-16 14:00:00 IST', fired_at_iso: '2026-10-16T08:30:00+00:00', entry: 433.1, stop: 409.2, targets: [445.05], outcome: 'OPEN_AT_END', outcome_at: null, alerted: false, held_out: 'min_score'},
  ],
  rows: [
    {time: '2026-10-16 10:15:00 IST', symbol: 'RELIANCE', event: 'ENTRY_READY', verdict: 'MATCH', expected: 'FIRED', expected_tier: 'action', raised: 'FIRED', raised_tier: 'action', rule: 'R7 first report', differences: []},
    {time: '2026-10-16 11:40:00 IST', symbol: 'TCS', event: 'STOP_HIT', verdict: 'MATCH', expected: 'FIRED', expected_tier: 'critical', raised: 'FIRED', raised_tier: 'critical', rule: 'R7 first report', differences: []},
    {time: '2026-10-16 12:05:00 IST', symbol: 'RELIANCE', event: 'ENTRY_READY', verdict: 'SUPPRESSED-AS-EXPECTED', expected: 'SUPPRESSED', expected_tier: 'action', raised: 'SUPPRESSED', raised_tier: 'action', rule: 'R8 cooldown', differences: []},
  ],
};

async function mock(page: import('@playwright/test').Page, sequence: unknown[], posts: string[]) {
  const appOrigin = new URL(BASE_URL).origin;
  let step = 0;
  await page.route('**/*', async route => {
    const url = new URL(route.request().url());
    if (url.origin === appOrigin && !url.pathname.startsWith('/api/') && !url.pathname.startsWith('/mia-backend/')) return route.continue();
    if (url.pathname.endsWith('/api/orchestrator/replay/alert-check')) {
      if (route.request().method() === 'POST') {
        posts.push(JSON.parse(route.request().postData() || '{}').session);
        return route.fulfill({status: 202, json: {session: '2026-10-16', started_at: '2026-10-19T11:30:00Z', expected_s: 211}});
      }
      const body = sequence[Math.min(step, sequence.length - 1)];
      step += 1;
      return route.fulfill({json: body});
    }
    if (url.pathname.endsWith('/api/orchestrator/backtest/families')) return route.fulfill({json: {state: 'EMPTY', families: [], freshness: {stale: false}}});
    if (url.pathname.includes('/api/backtest/runs')) return route.fulfill({json: {runs: []}});
    return route.fulfill({status: 503, json: {detail: 'not mocked'}});
  });
}

const idle = {running: null, error: null, last: null, days: DAYS, freeze: false, seconds_per_day: 211, label: 'TEST / HISTORICAL REPLAY'};

for (const [width, height] of [[1366, 768], [1673, 908]] as const) {
  test(`T-1049 replay a recorded day from the Backtest page and see raised vs expected alerts at ${width}px`, async ({page}) => {
    await page.setViewportSize({width, height});
    await page.clock.setFixedTime(FIXED_NOW);
    const posts: string[] = [];
    await mock(page, [idle, {...idle, running: {session: '2026-10-16', started_at: '2026-10-19T11:30:00Z', expected_s: 211, elapsed_s: 42}},
      {...idle, last: LAST}], posts);
    await page.goto('/backtesting?tab=run');   // T-1403 P6: Replay a day is a card of Backtest › Run a test
    const card = page.getByTestId('replay-day');
    await expect(page.locator('[data-card="replay"] .ui-card-title')).toHaveText('Replay a day');
    await expect(card.getByText('REPLAY', {exact: true})).toBeVisible();
    await expect(card).toContainText('about 3.5 minutes per day, not in real time');
    await expect(card).toContainText('No day replayed yet');
    await expect(card.getByLabel('Recorded day')).toHaveValue('2026-10-16');
    await card.getByRole('button', {name: 'Replay this day'}).click();
    await expect.poll(() => posts, {message: 'the replay POST reaches the mocked route'}).toEqual(['2026-10-16']);   // the request is async; gate 141de9ea read it too early
    await expect(card.getByTestId('replay-running')).toContainText('42 s of about 3 min 31 s');
    await expect(card.getByRole('button', {name: 'Replaying…'})).toBeDisabled();
    const result = card.getByTestId('replay-result');
    await expect(result).toHaveAttribute('data-result', 'PASS', {timeout: 10_000});   // the card polls every 3 s
    await expect(result).toContainText('Every alert matches the rules');
    await expect(result).toContainText('the alert service raised 2 alerts, the rules expected 2');
    await expect(result).toContainText('took 3 min 31 s');
    const stop = result.locator('table').first().locator('tr', {hasText: 'TCS'});
    await expect(stop).toContainText('11:40');
    await expect(stop).toContainText('Alert · critical');
    await expect(stop).toContainText('Matches the rules');
    await expect(result.locator('tr[data-verdict="SUPPRESSED-AS-EXPECTED"]')).toContainText('Held back, as the rules say');
    await expect(result).toContainText('3 other alert-queue rows correctly raised no alert');
    // T-1054: every idea of the day with how it ended, stops and still-open included
    const ideas = result.getByTestId('replay-ideas');
    await expect(ideas).toContainText('1 reached a target · 1 hit the stop · 1 still open when the day ended');
    await expect(ideas.locator('tr[data-outcome="STOP_HIT"]')).toContainText('Stop hit 11:40');
    await expect(ideas.locator('tr[data-outcome="OPEN_AT_END"]')).toContainText('Still open when the day ended');
    await expect(ideas.locator('tr[data-outcome="OPEN_AT_END"]')).toContainText('no (min score)');
    // T-1055: one click from a row to the chart at that moment, with the replayed idea's levels
    const link = await stop.getByRole('link').getAttribute('href');
    const q = new URL(link!, 'http://x').searchParams;
    expect(link!.startsWith('/chart?')).toBe(true);
    expect([q.get('symbol'), q.get('kind'), q.get('at'), q.get('entry'), q.get('stop'), q.get('t1'), q.get('replay')])
      .toEqual(['TCS', 'stock', '2026-10-16T11:40:00+05:30', '3050', '3080', '3000', 'STOP_HIT']);
    await expectAtMostFraction(card, viewport(page), 0.67, 'the card is not a full-width band (R-108)');
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(overflow, 'no sideways page scroll').toBeLessThanOrEqual(0);
  });
}

test('T-1049 a failing day lists the problem and market hours block a new run', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(FIXED_NOW);
  const failing = {...LAST, result: 'FAIL', failing: 1, rows: [...LAST.rows,
    {time: '2026-10-16 14:00:00 IST', symbol: 'INFY', event: 'STOP_HIT', verdict: 'MISSING', expected: 'FIRED', expected_tier: 'critical', raised: 'NOT_ALERT', raised_tier: null, rule: 'R3', differences: ['expected FIRED; service did not raise']}]};
  await mock(page, [{...idle, freeze: true, last: failing}], []);
  await page.goto('/backtesting?tab=run');   // T-1403 P6: Replay a day is a card of Backtest › Run a test
  const card = page.getByTestId('replay-day');
  await expect(card.getByTestId('replay-result')).toHaveAttribute('data-result', 'FAIL');
  await expect(card).toContainText('1 problem found');
  const missing = card.locator('tr[data-verdict="MISSING"]');
  await expect(missing).toContainText('Missing alert');
  await expect(missing).toContainText('No alert');
  await expect(card).toContainText('Replays run outside market hours');
  await expect(card.getByRole('button', {name: 'Replay this day'})).toBeDisabled();
});
