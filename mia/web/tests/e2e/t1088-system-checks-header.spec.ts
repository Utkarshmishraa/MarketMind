import {test, expect, type Page} from './support/test';
import {BASE_URL} from './support/env';

const json = (body: unknown, status = 200) => ({status, contentType: 'application/json', body: JSON.stringify(body)});
const FIXED_TIMES = [
  ['05:30', new Date('2026-10-19T05:30:00+05:30'), 390, 844],
  ['07:30', new Date('2026-10-19T07:30:00+05:30'), 1366, 768],
] as const;

async function mockSystem(page: Page) {
  const appOrigin = new URL(BASE_URL).origin;
  await page.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url());
    if (request.method() !== 'GET' && request.method() !== 'HEAD' && request.method() !== 'OPTIONS') return route.abort();
    if (url.origin === appOrigin && !url.pathname.startsWith('/api/') && !url.pathname.startsWith('/mia-backend/')) return route.continue();
    if (url.pathname.endsWith('/broker/kite/status')) return route.fulfill(json({connected: true, hasApiKey: true, hasAccessToken: true}));
    if (url.pathname.endsWith('/system/links')) return route.fulfill(json({items: [], observed_at: '2026-10-19T00:00:00Z'}));
    if (url.pathname.endsWith('/api/orchestrator/batch-health')) return route.fulfill(json({observed_at: '2026-10-19T00:00:00Z', alerts: [], jobs: []}));
    if (url.pathname.endsWith('/api/orchestrator/settings-overview')) return route.fulfill(json({settings: []}));
    if (url.pathname.endsWith('/server/session/today')) return route.fulfill(json({checks: []}));
    return route.fulfill(json({mode: 'SIMULATED', items: [], checks: [], symbols: [], status: 'UNKNOWN'}));
  });
}

for (const [clock, instant, width, height] of FIXED_TIMES) {
  test(`T-1088 Checks header is concise at ${clock}`, async ({page}) => {
    await page.setViewportSize({width, height});
    await page.clock.setFixedTime(instant);
    await mockSystem(page);
    await page.goto('/system?view=checks');

    const machine = page.getByTestId('machine-status');
    const routine = page.getByTestId('routine-line');
    await expect(machine).toBeVisible();
    await expect(machine.locator(':scope > span:not([data-popover])')).toHaveText(/^(Live machine|Development PC|Machine role not set)$/);
    await expect(routine).toHaveCount(1);
    await expect(routine).toBeVisible();
    const routineText = (await routine.innerText()).trim();
    await expect(page.getByText(routineText, {exact: true})).toHaveCount(1);
    await machine.getByRole('button', {name: 'Machine details'}).click();
    await expect(machine.getByRole('note')).toContainText('comes from the environment, not a browser setting');
  });
}
