import {test, expect, type Page} from './support/test';
import {BASE_URL} from './support/env';
import {expectScreen} from './support/visual';

const FIXED_NOW = new Date('2026-10-22T11:00:00+05:30');
const JSON = (body: unknown) => ({status: 503, contentType: 'application/json', body: globalThis.JSON.stringify(body)});

async function mockUnavailableReads(page: Page) {
  await page.clock.setFixedTime(FIXED_NOW);
  const appOrigin = new URL(BASE_URL).origin;
  await page.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url());
    if (!['GET', 'HEAD', 'OPTIONS'].includes(request.method())) return route.abort();
    if (url.origin === appOrigin && !url.pathname.startsWith('/api/') && !url.pathname.startsWith('/mia-backend/')) return route.continue();
    return route.fulfill(JSON({detail: 'T-1100 fixed fixture: data unavailable for this visual check'}));
  });
}

const cases = [
  {name: 'Dashboard', path: '/dashboard', root: 'main[data-phase]'},
  {name: 'Insight', path: '/market-insight', root: '[data-testid="market-insight-screen"]'},
  {name: 'Trades', path: '/personal-trades', root: '[data-testid="pt-page"]'},
  {name: 'System', path: '/system', root: '[data-system-page]'},
] as const;

for (const item of cases) {
  test(`T-1100 ${item.name} uses the light palette at 1366x768`, async ({page}) => {
    await page.setViewportSize({width: 1366, height: 768});
    await mockUnavailableReads(page);
    await page.goto(item.path);
    const root = page.locator(item.root);
    await expect(root).toBeVisible({timeout: 30_000});
    await page.evaluate(() => { document.documentElement.dataset.theme = 'light'; });
    await expect.poll(() => page.evaluate(() => document.documentElement.dataset.theme)).toBe('light');
    const palette = await page.evaluate(() => ({
      pageBackground: getComputedStyle(document.documentElement).getPropertyValue('--page-bg').trim(),
      text: getComputedStyle(document.documentElement).getPropertyValue('--text').trim(),
    }));
    expect(palette).toMatchObject({pageBackground: '#f6f7f9', text: '#161b22'});
    if (process.env.T1100_PREVIEW === '1') await page.screenshot({path: `test-results/t1100-light-${item.name.toLowerCase()}-preview.png`});
    if (process.platform === 'linux') await expectScreen(page, `t1100-light-${item.name.toLowerCase()}-1366x768-linux`);
  });
}
