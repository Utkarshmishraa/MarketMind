import {test, expect, type Page} from './support/test';
import {mockInsightContext} from './support/config-context';
import {VISUAL, expectScreen, linuxOnly} from './support/visual';
import * as F from '../market-insight-fixtures.js';

// T-1087: fixed-clock, mocked Dashboard and Insight checks for the shared dark text token.
// Every backend request is fixture-backed or fails closed through support/test.ts.
test.use({channel: process.platform === 'win32' ? 'msedge' : undefined});

const NOW = '2026-10-19T10:05:00+05:30';
const json = (body: unknown, status = 200) => ({status, contentType: 'application/json', body: JSON.stringify(body)});

async function mockDashboard(page: Page) {
  await page.route('**/mia-backend/server/broker/kite/dashboard/**', async route => {
    const url = new URL(route.request().url());
    if (url.pathname.endsWith('/indices')) {
      return route.fulfill(json({indices: ['NIFTY 50', 'NIFTY BANK', 'NIFTY NEXT 50', 'NIFTY 100']
        .map(symbol => ({symbol, provider_symbol: `NSE:${symbol}`, has_members: true}))}));
    }
    if (url.pathname.endsWith('/members')) {
      return route.fulfill(json({status: 'AVAILABLE', source: 'fixture', members: [
        {symbol: 'RELIANCE', name: 'Reliance Industries (fixture)', sector: 'Energy', provider_symbol: 'NSE:RELIANCE'},
        {symbol: 'HDFCBANK', name: 'HDFC Bank (fixture)', sector: 'Financial Services', provider_symbol: 'NSE:HDFCBANK'},
      ]}));
    }
    return route.fulfill(json({quotes: url.searchParams.getAll('symbols').map(instrument => ({
      instrument, last_price: 1234.5, change_pct: instrument.includes('HDFC') ? -0.42 : 0.65, status: 'VALID', timestamp: NOW,
    }))}));
  });
  await page.route('**/mia-backend/orchestrator/api/market/indices*', route => route.fulfill(json({
    source: 'fixture', orchestrator: {status: 'VALID', observed_at: NOW}, indices: [
      {symbol: 'NIFTY', name: 'NIFTY 50', last: 25184.3, change: 104.7, percent_change: 0.42, previous_close: 25079.6, timestamp: NOW},
      {symbol: 'BANKNIFTY', name: 'NIFTY BANK', last: 56412.1, change: -101.6, percent_change: -0.18, previous_close: 56513.7, timestamp: NOW},
    ], vix: {current: 13.12, change: -0.28, percent_change: -2.09}, breadth: {advances: 31, declines: 18, ratio: 1.72},
  })));
  await page.route('**/mia-backend/server/zerodha/candles/history*', route => route.fulfill(json({candles: []})));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/monitor*', route => route.fulfill(json({
    as_of: NOW, counts: {queue: 0, active: 0, waiting: 0}, queue: {items: []}, alerts: [], active: [],
    closed_today: {day: {trades: 0, closed_net: 0, unrealised: 0, open_legs: 0}, items: []},
  })));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/alerts/acks*', route => route.fulfill(json({acks: []})));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/risk-budget*', route => route.fulfill(json({daily_budget_rupees: null, one_r: null, confirmed: false})));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/risk-day*', route => route.fulfill(json({daily_budget: null, one_r: null, used: 0, open_risk: 0})));
  await page.route('**/mia-backend/server/session/today*', route => route.fulfill(json({checks: []})));
}

async function mockInsight(page: Page) {
  await mockInsightContext(page, F.CONTEXT_CONFIG, {shell: 'fixture'});   // the old shell context was the real route
  await page.route('**/api/market-insight/market/session*', route => route.fulfill(json(F.OPEN)));
  await page.route('**/api/market-insight/market/indices*', route => route.fulfill(json(F.INDICES)));
  await page.route('**/api/market-insight/fyers/status*', route => route.fulfill(json(F.PROVIDER)));
  await page.route('**/api/market-insight/oi/analytics/NIFTY*', route => route.fulfill(json(F.OI)));
  await page.route('**/api/market-insight/signals/atm-signals*', route => route.fulfill(json(F.ATM)));
  await page.route('**/api/market-insight/signals/smart-money/NIFTY*', route => route.fulfill(json(F.SMART_MONEY)));
  await page.route('**/api/market-insight/signals/decision/NIFTY*', route => route.fulfill(json(F.DECISION)));
  await page.route('**/api/market-insight/market/option-chain/NIFTY*', route => route.fulfill(json(F.CHAIN)));
  await page.route('**/api/market-insight/confluence/NIFTY*', route => route.fulfill(json(F.CONFLUENCE)));
}

test('T-1087 Dashboard uses the softer shared dark text token', VISUAL, async ({page}) => {
  linuxOnly();
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(NOW));
  await mockDashboard(page);
  await page.goto('/dashboard');
  const dashboard = page.locator('main[data-page="dashboard"][data-phase]');   // T-1394: the template page
  await expect(dashboard).toBeVisible({timeout: 30_000});
  await expect.poll(() => dashboard.evaluate(el => getComputedStyle(el).getPropertyValue('--tx').trim())).toBe('#cdd5df');
  await expect.poll(() => page.locator(':root').evaluate(el => getComputedStyle(el).getPropertyValue('--text').trim())).toBe('#cdd5df');
  await expectScreen(page, 'dashboard-1366x768');
});

test('T-1087 Insight uses the softer shared dark text token', VISUAL, async ({page}) => {
  linuxOnly();
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(F.NOW));
  await mockInsight(page);
  await page.goto('/market-insight');
  const insight = page.getByTestId('market-insight-screen');
  await expect(insight).toBeVisible({timeout: 30_000});
  await expect.poll(() => insight.evaluate(el => getComputedStyle(el).getPropertyValue('--tx').trim())).toBe('#cdd5df');
  await expect.poll(() => page.locator(':root').evaluate(el => getComputedStyle(el).getPropertyValue('--text').trim())).toBe('#cdd5df');
  await expectScreen(page, 'insight-1366x768');
});
