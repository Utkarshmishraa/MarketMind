import {test, expect, type Page} from './support/test';
import {mockShell} from './support/shell-fixtures';
import {mockInsightContext} from './support/config-context';
import * as F from '../market-insight-fixtures.js';

// T-1098 (owner 19 Oct: empty and waiting states differ page to page): pre-open, Trades and Insight draw the ONE shared
// empty state (components/ui/EmptyState) with its plain words, and the open time comes from the session/mode answer the
// shell publishes (never a clock literal in the page). SIMULATED payloads, fixed clock 09:05 IST on a trading day.
const NOW = new Date('2026-10-30T09:05:00+05:30');
const PRE_OPEN = {mode: 'PRE_OPEN', label: 'Pre-open', session: 'PRE_MARKET', trading_day: true, calendar_verified: true,
  as_of: NOW.toISOString(), opens_in_seconds: 600, closes_in_seconds: null,
  schedule: {segments: {CM_CAS: {continuous: ['09:15', '15:30']}, FO: {continuous: ['09:15', '15:40']}}}};
const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});

async function open(page: Page) {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(NOW);
  await mockShell(page, {session: PRE_OPEN, alerts: {mode: 'live', as_of: NOW.toISOString(), view: 'alerts', alerts: []}});
}

test('T-1098 Trades pre-open: the list reads the shared waiting and nothing-today words', async ({page}) => {
  await open(page);
  // the Tracker answered, but has not read Kite fills yet today (no sync stamp): waiting, never "no positions"
  await page.route('**/mia-backend/tracker/api/tracker/personal/positions*', route => route.fulfill(json({as_of: NOW.toISOString(), items: [],
    day: {}, sync: {last_sync_status: null, last_ok_sync_at: null, market: 'CLOSED'}})));
  await page.route('**/mia-backend/tracker/api/tracker/personal/trades*', route => route.fulfill(json({items: [], totals: null})));
  await page.route('**/mia-backend/tracker/api/tracker/personal/prices*', route => route.fulfill(json({items: []})));
  await page.goto('/personal-trades');

  const openLane = page.getByTestId('lane-open').getByTestId('empty-state');
  await expect(openLane).toHaveAttribute('data-state', 'waiting', {timeout: 30_000});
  await expect(openLane).toContainText('Waiting for your Kite positions');
  await expect(openLane).toContainText('Expected from 09:15');
  const closed = page.getByTestId('lane-closed-today').getByTestId('empty-state');
  await expect(closed).toHaveAttribute('data-state', 'none');
  await expect(closed).toContainText('No trades closed today');
  await expect(closed).toContainText('Market opens at 09:15');
  // the KPI strip says the same words for a figure with no fills read yet
  await expect(page.locator('[data-kpi="wonlost"]')).toHaveAttribute('title', /Waiting for Kite fills · Expected from 09:15/);
  // the old page-specific texts are gone
  await expect(page.getByText('Nothing open right now, or Kite is not logged in', {exact: false})).toHaveCount(0);
});

test('T-1098 Insight pre-open: a card with no open interest yet reads the shared waiting words', async ({page}) => {
  await open(page);
  await mockInsightContext(page, F.CONTEXT_CONFIG);
  await page.route('**/api/market-insight/market/session*', route => route.fulfill(json({session_state: 'PRE_OPEN', is_market_open: false,
    current_time_ist: '09:05:00', provider: 'KITE'})));
  await page.route('**/api/market-insight/fyers/status*', route => route.fulfill(json(F.PROVIDER)));
  // the OI read answered without its largest-put / largest-call strikes (nothing recorded before the open)
  await page.route('**/api/market-insight/oi/analytics/NIFTY*', route => route.fulfill(json({...F.OI, walls: null, timestamp: NOW.toISOString()})));
  await page.route('**/api/market-insight/signals/atm-signals*', route => route.fulfill(json(F.ATM)));
  await page.route('**/api/market-insight/signals/smart-money/NIFTY*', route => route.fulfill(json(F.SMART_MONEY)));
  await page.route('**/api/market-insight/signals/decision/NIFTY*', route => route.fulfill(json(F.DECISION)));
  await page.route('**/api/market-insight/market/option-chain/NIFTY*', route => route.fulfill(json(F.CHAIN)));
  await page.route('**/api/market-insight/confluence/NIFTY*', route => route.fulfill(json(F.CONFLUENCE)));
  await page.goto('/market-insight');

  await expect(page.getByTestId('market-insight-screen')).toBeVisible({timeout: 30_000});
  const waiting = page.getByTestId('empty-state').filter({hasText: 'Waiting for the open interest read'});
  await expect(waiting).toHaveCount(1);
  await expect(waiting).toHaveAttribute('data-state', 'waiting');
  await expect(waiting).toContainText('Expected from 09:15');
  await expect(page.getByText('Needs the OI read', {exact: false})).toHaveCount(0);
});
