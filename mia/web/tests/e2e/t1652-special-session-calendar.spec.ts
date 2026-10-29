import {test, expect, type Page} from './support/test';
import {BASE_URL} from './support/env';
import {mockOptions} from './support/sweep-pages';
import {configContextFixture, mockConfigContext} from './support/config-context';
import * as F from '../market-insight-fixtures.js';

// T-1652: the Options page's expiry facts and ΔOI baseline, and the checks page's MIS square-off on an expiry day, take
// the day from the server schedule reader (config/session_days.json from mia/market_schedule.py), so Diwali Muhurat on
// Sun 8 Nov 2026 (NSE/FAOP/76940) is a session. Mocked backends (SIMULATED payloads), fixed clock, MIA's real config.
// Old behaviour: Options used a weekday + market_calendar.json rule, so Mon 9 Nov's previous session was Fri 6 Nov and the
// sessions left from Sat 7 Nov to the Mon 9 Nov expiry were 1; the checks page printed Zerodha's regular-day MIS 15:26
// (broker_rules.yaml) on the Muhurat session, for which Zerodha has published no square-off time.
// FUNCTIONAL: the right previous session, session count, holiday shift and MIS answer. UX: the trader reads the expiry
// facts in the At the money drawer and the MIS line at the top of the calendar check, never a regular-day time.

async function optionsAt(page: Page, instant: string, day: string) {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(instant));
  await mockOptions(page);
  await page.route('**/api/market-insight/market/session*', r => r.fulfill({status: 200, contentType: 'application/json',
    body: JSON.stringify({...F.OPEN, current_date_ist: day})}));
  await page.route('**/api/market-insight/oi/analytics/*', r => r.fulfill({status: 200, contentType: 'application/json',
    body: JSON.stringify({...F.OI, expiry: '2026-11-09', timestamp: `${day}T10:04:30+05:30`})}));
  await page.goto('/market-insight');
  const screen = page.getByTestId('market-insight-screen');
  await expect(screen).toContainText('25000', {timeout: 30_000});
  await page.locator('[data-kpi="atm"]').click();
  return {screen, drawer: page.locator('.ui-drawer[data-open="true"]')};
}

test('T-1652 Options, Mon 9 Nov: previous session is the Muhurat Sunday; 9 Nov series shifted for the 10 Nov holiday', async ({page}) => {
  const {screen, drawer} = await optionsAt(page, '2026-11-09T10:05:00+05:30', '2026-11-09');
  await expect(screen).toContainText('vs previous session (08 Nov)');
  await expect(screen).not.toContainText('vs previous session (06 Nov)');
  await expect(drawer).toContainText('Holiday shift: Tue 10 Nov is an exchange holiday');
  await expect(drawer).toContainText('1 trading sessions incl. today');
});

test('T-1652 Options, Sat 7 Nov: the Muhurat session counts toward the Mon 9 Nov expiry', async ({page}) => {
  const {drawer} = await optionsAt(page, '2026-11-07T10:05:00+05:30', '2026-11-07');
  await expect(drawer).toContainText('2 trading sessions incl. today');
});

async function checksAt(page: Page, instant: string, expiry: string, misToday?: Record<string, unknown>) {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(instant));
  const app = new URL(BASE_URL);
  await page.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url());
    if (!['GET', 'HEAD', 'OPTIONS'].includes(request.method())) return route.abort();
    if (url.origin === app.origin && (url.pathname === '/system' || url.pathname.startsWith('/_next/'))) return route.continue();
    if (url.pathname.endsWith('/api/orchestrator/contract-facts')) return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({
      ready_time_ist: '08:35', symbols: {
        // SIMULATED contract: whether an expiry can fall on a Muhurat session is an open rule question, not decided here
        NIFTY: {symbol: 'NIFTY', lot_size: 65, expiries: [expiry, '2026-11-17'], nearest_expiry: expiry, state: 'FRESH', kite_fetched_at: instant},
      }, config_drift: {},
    })});
    return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({mode: 'SIMULATED', items: [], checks: [], symbols: []})});
  });
  // T-2180: the server's per-day MIS answer (facts.misToday, market_contracts/broker_mis.py); registered after the
  // catch-all, so it wins. SIMULATED body; without it the generated fixture answers (its day is not 8 Nov: not known).
  if (misToday) { const base = configContextFixture(); await mockConfigContext(page, {over: {facts: {...base.facts, misToday}}}); }
  await page.goto('/system?view=checks');
  const cal = page.locator('[data-system-view="checks"] [data-check="cal"]');
  await expect(cal).toContainText('EXPIRES TODAY', {timeout: 30_000});
  return cal;
}

for (const instant of ['2026-11-08T14:30:00+05:30', '2026-11-08T16:00:00+05:30']) {
  test(`T-1652 checks, Muhurat ${instant.slice(11, 16)}: Zerodha MIS is not available, never the regular 15:26`, async ({page}) => {
    const cal = await checksAt(page, instant, '2026-11-08');
    // T-1728: the checks say it in words (old: 'Zerodha MIS UNAVAILABLE (...)')
    await expect(cal).toContainText('Zerodha MIS not available (Zerodha has not published MIS square-off times for Diwali Muhurat trading)');
    await expect(cal).not.toContainText('Zerodha MIS 15:26');
  });
}

test('T-1652 checks, Mon 9 Nov expiry: the regular Zerodha MIS 15:26', async ({page}) => {
  const cal = await checksAt(page, '2026-11-09T10:00:00+05:30', '2026-11-09');
  await expect(cal).toContainText('Zerodha MIS 15:26 (broker rules)');   // the page words config file names plainly
});

test("T-2180 checks, Muhurat 14:30 with Zerodha's cited times: each segment and the citation, never 'not available'", async ({page}) => {
  const cal = await checksAt(page, '2026-11-08T14:30:00+05:30', '2026-11-08', {day: '2026-11-08', special: true, fo: '15:26',
    cas_stocks: '15:12', non_cas_stocks: '15:25', source: 'mia/config/broker_rules.yaml zerodha.special_sessions',
    evidence: [{url: 'https://zerodha.com/marketintel/bulletin/461711/muhurat-trading', title: 'Zerodha bulletin 461711', retrieved: '2026-10-29'}]});
  await expect(cal).toContainText('Zerodha MIS 15:26 (Zerodha bulletin 461711, checked 29 Oct 2026)');
  await expect(cal).toContainText('F&O contracts 15:26 · stocks with F&O 15:12 · other stocks 15:25');
  await expect(cal).not.toContainText('Zerodha MIS not available');
});
