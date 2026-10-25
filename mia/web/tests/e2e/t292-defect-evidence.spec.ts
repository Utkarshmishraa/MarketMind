import {test, expect} from './support/test';
import {BASE_URL} from './support/env';
import audit from '../../../../tests/e2e/cls-check.cjs';
import * as F from '../market-insight-fixtures.js';

// Evidence checks only. No product fix, live backend, broker call or account secret.
async function setup(page, at = audit.NOW) {
  await page.clock.setFixedTime(new Date(at));
  await audit.mock(page, BASE_URL);
}

test('FT-24 recorder scheduled stop is a passing check after close', async ({page}) => {
  await setup(page, '2026-10-08T17:00:00+05:30');
  await page.route('**/mia-backend/server/session/today*', route => route.fulfill({json: {checked_at: '2026-10-08T17:00:00+05:30',
    checks: [{name: 'Session recorder', status: 'PASS', detail: 'Stopped as scheduled (SIMULATED)'}]}}));
  const batchHealthResponse = page.waitForResponse(response => response.url().includes('/api/orchestrator/batch-health') && response.status() === 200);
  await page.goto('/system?view=checks');   // T-1072: the full checks are the Checks and notes tab
  const recorder = page.locator('[data-check="rec"]');
  await expect(recorder).toHaveAttribute('data-state', 'PASS');
  await expect(recorder).toContainText('Stopped as scheduled');
  await batchHealthResponse;
});

test('FT-29 and FT-39 native Insight reads computed routes and labels Kite', async ({page}) => {
  await setup(page, new Date(F.NOW).toISOString());
  await page.route('**/api/market-insight/**', route => {
    const p = new URL(route.request().url()).pathname;
    const body = p.endsWith('/context') ? F.CONTEXT_CONFIG : p.endsWith('/market/session') ? F.OPEN
      : p.endsWith('/market/indices') ? F.INDICES : p.endsWith('/fyers/status') ? F.PROVIDER
        : p.includes('/oi/analytics/') ? F.OI : p.includes('/option-chain/') ? F.CHAIN
          : p.includes('/signals/atm-signals') ? F.ATM : p.includes('/signals/smart-money/') ? F.SMART_MONEY
            : p.includes('/signals/decision/') ? F.DECISION : {};
    return route.fulfill({json: body});
  });
  await page.goto('/market-insight');
  await expect(page.getByTestId('market-insight-source')).toBeVisible();
  await expect(page.locator('main')).not.toContainText('FYERS');
  const statuses = await page.evaluate(async () => {
    const urls = ['NIFTY', 'BANKNIFTY'].flatMap(symbol => ['decision', 'smart-money'].map(kind => `/api/market-insight/signals/${kind}/${symbol}`));
    return Promise.all(urls.map(async url => ({url, status: (await fetch(url)).status})));
  });
  expect(statuses.map(s => s.status)).toEqual([200, 200, 200, 200]);
});

test('FT-31 Chat lands on the in-app News › Knowledge page on a phone (T-1225: no separate AIAD app)', async ({page}) => {
  await setup(page);
  await page.setViewportSize({width: 390, height: 844});
  const response = await page.request.get('/chat', {maxRedirects: 0});
  expect(response.status()).toBe(307);
  const location = new URL(response.headers()['location'], 'http://x');
  expect(location.pathname + location.search).toBe('/news?tab=knowledge');   // T-1403
});

test('FT-32 and FT-50 Batches uses IST and a working manual ban-list form', async ({page}) => {
  await setup(page);
  // T-1394 port: the jobs section is the "Nightly jobs" card (always open, no <details>); its IST time is each job's
  // last run, so the fixture carries one job finished at the old read stamp (12:20:35 UTC = 17:50 IST)
  await page.route('**/api/orchestrator/batch-health*', route => route.fulfill({json: {observed_at: '2026-10-05T12:20:35Z',
    jobs: [{job: 'ban_list', session: '2026-10-05', status: 'SUCCESS', finished_at: '2026-10-05T12:20:35Z'}], alerts: [],
    ban_list: {trading_day: true, session: '2026-10-08', loaded: false}}}));
  const posted = [];
  await page.route('**/api/orchestrator/ban-list', route => {
    if (route.request().method() === 'POST') posted.push(route.request().postDataJSON());
    return route.fulfill({json: {set: 2, as_of: '2026-10-08'}});
  });
  await page.goto('/system');
  const jobs = page.locator('[data-card="jobs"]');
  await expect(jobs, 'T-1022: open without a click (a card, not a folded section)').toBeVisible({timeout: 30_000});
  await expect(jobs).toContainText('5 Oct 2026, 17:50 IST');
  await expect(jobs).not.toContainText('12:20');
  const panel = page.locator('details[aria-label="Load F&O ban list"]');
  // T-1141: a missing list is flagged in the panel title; the panel no longer opens itself (that shifted the page)
  await expect(panel).toHaveAttribute('data-missing', 'true');
  await expect(panel.locator('summary')).toContainText("today's list is missing");
  await panel.locator('summary').click();
  await expect(panel).toHaveAttribute('open', '');
  await panel.getByLabel('Ban list text').fill('SAIL, AMBUJACEM');
  await panel.getByLabel('Trade date', {exact: true}).fill('2026-10-08');
  await panel.getByRole('button', {name: 'Load', exact: true}).click();
  await expect(panel).toContainText('Loaded 2 symbols for 2026-10-08');
  expect(posted).toEqual([{symbols: ['SAIL', 'AMBUJACEM'], as_of: '2026-10-08', source: 'MANUAL'}]);
  await expect(page.locator('main')).not.toContainText('POST /api/orchestrator/ban-list');
});

test('FT-33 System settings can display the human-readable database value', async ({page}) => {
  await setup(page);
  await page.route('**/api/orchestrator/settings-overview*', route => route.fulfill({json: {settings: [{key: 'Database Size', group: 'System', value: '225.4 MB'}]}}));
  await page.goto('/system');
  // T-1394 port (T-1403): every setting is one click away: the "Every setting" card opens them, searchable, in the drawer
  // (they are no longer a folded section read on load: the 56 KB read happens when opened)
  await page.locator('[data-card="settings"] .ui-card-title').click({timeout: 30_000});
  const settings = page.locator('.ui-drawer[data-open="true"]');
  await expect(settings.getByTestId('system-settings')).toBeVisible();
  await settings.getByRole('searchbox', {name: 'Search settings'}).fill('Database Size');
  await expect(settings).toContainText('225.4 MB');
  await expect(page.locator('main')).not.toContainText('236318720');
  // the shared fixture's batch-health route may still be waiting on a frame when the checks above are done
  await page.unrouteAll({behavior: 'ignoreErrors'});
});

test('FT-34 chart displays a rejected parameter response without crashing', async ({page}) => {
  await setup(page);
  await page.route('**/zerodha/candles/history*', route => route.fulfill({status: 422, json: {detail: 'Unsupported interval (SIMULATED validation fixture)'}}));
  await page.goto('/chart');
  await page.getByTestId('live-chart-load').click();
  await expect(page.getByTestId('chart')).toContainText('Unsupported interval (SIMULATED validation fixture)');
});

// FT-38 (System renders an Insight healthy probe result from GET /system/links) is retired with the probe list (T-1286):
// System's service health is the operations-board cards, covered by t1286-system-ai-single-home.spec.ts.

test('FT-40 carried-event label and date observation', async ({page}, info) => {
  await setup(page);
  const p = {id: 'carried-sim', status: 'OPEN', display_name: 'SIMULATED NIFTY OCT 25000 CE', tradingsymbol: 'NIFTY26OCT25000CE',
    underlying: 'NIFTY', exchange: 'NFO', kind: 'OPTION', side: 'BUY', quantity: 65, lot_size: 65, lots: 1, avg_price: 100,
    opened_at: '2026-10-07T06:20:00+05:30', events: [{type: 'PERSONAL_OPENED', at: '2026-10-07T06:20:00+05:30'}]};
  await page.route('**/mia-backend/tracker/api/tracker/personal/positions*', route => route.fulfill({json: {items: [p], day: {open_legs: 1}, as_of: audit.NOW}}));
  await page.route('**/mia-backend/tracker/api/tracker/personal/trades*', route => route.fulfill({json: {items: []}}));
  await page.goto('/personal-trades');
  await page.getByTestId('trade-row').first().click();
  const events = page.getByTestId('trade-events');
  await expect(events).toContainText('Personal opened');
  await expect(events).not.toContainText('PERSONAL_OPENED');
  await events.scrollIntoViewIfNeeded();
  const text = await events.innerText();
  await expect(events).toContainText('06:20');
  const observation = {text, fullDateVisible: /7 Oct|07 Oct|2026-10-07/.test(text)};
  console.log('[FT-40] ' + JSON.stringify(observation));
  await info.attach('carried-event-observation', {body: JSON.stringify(observation), contentType: 'application/json'});
});

test('FT-53 current chart displays the schedule-based entry close', async ({page}) => {
  await setup(page);
  await page.route('**/api/orchestrator/session/mode*', route => route.fulfill({json: {mode: 'LIVE', session: 'ACTIVE', trading_day: true, calendar_verified: true}}));
  await page.goto('/chart');
  await page.getByTestId('live-chart-load').click();
  // T-1399: the session (with its entry cut-off in its full words) is shown once, in the Market & status panel
  await expect(page.getByTestId('market-panel').locator('[data-chip="phase"]')).toHaveAttribute('title', /entries to 15:15/);
});
