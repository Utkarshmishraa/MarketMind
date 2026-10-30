import {test, expect} from './support/test';
import {BASE_URL} from './support/env';
import {BOARD_AI_ON} from './support/ops-board-fixture';

// T-1022 (owner 18 Oct): on the System page the cards spanned only ~75% of a wide screen (a 1500 px cap), two of the
// three sections started collapsed so details were not shown, and the services card scrolled inside itself.
const FIXED_NOW = new Date('2026-10-19T11:00:00+05:30');
const SERVICES = ['Market feed', 'AI service API', 'Orchestrator', 'Trade Tracker', 'Insight data', 'Signal engine',
  'Scheduler', 'AI app', 'Nightly jobs', 'Watchdog'].map((name, i) => ({name, group: 'Services', status: i === 8 ? 'DEGRADED' : 'UP', ms: 10 + i}));
const JOBS = ['backtest_run', 'fetch_history', 'certify', 'ban_list', 'market_events', 'snapshot', 'reports', 'retention']
  .map(job => ({job, module: `batch.${job}`, session: '2026-10-17', status: 'SUCCESS', started_at: '2026-10-19T01:30:00Z', finished_at: '2026-10-19T01:40:00Z'}));   // the server's own field names

async function mockSystem(page: import('@playwright/test').Page, batchDelayMs = 0) {
  const appOrigin = new URL(BASE_URL).origin;
  await page.route('**/*', async route => {
    const request = route.request();
    const url = new URL(request.url());
    if (request.method() !== 'GET' && request.method() !== 'HEAD' && request.method() !== 'OPTIONS') return route.abort();
    if (url.origin === appOrigin && !url.pathname.startsWith('/api/') && !url.pathname.startsWith('/mia-backend/')) return route.continue();
    if (url.pathname.endsWith('/api/operations/board')) return route.fulfill({json: BOARD_AI_ON});
    if (url.pathname.endsWith('/system/links')) return route.fulfill({json: {items: SERVICES, observed_at: '2026-10-19T05:29:00Z'}});
    if (url.pathname.endsWith('/api/orchestrator/batch-health')) { if (batchDelayMs) await new Promise(r => setTimeout(r, batchDelayMs)); return route.fulfill({json: {observed_at: '2026-10-19T05:29:00Z', alerts: [], jobs: JOBS}}); }
    if (url.pathname.endsWith('/api/orchestrator/settings-overview')) {
      return route.fulfill({json: {settings: Array.from({length: 60}, (_, i) => ({key: `SETTING_${i}`, value: String(i), group: `Group ${i % 6}`}))}});
    }
    return route.fulfill({json: {mode: 'SIMULATED', items: [], checks: [], symbols: [], status: 'UNKNOWN'}});
  });
}

// T-1403: the full-width / sections-open layout checks of T-1022 are superseded by the one-layout template
// (t1394-system.spec.ts: one screen, KPI count from the config, no shift); the slow-read rule below still holds.
test('T-1022 a slow nightly-jobs read never holds back platform operations and settings', async ({page}) => {
  // live 18 Oct: /batch-health took 19 s and the page showed nothing until it finished
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(FIXED_NOW);
  await mockSystem(page, 15_000);
  await page.goto('/system?view=services');
  await expect(page.getByTestId('system-card-server')).toBeVisible({timeout: 5_000});
  await expect(page.locator('[data-kpi="overall"] .ui-kpi-value')).not.toHaveText('…', {timeout: 5_000});
  // every setting (read on demand) opens without the jobs read
  await page.getByRole('button', {name: 'Search every setting'}).click();
  await expect(page.getByTestId('system-settings').locator('details > summary').filter({hasText: 'Group 0'})).toContainText('10', {timeout: 5_000});
  await page.keyboard.press('Escape');
  await expect(page.locator('[data-card="jobs"]').getByText('Checking nightly jobs…')).toBeVisible();
});
