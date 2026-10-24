import {test, expect} from './support/test';
import {AT, mockBackends} from './support/dashboard-fixtures';
import {SHELL_MACHINE_PATH, mockConfigContext} from './support/config-context';

test('T-1266 dashboard shares initial reads and does not prefetch other route bundles', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(AT));

  const routeChunks: string[] = [];
  const reads = {context: 0, indices: 0, settingsOverview: 0};
  const quotes = new Map<string, number>();
  page.on('request', request => {
    const url = new URL(request.url());
    if (url.pathname.startsWith('/_next/static/chunks/app/')) routeChunks.push(url.pathname);
    if (url.pathname === '/mia-backend/orchestrator/api/market/indices') reads.indices += 1;
    if (url.pathname.endsWith('/api/orchestrator/settings-overview')) reads.settingsOverview += 1;
    if (url.pathname.endsWith('/broker/kite/dashboard/quotes')) {
      const key = `${url.pathname}?${url.searchParams.toString()}`;
      quotes.set(key, (quotes.get(key) || 0) + 1);
    }
  });

  await mockBackends(page);
  // T-1208: the shell's config/context read (one request, shared with the page) and this server's machine route
  await mockConfigContext(page, {handle: async route => {
    reads.context += 1;
    await route.fulfill({status: 200, contentType: 'application/json', body: '{}'});
  }});
  await page.route(`**${SHELL_MACHINE_PATH}`, route => route.fulfill({json: {role: 'live', readOnly: false}}));

  await page.goto('/dashboard');
  await expect(page.getByTestId('heatmap')).toBeVisible({timeout: 30_000});
  await expect.poll(() => reads.context).toBe(1);
  await expect.poll(() => reads.indices).toBe(1);

  const otherRouteChunks = routeChunks.filter(path =>
    ['/backtesting/', '/chart/', '/development/', '/market-insight/', '/orchestrator/', '/personal-trades/', '/portfolio/', '/system/', '/ai/']
      .some(route => path.includes(`/app${route}`)));
  expect(otherRouteChunks, 'the Dashboard does not download another page bundle on load').toEqual([]);
  expect(reads.settingsOverview, 'settings overview is not loaded outside System/Settings').toBe(0);
  expect(quotes.size, 'the fixture served the Dashboard quote hooks').toBeGreaterThan(0);
  expect([...quotes.values()], 'each Dashboard quote request has one shared React Query read').toEqual(Array(quotes.size).fill(1));
});
