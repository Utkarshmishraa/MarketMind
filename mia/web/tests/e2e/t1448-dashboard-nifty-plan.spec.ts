import {test, expect} from './support/test';
import {BASE_URL} from './support/env';
import {BRIEF_AT, PREMARKET_PLAN, mockBackends} from './support/dashboard-fixtures';

// T-1448 (owner 23 Oct): the morning NIFTY bias left the Dashboard at the open (the brief is pre-open only) and the 09:30
// plan row lapses at 15:40. The NIFTY plan card shows the premarket-plan session_plan in every phase. Mocked data, fixed clock.
test.use({channel: process.platform === 'win32' ? 'msedge' : undefined});

const SET_AT = '2026-10-08T09:30:00+05:30';
const levels = {bullish_above: 25210.5, bearish_below: 25080, upside: [25260, 25300, 25380], downside: [25030, 24990, 24910],
  previous_close: 25150, atr: 190};
const entry = (status: string, extra: Record<string, unknown> = {}) => ({event_id: 'INDEX_PLAN:NIFTY:2026-10-08', session: '2026-10-08',
  set_at: SET_AT, set_at_ist: '09:30', status, inbox_status: status === 'LAPSED' ? 'LAPSED' : 'PENDING_APPROVAL', info_only: false,
  window_closes_at: '2026-10-08T15:40:00+05:30', window_closes_ist: '15:40', lapsed_at: null, lapsed_at_ist: null, levels,
  contracts: {CE: {label: 'NIFTY 13 OCT 25200 CE (fixture)', lot_size: 75}}, contract_reasons: {PE: 'no PE contract (fixture)'},
  text: 'Bias: bullish above 25,210.5; bearish below 25,080.', ...extra});
const history = [{...entry('LAPSED'), event_id: 'INDEX_PLAN:NIFTY:2026-10-07', session: '2026-10-07',
  levels: {...levels, bullish_above: 25120, bearish_below: 24990}}];
const bias = (asOf: string, stale = false) => ({value: 'TREND_UP', source: 'Orchestrator regime snapshot', as_of: asOf, stale,
  reason: null, stale_reason: stale ? 'regime snapshot marked stale' : null});
const planWith = (sessionPlan: Record<string, unknown>) => ({...PREMARKET_PLAN, session_plan: {source: 'Orchestrator inbox (INDEX_PLAN by event id)',
  as_of: BRIEF_AT, history, ...sessionPlan}});

test('T-1448 09:05: the Morning brief and the NIFTY plan card are both on screen before the plan is set', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date('2026-10-08T09:05:00+05:30'));
  await mockBackends(page, undefined, planWith({bias: bias(BRIEF_AT), today: null, status: 'UNAVAILABLE',
    reason: 'no NIFTY plan recorded today yet (it is set at 09:30 IST from the opening 15 minutes)'}), BRIEF_AT);
  await page.goto(`${BASE_URL}/dashboard`);
  await expect(page.getByTestId('morning-brief')).toBeVisible();
  const card = page.locator('[data-card="niftyplan"]');
  await expect(card).toBeVisible();
  // T-1944: before the open the bias lives in the Morning brief only; the plan card links to it
  await expect(card.getByTestId('nifty-plan-bias')).toHaveCount(0);
  await expect(card.getByTestId('nifty-plan-brief-link')).toContainText('Morning brief');
  await expect(card.getByTestId('nifty-plan-status')).toContainText('Not available (no NIFTY plan recorded today yet');
});

test('T-1448 11:00: the brief has gone, the card keeps the bias and the plan set 09:30 with no ticking age', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date('2026-10-08T11:00:00+05:30'));
  await mockBackends(page, undefined, planWith({bias: bias('2026-10-08T10:55:00+05:30'), today: entry('PENDING'), status: 'PENDING', reason: null}));
  await page.goto(`${BASE_URL}/dashboard`);
  const card = page.locator('[data-card="niftyplan"]');
  await expect(card).toBeVisible();
  await expect(page.getByTestId('morning-brief')).toHaveCount(0);
  await expect(card.getByTestId('nifty-plan-set')).toHaveText('set 09:30 IST');
  await expect(card.getByTestId('nifty-plan-status')).toHaveText('window open until 15:40');
  await expect(card.getByTestId('nifty-plan-text')).toHaveText('Bias: bullish above 25,210.5; bearish below 25,080.');
  await expect(card).toContainText('NIFTY 13 OCT 25200 CE (fixture) (lot 75)');
  // T-1445: a fresh bias has no age chip and the card no ticking timer
  await expect(card.getByTestId('nifty-plan-bias-age')).toHaveCount(0);
  await expect(card.locator('.ui-age')).toHaveCount(0);
});

test('T-1448 15:50: after the window closes the card stays with "window closed 15:40", its levels and the history', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date('2026-10-08T15:50:00+05:30'));
  await mockBackends(page, undefined, planWith({bias: bias('2026-10-08T13:50:00+05:30', true),
    today: entry('LAPSED', {lapsed_at: '2026-10-08T15:41:02+05:30', lapsed_at_ist: '15:41'}), status: 'LAPSED', reason: null}));
  await page.goto(`${BASE_URL}/dashboard`);
  const card = page.locator('[data-card="niftyplan"]');
  await expect(card).toBeVisible();
  await expect(card.getByTestId('nifty-plan-status')).toHaveText('window closed 15:40');
  await expect(card.getByTestId('nifty-plan-set')).toHaveText('set 09:30 IST');
  await expect(card).toContainText('25,210.5');
  await expect(card).toContainText('25,080');
  // stale bias: the age in minute steps, only because it is stale
  await expect(card.getByTestId('nifty-plan-bias-age')).toHaveText('STALE · 2 h');
  await card.locator('.ui-card-title').click();
  const drawer = page.locator('.ui-drawer[data-drawer="card:niftyplan"]');
  await expect(drawer.getByTestId('nifty-plan-history')).toContainText('2026-10-07');
  await expect(drawer.getByTestId('nifty-plan-history')).toContainText('above 25,120 · below 24,990');
});
