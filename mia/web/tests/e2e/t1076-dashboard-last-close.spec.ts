import {test, expect, type Page} from './support/test';
import {BASE_URL} from './support/env';

const PREOPEN = new Date('2026-10-19T06:30:00+05:30');
const OPEN = new Date('2026-10-19T09:16:00+05:30');
const CLOSE_CACHE = {
  version: 1,
  indices: {'NIFTY 50': {date: '2026-10-16', items: [
    {symbol: 'HDFCBANK', companyName: 'HDFC Bank Ltd.', sector: 'Financial Services', currentPrice: 812.4, dayChangePct: 1.25, quoteTimestamp: '2026-10-16T15:30:00+05:30'},
    {symbol: 'INFY', companyName: 'Infosys Ltd.', sector: 'Information Technology', currentPrice: 1450.1, dayChangePct: -0.75, quoteTimestamp: '2026-10-16T15:30:00+05:30'},
  ]}},
};
const MEMBERS = [
  {symbol: 'HDFCBANK', name: 'HDFC Bank Ltd.', sector: 'Financial Services', provider_symbol: 'NSE:HDFCBANK'},
  {symbol: 'INFY', name: 'Infosys Ltd.', sector: 'Information Technology', provider_symbol: 'NSE:INFY'},
];
const json = (body: unknown, status = 200) => ({status, contentType: 'application/json', body: JSON.stringify(body)});

async function mockDashboard(page: Page, withFirstTick = false) {
  const origin = new URL(BASE_URL).origin;
  await page.addInitScript(({key, value}) => localStorage.setItem(key, JSON.stringify(value)),
    {key: 'mia.dash.last-close.v1', value: CLOSE_CACHE});
  await page.route('**/*', async route => {
    const url = new URL(route.request().url());
    if (url.origin === origin && !url.pathname.startsWith('/api/') && !url.pathname.startsWith('/mia-backend/')) return route.continue();
    if (route.request().method() !== 'GET') return route.abort();
    return route.fulfill(json({detail: 'T-1076 fixture: endpoint not mocked'}, 503));
  });
  await page.route('**/mia-backend/server/broker/kite/dashboard/**', route => {
    const url = new URL(route.request().url());
    if (url.pathname.endsWith('/indices')) return route.fulfill(json({indices: [
      {symbol: 'NIFTY 50', provider_symbol: 'NSE:NIFTY 50', has_members: true},
    ]}));
    if (url.pathname.endsWith('/members')) return route.fulfill(json({status: 'AVAILABLE', source: 'fixture', members: MEMBERS}));
    return route.fulfill(json({quotes: url.searchParams.getAll('symbols').map(instrument => {
      const symbol = instrument.replace('NSE:', '');
      if (withFirstTick && symbol === 'HDFCBANK') return {instrument, last_price: 816.46, change_pct: 0.5,
        status: 'VALID', timestamp: OPEN.toISOString()};
      return {instrument, status: 'MISSING'};
    })}));
  });
  await page.route('**/mia-backend/orchestrator/api/market/indices*', route => route.fulfill(json({indices: [], vix: null, breadth: null})));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/monitor*', route => route.fulfill(json({counts: {}, alerts: [], queue: {items: []}, active: []})));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/alerts/acks*', route => route.fulfill(json({acks: []})));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/risk-day*', route => route.fulfill(json({open_risk: 0, legs: []})));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/premarket-plan*', route => route.fulfill(json({calendar: {events_today: []}, backdrop: {indices: {}}})));
  await page.route('**/mia-backend/server/session/today*', route => route.fulfill(json({checks: []})));
}

async function openDashboard(page: Page, time: Date, withFirstTick = false) {
  await page.setViewportSize({width: 1920, height: 911});
  await page.clock.setFixedTime(time);
  await mockDashboard(page, withFirstTick);
  await page.goto('/dashboard');
  await expect(page.locator('main[data-page="dashboard"][data-phase]')).toBeVisible({timeout: 30_000});
}

test('T-1076 pre-open uses last close values and labels the session date', async ({page}) => {
  await openDashboard(page, PREOPEN);

  const heat = page.getByTestId('heatmap');
  const hdfc = heat.getByRole('button', {name: /HDFCBANK/});
  await expect(page.getByTestId('heat-age')).toHaveText('last close · Fri 16 Oct');
  // T-2120: a last-close tile shows the day's % change; its price is in the tile's label
  await expect(hdfc).toContainText('+1.25%');
  await expect(hdfc).toHaveAttribute('aria-label', /last close ₹812\.40/);
  await expect(hdfc).not.toHaveAttribute('data-missing', 'true');
  // T-1394 port: the Sectors and Biggest moves cards carry the template age chip, closed for last-session values (T-1445
  // wording "Closed · HH:MM", the snapshot's stamp); the session date is on the heatmap's footer (heat-age above), one place
  await expect(page.locator('[data-card="sectors"] .ui-card-head .ui-age')).toHaveText('Closed · 15:30');
  await expect(page.getByTestId('sector-bars')).toContainText('Financials');
  await expect(page.locator('[data-card="moves"] .ui-card-head .ui-age')).toHaveText('Closed · 15:30');
  await expect(page.getByTestId('movers-bars')).toContainText('HDFCBANK');
  await expect(heat).not.toContainText('no quote');
});

test('T-1076 first current-session quote replaces cached close values', async ({page}) => {
  await openDashboard(page, OPEN, true);

  await expect(page.getByTestId('heatmap')).toContainText('▲ +0.50%');
  await expect(page.getByTestId('heatmap')).not.toContainText('₹812.40');
  await expect(page.getByTestId('heat-age')).not.toHaveText('last close · Fri 16 Oct');
});
