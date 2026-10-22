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

for (const [width, height] of [[1366, 768], [1673, 908]] as const) {
  test(`T-1022 System cards fill the width, every section is open and services do not scroll inside at ${width}px`, async ({page}) => {
    await page.setViewportSize({width, height});
    await page.clock.setFixedTime(FIXED_NOW);
    await mockSystem(page);
    await page.goto('/system');
    await expect(page.getByTestId('board-watchdog')).toContainText('checked 40 s ago');
    await expect(page.getByTestId('system-card-market-data')).toHaveAttribute('data-degrading', 'true');
    // the nightly jobs show their names and run times (the page used to read fields the server never sends: blank rows)
    await expect(page.locator('[data-system-section="jobs"]').getByText('backtest run', {exact: true})).toBeVisible();
    await expect(page.locator('[data-system-section="jobs"]').getByText(/^Last run /).first()).toBeVisible();

    const m = await page.evaluate(() => {
      const page = document.querySelector('[data-system-page]') as HTMLElement;
      const sections = document.querySelector('[data-system-page] > div') as HTMLElement;
      const cards = [...document.querySelectorAll('[data-system-section]')] as HTMLDetailsElement[];
      const services = document.querySelector('[data-system-section="jobs"] > div') as HTMLElement;
      const inner = page.getBoundingClientRect().width - 28;   // the page's own side padding
      return {
        fill: sections.getBoundingClientRect().width / inner,
        open: cards.map(c => c.open),
        widest: Math.max(...cards.map(c => c.getBoundingClientRect().width)) / sections.getBoundingClientRect().width,
        servicesInnerScroll: services.scrollHeight > services.clientHeight + 1 && getComputedStyle(services).overflowY !== 'visible',
      };
    });
    expect(m.fill, 'the card columns use the full content width').toBeGreaterThan(0.97);
    // T-1068: the Kite login card joined the first column (open here: the fixture has no Kite key, so it needs attention)
    expect(m.open, 'kite, health, services and settings are all open').toEqual([true, true, true, true]);
    expect(m.widest, 'no card is wider than 2/3 of the content (R-108)').toBeLessThanOrEqual(0.67);
    expect(m.servicesInnerScroll, 'the jobs card has no scroll bar of its own').toBe(false);
  });
}

test('T-1022 a slow nightly-jobs read never holds back platform operations and settings', async ({page}) => {
  // live 18 Oct: /batch-health took 19 s and the page showed nothing until it finished
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(FIXED_NOW);
  await mockSystem(page, 15_000);
  await page.goto('/system');
  const platform = page.getByRole('group', {name: 'Platform service cards'});
  await expect(platform.getByTestId('system-card-server')).toBeVisible({timeout: 5_000});
  // T-1072: settings groups start folded (less text); the group headings with their counts show without the jobs read
  await expect(page.locator('[data-system-section="settings"] details > summary').filter({hasText: 'Group 0'})).toContainText('10', {timeout: 5_000});
  await expect(page.locator('[data-system-section="jobs"]').getByText('Checking nightly jobs…')).toBeVisible();
});
