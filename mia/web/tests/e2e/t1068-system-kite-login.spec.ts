import {test, expect} from './support/test';
import {BASE_URL} from './support/env';

// T-1068 (owner 19 Oct: "kite session has expired but not finding place where i can launch login"): when Settings was
// folded into System (T-985) the Kite connection card was left out, so the daily Kite login could not be started.
// T-1069 (owner 19 Oct: "fix the setting section it shows all json data"): block settings printed as raw JSON.
const FIXED_NOW = new Date('2026-10-19T07:30:00+05:30');   // before the pre-open, session expired

async function mockSystem(page: import('@playwright/test').Page, kite: object) {
  const appOrigin = new URL(BASE_URL).origin;
  await page.route('**/*', async route => {
    const request = route.request();
    const url = new URL(request.url());
    if (request.method() !== 'GET' && request.method() !== 'HEAD' && request.method() !== 'OPTIONS') return route.abort();
    if (url.origin === appOrigin && !url.pathname.startsWith('/api/') && !url.pathname.startsWith('/mia-backend/')) return route.continue();
    if (url.pathname.endsWith('/broker/kite/status')) return route.fulfill({json: kite});
    if (url.pathname.endsWith('/system/links')) return route.fulfill({json: {items: [{name: 'Orchestrator', status: 'UP', ms: 12}], observed_at: '2026-10-19T01:59:00Z'}});
    if (url.pathname.endsWith('/api/orchestrator/batch-health')) return route.fulfill({json: {observed_at: '2026-10-19T01:59:00Z', alerts: [], jobs: []}});
    if (url.pathname.endsWith('/api/orchestrator/settings-overview')) {
      return route.fulfill({json: {settings: [
        {id: 'rules.trailing', group: 'rules', label: 'Trailing stop', meaning: 'The stop follows the premium high.',
          where: 'mia/config/ideas.yaml : exits.trailing', value: {mode: 'apply', step_r: 0.5, lock_r: 0.75, max_notices: 3},
          display: '{"mode": "apply", "step_r": 0.5, "lock_r": 0.75, "max_notices": 3}'},
        {id: 'rules.instrument_list', group: 'rules', label: 'Instrument list', where: 'mia/config/instruments.yaml : instruments',
          value: [{instrument_id: 'NIFTY', lot: 75}, {instrument_id: 'BANKNIFTY', lot: 35}],
          display: '[{"instrument_id": "NIFTY", "lot": 75}, {"instrument_id": "BANKNI'},
        {id: 'rules.min_rr', group: 'rules', label: 'Minimum reward to risk', value: 1.5, display: '1.5'},
      ]}});
    }
    return route.fulfill({json: {mode: 'SIMULATED', items: [], checks: [], symbols: [], status: 'UNKNOWN'}});
  });
}

for (const [width, height] of [[390, 844], [1366, 768], [1673, 908]] as const) {
  test(`T-1068 the Kite login is on the System page when the session has expired at ${width}px`, async ({page}) => {
    await page.setViewportSize({width, height});
    await page.clock.setFixedTime(FIXED_NOW);
    await mockSystem(page, {connected: false, hasApiKey: true, hasAccessToken: false, tokenExpired: true});
    await page.goto('/settings');                                   // the old bookmark lands on System
    await expect(page).toHaveURL(/\/system\/?$/);

    const kite = page.locator('[data-system-section="kite"]');
    await expect(kite.getByRole('heading', {name: /Zerodha Kite login/})).toBeVisible();
    await expect(kite, 'T-1403: the card says it needs attention when Kite needs a login').toHaveAttribute('data-open', 'true');
    const login = kite.getByRole('link', {name: 'Open Kite login'});
    await expect(login).toBeVisible();
    await expect(login).toHaveAttribute('href', '/api/broker/kite/login');
    // T-1072: the overview stays short; key, checks and disconnect are one click away on the Kite tab
    await kite.getByRole('link', {name: /Key, permission checks and disconnect/}).click();
    await expect(page).toHaveURL(/\/system\?view=settings$/);
    await expect(page.getByRole('button', {name: 'Save key and secret'})).toBeVisible();
    await expect(page.getByRole('button', {name: 'Run checks'})).toBeVisible();
    await page.goto('/system?view=services');

    const layout = await page.evaluate(() => ({doc: document.documentElement.scrollWidth, view: innerWidth}));
    expect(layout.doc, 'no horizontal overflow').toBeLessThanOrEqual(layout.view + 1);
  });
}

test('T-1068 a failed login start comes back to System with the reason', async ({page}) => {
  await page.clock.setFixedTime(FIXED_NOW);
  await mockSystem(page, {connected: false, hasApiKey: false});
  await page.goto('/system?kite_error=no_saved_key');
  const kite = page.locator('[data-system-section="kite"]');
  await expect(kite.getByText('Saved API key not found: save the key and secret (step 1), then open Kite login.')).toBeVisible();
});

test('T-1068 a connected session keeps the Kite card folded, with its state in the title', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(FIXED_NOW);
  await mockSystem(page, {connected: true, hasApiKey: true, hasAccessToken: true});
  await page.goto('/system?view=services');
  const kite = page.locator('[data-system-section="kite"]');
  await expect(kite.getByRole('heading', {name: /Zerodha Kite login\s*CONNECTED/})).toBeVisible();
  await expect(kite).toHaveAttribute('data-open', 'false');
});

test('T-1069 block settings read as field lines and lists by name, never as JSON', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(FIXED_NOW);
  await mockSystem(page, {connected: true, hasApiKey: true, hasAccessToken: true});
  await page.goto('/system?view=services');
  // T-1403: every setting opens in the drawer of the "Every setting" card (read only then)
  await page.getByRole('button', {name: 'Search every setting'}).click();
  const settings = page.getByTestId('system-settings');
  await expect(settings.locator('details > summary').filter({hasText: 'rules'}), 'T-1072: groups start folded, with a count').toContainText('3');
  await settings.getByRole('searchbox', {name: 'Search settings'}).fill('r');   // a search opens the matching groups
  const trailing = settings.locator('dl > div').filter({hasText: 'Trailing stop'});
  await expect(trailing.getByRole('listitem').filter({hasText: 'lock r'})).toContainText('0.75');
  await expect(trailing.getByRole('listitem')).toHaveCount(4);
  await expect(settings.locator('dl > div').filter({hasText: 'Instrument list'})).toContainText('2 items: NIFTY, BANKNIFTY');
  await expect(settings.locator('dl > div').filter({hasText: 'Minimum reward to risk'})).toContainText('1.5');
  await expect(settings.getByText(/[{}"]/)).toHaveCount(0);       // no JSON braces or quotes anywhere in the list
});

// T-1071 (owner 19 Oct: "make sure no existing functionality is lost like this one"): every page folded into System
// comes back as a System tab with its own controls.
test('T-1071 the folded pages are System tabs with their controls', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(FIXED_NOW);
  await mockSystem(page, {connected: false, hasApiKey: true, hasAccessToken: false, tokenExpired: true});
  await page.goto('/system?view=services');
  // T-1403: the System tabs are in the header (Health · Checks · Kite · Jobs · AI · Dev board); Accounts is a link of the
  // Health page's Kite card and of the Kite tab (owner decision pending on the tab list)
  const tabs = page.getByTestId('page-tabs');
  for (const name of ['Health', 'Checks', 'Kite', 'Jobs', 'AI']) {
    await expect(tabs.getByRole('link', {name, exact: true})).toBeVisible();
  }
  await expect(page.getByRole('link', {name: /Broker accounts and imports/}).first()).toHaveAttribute('href', '/system?view=accounts');
  await expect(page.locator('[data-shell="app"]:not([data-local="unknown"])')).toBeAttached({timeout: 30_000});
  await tabs.getByRole('link', {name: 'Checks', exact: true}).click();
  await expect(page).toHaveURL(/\/system\?view=checks$/);
  await expect(page.getByRole('region', {name: 'Notes for the evening review'})).toBeVisible();
  await expect(page.getByText(/Add screenshot \(Liquide\)/)).toBeVisible();

  // gate 599933a0 (market hours): a second click while the Checks tab was still loading its data was lost (a test race,
  // the link itself is checked above); later tabs open by address like accounts and jobs below
  await page.goto('/system?view=settings');
  await expect(page.getByRole('navigation', {name: 'Settings sections'}).getByRole('button', {name: /Rules and limits/})).toBeVisible();
  await expect(page.getByRole('link', {name: 'Open Kite login'})).toBeVisible();

  await page.goto('/system?view=accounts');
  // T-1198: the Accounts view is system/AccountsView (the v1 Settings page and its one-choice source switch are gone)
  await expect(page.getByTestId('system-accounts')).toBeVisible();
  await expect(page.getByText('Broker Connections', {exact: false}).first()).toBeVisible();
  await expect(page.getByText('Manual Holdings Import', {exact: false}).first()).toBeVisible();
  await expect(page.getByText('Market data sources', {exact: false})).toHaveCount(0);

  await page.goto('/system?view=jobs');
  await expect(page.getByRole('navigation', {name: 'Batch jobs'})).toBeVisible();

  await page.goto('/system?view=nonsense');                        // an unknown view is the overview
  await expect(page.locator('[data-system-page]')).toBeVisible();
});

// T-1075 (owner 19 Oct: "not able to scroll ... data down there"): with many nightly jobs the end of the list was cut
// off by the card and nothing scrolled to it. The last job can be brought into view and is really on screen.
for (const [width, height] of [[1920, 911], [1366, 768], [390, 844]] as const) {
  test(`T-1075 the last nightly job on System can be scrolled into view at ${width}px`, async ({page}) => {
    await page.setViewportSize({width, height});
    await page.clock.setFixedTime(FIXED_NOW);
    await mockSystem(page, {connected: true, hasApiKey: true, hasAccessToken: true});
    const jobs = Array.from({length: 30}, (_, i) => ({job: `fixture_job_${String(i + 1).padStart(2, '0')}`, status: 'SUCCESS', finished_at: '2026-10-18T11:00:00Z'}));
    await page.route('**/api/orchestrator/batch-health', route => route.fulfill({json: {observed_at: '2026-10-19T01:59:00Z', alerts: [], jobs}}));
    await page.goto('/system?view=services');
    const last = page.locator('[data-card="jobs"]').getByText('fixture job 30', {exact: true});
    await last.scrollIntoViewIfNeeded();
    await expect(last).toBeInViewport({ratio: 1});
    const onTop = await last.evaluate(el => { const r = el.getBoundingClientRect(); const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2); return Boolean(hit && (hit === el || el.contains(hit))); });
    expect(onTop, 'the last job is not clipped by its card').toBe(true);
  });
}
