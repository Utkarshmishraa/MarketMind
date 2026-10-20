import {test, expect} from './support/test';
import {BASE_URL} from './support/env';
import audit from '../../../../../../tests/e2e/cls-check.cjs';
import * as F from '../market-insight-fixtures.js';

// Evidence checks only. No product fix, live backend, broker call or account secret.
async function setup(page, at = audit.NOW) {
  await page.clock.setFixedTime(new Date(at));
  await audit.mock(page, BASE_URL);
}

test('FT-24 recorder scheduled stop is a passing check after close', async ({page}) => {
  await setup(page, '2026-10-08T17:00:00+05:30');
  await page.route('**/mia-backend/athena/session/today*', route => route.fulfill({json: {checked_at: '2026-10-08T17:00:00+05:30',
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

test('FT-31 Chat keeps its current redirect contract on a phone', async ({page}, info) => {
  await setup(page);
  await page.setViewportSize({width: 390, height: 844});
  let target = '';
  await page.route('**/chat', async route => {
    const response = await route.fetch({maxRedirects: 0});
    expect(response.status()).toBe(307);
    target = response.headers()['location'];
    expect(new URL(target).searchParams.get('tab')).toBe('knowledge');
    return route.fulfill({contentType: 'text/html', body: '<main><h1>SIMULATED AIAD redirect target</h1></main>'});
  });
  await page.goto('/chat');
  await expect(page.getByRole('heading')).toContainText('SIMULATED AIAD');
  await info.attach('redirect-scope', {body: JSON.stringify({target, aiadPhoneGeometryVerified: false}), contentType: 'application/json'});
});

test('FT-32 and FT-50 Batches uses IST and a working manual ban-list form', async ({page}) => {
  await setup(page);
  await page.route('**/api/orchestrator/batch-health*', route => route.fulfill({json: {observed_at: '2026-10-05T12:20:35Z', jobs: [], alerts: [], ban_list: {trading_day: true, session: '2026-10-08', loaded: false}}}));
  const posted = [];
  await page.route('**/api/orchestrator/ban-list', route => {
    if (route.request().method() === 'POST') posted.push(route.request().postDataJSON());
    return route.fulfill({json: {set: 2, as_of: '2026-10-08'}});
  });
  await page.goto('/system');
  await expect(page.locator('[data-system-section="services"]'), 'T-1022: open without a click').toHaveAttribute('open', '');
  await expect(page.locator('[data-system-section="services"] > summary')).toContainText('Read 5 Oct 2026, 17:50 IST');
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
  const settings = page.locator('[data-system-section="settings"]');
  await expect(settings, 'T-1022: open without a click').toHaveAttribute('open', '');
  await settings.getByRole('searchbox', {name: 'Search settings'}).fill('Database Size');
  await expect(settings).toContainText('225.4 MB');
  await expect(page.locator('main')).not.toContainText('236318720');
});

test('FT-34 chart displays a rejected parameter response without crashing', async ({page}) => {
  await setup(page);
  await page.route('**/zerodha/candles/history*', route => route.fulfill({status: 422, json: {detail: 'Unsupported interval (SIMULATED validation fixture)'}}));
  await page.goto('/chart');
  await expect(page.getByTestId('chart-v2')).toContainText('Unsupported interval (SIMULATED validation fixture)');
});

test('FT-38 System renders an Insight healthy service result', async ({page}) => {
  await setup(page);
  await page.route('**/system/links*', route => route.fulfill({json: {items: [{name: 'Insight', group: 'Market data', status: 'UP',
    description: 'SIMULATED local runtime probe healthy', url: 'http://127.0.0.1:8004/api/runtime'}]}}));
  await page.goto('/system');
  await expect(page.locator('[data-system-section="services"]'), 'T-1022: open without a click').toHaveAttribute('open', '');
  await expect(page.locator('main')).toContainText('Insight');
  await expect(page.getByRole('listitem', {name: 'SIMULATED local runtime probe healthy'})).toBeVisible();
  // T-1022: the sections load independently; end only after every read settled (a late request otherwise ran its mocked
  // route callback after the test ended: 'Test ended while running route callback')
  await expect(page.getByText('Checking nightly jobs…')).toHaveCount(0);
  await expect(page.getByText('Loading settings…')).toHaveCount(0);
});

test('FT-40 carried-event label and date observation', async ({page}, info) => {
  await setup(page);
  const p = {id: 'carried-sim', status: 'OPEN', display_name: 'SIMULATED NIFTY OCT 25000 CE', tradingsymbol: 'NIFTY26OCT25000CE',
    underlying: 'NIFTY', exchange: 'NFO', kind: 'OPTION', side: 'BUY', quantity: 65, lot_size: 65, lots: 1, avg_price: 100,
    opened_at: '2026-10-07T06:20:00+05:30', events: [{type: 'PERSONAL_OPENED', at: '2026-10-07T06:20:00+05:30'}]};
  await page.route('**/mia-backend/tracker/api/tracker/personal/positions*', route => route.fulfill({json: {items: [p], day: {open_legs: 1}, as_of: audit.NOW}}));
  await page.route('**/mia-backend/tracker/api/tracker/personal/trades*', route => route.fulfill({json: {items: []}}));
  await page.goto('/personal-trades?pt=v2');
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
  // T-1141: the session (with its entry cut-off) is shown once, in the app's top bar
  await expect(page.getByTestId('shell-header-status').locator('[data-chip="phase"]')).toContainText('entries to 15:15');
});


test('FT-31 AIAD Knowledge phone geometry on the current web build', async ({page}, info) => {
  const base = process.env.AIAD_WEB_BASE_URL || 'http://127.0.0.1:3110';
  await page.setViewportSize({width: 390, height: 844});
  await page.clock.setFixedTime(new Date(audit.NOW));
  await mockAiad(page, base);
  await page.goto(base + '/?tab=knowledge');
  await expect(page.getByRole('tab', {name: 'Knowledge', exact: true})).toHaveAttribute('aria-selected', 'true');
  const metrics = await page.evaluate(() => ({width: innerWidth, documentWidth: document.documentElement.scrollWidth,
    overflowing: [...document.querySelectorAll('main, [role="tabpanel"]')].map(el => ({class: el.className, width: el.clientWidth, content: el.scrollWidth}))}));
  expect(metrics.documentWidth).toBeLessThanOrEqual(metrics.width + 1);
  expect(metrics.overflowing.every(item => item.content <= item.width + 1)).toBe(true);
  await info.attach('AIAD-Knowledge-phone', {body: JSON.stringify(metrics), contentType: 'application/json'});
  console.log('[FT-31-AIAD] ' + JSON.stringify(metrics));
});

async function mockAiad(page, base) {
  await page.route('**/*', route => {
    const url = new URL(route.request().url());
    if (url.origin === new URL(base).origin && !url.pathname.startsWith('/api/') && !url.pathname.startsWith('/aiad-backend/')) return route.continue();
    const body = url.pathname.endsWith('/market/analytics') ? {overall: {n_closed: 0, wins: 0, losses: 0, reliability: {label: 'insufficient', note: 'SIMULATED'}}, breakdowns: {}, excluded: {}, warnings: []}
      : url.pathname.endsWith('/knowledge/metrics') ? {documents: {count: 0, chunks: 0}}
      : url.pathname.endsWith('/knowledge/search') ? {query: 'SIMULATED', count: 0, results: []}
        : url.pathname.endsWith('/status') ? {healthy: true, ollama: {status: 'ok'}, models: [], warnings: [], hardware: {environment: 'SIMULATED', cpu: {model: 'fixture', physical_cores: 8, logical_cores: 16, utilization_percent: 3}, ram: {used: 1, total: 8, available: 7}, gpus: [], missing: []}}
          : {items: [], assessments: [], models: []};
    return route.fulfill({json: body});
  });
}


test('FT-32 AIAD Market timestamp observation', async ({page}, info) => {
  const base = process.env.AIAD_WEB_BASE_URL || 'http://127.0.0.1:3110';
  await page.clock.setFixedTime(new Date(audit.NOW));
  await mockAiad(page, base);
  await page.route('**/api/aiad/market/status', route => route.fulfill({json: {reachable: true, mia_url: 'SIMULATED', decision: {
    decision_id: 'SIMULATED', instrument: 'SIMULATED NIFTY', decision: 'WAIT', mode: 'SHADOW', created_at: '2026-10-07T05:10:00+00:00',
    setup_state: 'WAIT', regime: 'UNKNOWN', risk_status: 'UNAVAILABLE', data_quality: {level: 'UNKNOWN', reasons: ['SIMULATED'], max_age_seconds: null}, reasons: []}}}));
  await page.goto(base + '/?tab=market');
  const card = page.locator('.decision-card');
  await expect(card).toBeVisible();
  const text = await card.innerText();
  const observation = {text, rawIsoVisible: text.includes('2026-10-07T05:10:00+00:00')};
  console.log('[FT-32-AIAD] ' + JSON.stringify(observation));
  await info.attach('AIAD-Market-time', {body: JSON.stringify(observation), contentType: 'application/json'});
});
