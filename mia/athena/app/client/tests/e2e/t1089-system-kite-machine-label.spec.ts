import {test, expect, type Page} from './support/test';
import {BASE_URL} from './support/env';

const json = (body: unknown, status = 200) => ({status, contentType: 'application/json', body: JSON.stringify(body)});

async function mockSystem(page: Page) {
  const appOrigin = new URL(BASE_URL).origin;
  await page.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url());
    if (request.method() !== 'GET' && request.method() !== 'HEAD' && request.method() !== 'OPTIONS') return route.abort();
    if (url.origin === appOrigin && !url.pathname.startsWith('/api/') && !url.pathname.startsWith('/mia-backend/')) return route.continue();
    if (url.pathname.endsWith('/broker/kite/status')) return route.fulfill(json({connected: true, hasApiKey: true, hasAccessToken: true}));
    if (url.pathname.endsWith('/system/links')) return route.fulfill(json({items: [], observed_at: '2026-10-19T02:00:00Z'}));
    if (url.pathname.endsWith('/api/orchestrator/batch-health')) return route.fulfill(json({observed_at: '2026-10-19T02:00:00Z', alerts: [], jobs: []}));
    if (url.pathname.endsWith('/api/orchestrator/settings-overview')) return route.fulfill(json({settings: []}));
    return route.fulfill(json({mode: 'SIMULATED', items: [], checks: [], symbols: [], status: 'UNKNOWN'}));
  });
}

test('T-1089 Kite settings header hides environment source behind info', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date('2026-10-19T07:30:00+05:30'));
  await mockSystem(page);
  await page.goto('/system?view=settings');

  const header = page.locator('[data-viewer="owner"] header');
  const machine = header.getByTestId('machine-label');
  await expect(machine).toHaveText(/^(Live machine|Development PC: never log in here)$/);
  await expect(header).not.toContainText('MARKETMIND_ROLE');
  await expect(header).not.toContainText('from the environment');
  await expect(header).not.toContainText('not a browser setting');
  await header.getByRole('button', {name: 'Machine details'}).click();
  const note = header.getByRole('note');
  await expect(note).toContainText('comes from the environment, not a browser setting');
  await expect(note).toContainText('source:');
});
