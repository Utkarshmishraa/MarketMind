import {test, expect} from './support/test';
import {BASE_URL} from './support/env';
import {expectScreen} from './support/visual';

const FIXED_NOW = new Date('2026-10-22T08:30:00+05:30');
const REPORT = {
  as_of: '2026-10-22T02:55:00Z', sessions: ['2026-10-21'], symbols_with_data: 17,
  new_ideas_per_session: {'2026-10-21': 4}, outcomes: {T1_BEFORE_STOP: 2, STOP_FIRST: 1},
  reference_comparison: [{session: '2026-10-21', symbol: 'TCS', alert_id: 'fixture-1', reproduced: true}],
  validation: {missed_triggers: [{symbol: 'INFY'}], point_in_time_and_ordering_problems: [], duplicate_ideas: [{idea_id: 'duplicate-1', symbol: 'SBIN'}]},
};
const IDEAS = {as_of: '2026-10-22T02:54:00Z', items: [{idea_id: 'idea-1', triggered_at: '2026-10-22T02:45:00Z',
  symbol: 'RELIANCE', kind: 'OPTION', side: 'BUY', status: 'ACTIVE', family: 'STAGED_BREAKOUT', entry: 1400, stop: 1388, targets: [1424]},
  {idea_id: 'stock-buy', kind: 'STOCK', symbol: 'INFY', side: 'BUY', status: 'ACTIVE', family: 'STAGED_BREAKOUT', entry: 1700, stop: 1688, targets: [1720]},
  {idea_id: 'stock-short', kind: 'STOCK', symbol: 'TCS', side: 'SELL', status: 'ACTIVE', family: 'BREAKDOWN', entry: 3000, stop: 3020, targets: [2960]}]};
const SCAN = {as_of: '2026-10-22T02:55:00Z', stale: true, engine: 'READY', thresholds: {min_move_pct: 1.2, top_n: 10},
  rising: [{symbol: 'INFY', ltp: 1700, change_pct: 1.5, gap_pct: 0.4, pdh: 1694, pdl: 1650, tag: 'BREAKOUT_PDH', rel_volume: 1.8}], falling: []};
const INDICATORS = {as_of: '2026-10-22T02:55:00Z', symbol: 'INFY', price: {ltp: 1700, pdc: 1680, pdh: 1694, pdl: 1650, change_pct: 1.5, gap_pct: 0.4}, tf: {'5m': {close: 1700, ema9: 1690, rsi14: 61}, '15m': {close: 1698, rsi14: 58}, '60m': {rsi14: 54}},
  rules: {ce: {state: 'OBSERVED', conditions: [{id: 'trend', label: 'Trend', ok: true, value: 1700, threshold: 1690}]}}};
const ENGINE = {as_of: '2026-10-22T02:55:00Z', health: {status: 'READY', mode: 'observe', last_tick_age_s: 4, symbols: {ticking: 42, subscribed: 50}, signals_today: {observed: 3, submitted: 0}},
  signals: {mode: 'observe', signals: [{signal_id: 'sig-1', bar_open: '2026-10-22T02:45:00Z', symbol: 'INFY', side: 'BUY', status: 'OBSERVED', trigger_close: 1700, invalidation: 1688, reason: 'fixture condition', conditions: [{id: 'trend', label: 'Trend', ok: true, value: 1700, threshold: 1690}]}]}};
const OBSERVED = {as_of: '2026-10-22T02:55:00Z', session: '2026-10-22', observed_hit_rate: {all_sessions: {rate: 0.5, n: 4, hit_1r: 2, stops: 1, time_exits: 1}, session: {rate: 0.5, n: 2, hit_1r: 1, stops: 1, time_exits: 0}}};

async function mockReport(page: import('@playwright/test').Page) {
  await page.route('**/*', async route => {
    const url = new URL(route.request().url());
    if (url.pathname.endsWith('/api/orchestrator/replay/ideas/report')) return route.fulfill({json: REPORT});
    if (url.pathname.endsWith('/api/orchestrator/backtest/families')) return route.fulfill({json: {state: 'EMPTY', families: []}});
    if (url.pathname.includes('/api/backtest/runs')) return route.fulfill({json: {runs: []}});
    if (url.pathname.endsWith('/api/orchestrator/ideas') && route.request().method() === 'GET') return route.fulfill({json: IDEAS});
    if (url.pathname.endsWith('/api/orchestrator/ideas/top')) return route.fulfill({json: {scan: {as_of: '2026-10-22T02:55:00Z'}, stocks: {buy: [{symbol: 'INFY', side: 'BUY', status: 'APPROACHING', as_of: '2026-10-22T02:54:00Z', trigger: 1700, reasons: ['near PDH']}]}}});
    if (url.pathname.endsWith('/api/orchestrator/ideas/stock-profiles')) return route.fulfill({json: {as_of: '2026-10-22T02:55:00Z', profiles: {INFY: {industry: 'Information Technology', cap_bucket: 'large'}}}});
    if (url.pathname.includes('/api/orchestrator/paper-ledger')) return route.fulfill({json: {status: 'OK', sessions: [], cells: [], runs: []}});
    if (url.pathname.endsWith('/api/orchestrator/scanner')) return route.fulfill({json: SCAN});
    if (url.pathname.endsWith('/api/orchestrator/indicators/INFY')) return route.fulfill({json: INDICATORS});
    if (url.pathname.endsWith('/api/orchestrator/signal-engine')) return route.fulfill({json: ENGINE});
    if (url.pathname.endsWith('/api/orchestrator/observed-signals')) return route.fulfill({json: OBSERVED});
    if (url.pathname.endsWith('/api/market/indices')) return route.fulfill({json: {source: 'fixture', indices: [], vix: null}});
    if (url.pathname.endsWith('/api/broker/kite/dashboard/members')) return route.fulfill({json: {status: 'AVAILABLE', source: 'Kite fixture', members: [{symbol: 'INFY', name: 'Infosys', sector: 'IT', provider_symbol: 'NSE:INFY'}]}});
    if (url.pathname.endsWith('/api/broker/kite/dashboard/quotes')) return route.fulfill({json: {quotes: url.searchParams.getAll('symbols').map(instrument => ({instrument, last_price: 1700, change_pct: 1.5, status: 'VALID', timestamp: '2026-10-22T02:55:00Z'}))}});
    if (url.origin === new URL(BASE_URL).origin && !url.pathname.startsWith('/mia-backend/')) return route.continue();
    return route.fulfill({status: 503, json: {detail: 'not mocked'}});
  });
}

test('T-1281 TEST run report lives on Backtest with its report source and freshness', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(FIXED_NOW);
  await mockReport(page);
  await page.goto('/backtesting');
  const card = page.getByTestId('test-replay-report');
  await expect(card).toContainText('TEST replay runs');
  await expect(card).toContainText('2026-10-21: 4');
  await expect(card).toContainText('t1 before stop: 2');
  await expect(card).toContainText('TCS · fixture-1: Reproduced');
  await expect(card).toContainText('Missed trigger: INFY');
  await expect(card).toContainText('Duplicate idea: SBIN');
  await expect(card).toContainText('source: replay ideas report');
  await expect(card).toContainText('Report as of');
  if (process.platform === 'linux') await expectScreen(page, 't1281-backtest-test-runs');
});

test('T-1281 recorded paper ideas live on Paper ledger from the existing ideas read', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(FIXED_NOW);
  await mockReport(page);
  await page.goto('/paper-ledger');
  const card = page.getByTestId('paper-ledger-ideas');
  await expect(card).toContainText('Recorded paper ideas');
  await expect(card).toContainText('Ideas source as of');
  await expect(card).toContainText('RELIANCE');
  await expect(card).toContainText('STAGED_BREAKOUT');
  await expect(card).toContainText('1400.00');
  await expect(card).toContainText('1388.00');
  await expect(card).toContainText('1424.00');
  await expect(page.getByRole('table', {name: 'Approaching stock ideas from daily scan'})).toContainText('INFY');
  await page.getByRole('button', {name: 'Stocks'}).click();
  await expect(card).toContainText('Information Technology · large');
  await expect(card).not.toContainText('TCS');
  await card.getByLabel('Short stock ideas').check();
  await expect(card).toContainText('TCS');
  if (process.platform === 'linux') await expectScreen(page, 't1281-paper-ledger-ideas');
});

test('T-1281 Insight combines scanner facts and the shared Dashboard movers, then reads indicators on selection', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(FIXED_NOW);
  await mockReport(page);
  await page.goto('/insight');
  const card = page.getByTestId('insight-scanner-home');
  await expect(card).toContainText('Scanner + Dashboard movers');
  await expect(card).toContainText('Scanner as of');
  await expect(card).toContainText('STALE');
  await expect(card).toContainText('INFY');
  await expect(card).toContainText('BREAKOUT_PDH');
  await card.getByRole('button', {name: 'Indicators'}).first().click();
  await expect(page.getByText('Indicators · INFY')).toBeVisible();
  await expect(page.getByRole('table', {name: 'INFY closed-bar indicators'})).toContainText('61');
  await expect(page.getByRole('table', {name: 'INFY scanner rules'})).toContainText('OBSERVED');
  await expect(card).toContainText('PDC');
  if (process.platform === 'linux') await expectScreen(page, 't1281-insight-scanner');
});

test('T-1281 System exposes signal diagnostics and explains the unavailable decision audit read', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(FIXED_NOW);
  await mockReport(page);
  await page.goto('/system');
  const diagnostics = page.getByTestId('system-decision-diagnostics');
  await expect(diagnostics).toBeVisible();
  await expect(diagnostics).toContainText('Signals today');
  await expect(diagnostics).toContainText(/Decision engine evidence cards and audit trail: UNAVAILABLE/);
  await expect(page.getByRole('table', {name: 'Observed signal evidence'})).toContainText('fixture condition');
  if (process.platform === 'linux') await expectScreen(page, 't1281-system-diagnostics');
});
