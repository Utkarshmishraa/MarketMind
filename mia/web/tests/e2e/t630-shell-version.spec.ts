import {test, expect} from './support/test';

test('T-630 release shell displays its build SHA instead of development', async ({page}) => {
  await page.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url());
    if (!['GET', 'HEAD', 'OPTIONS'].includes(request.method())) return route.abort();
    if (url.origin === new URL(process.env.PLAYWRIGHT_BASE_URL || 'http://127.0.0.1:3000').origin &&
        (url.pathname === '/ai/news' || url.pathname.startsWith('/_next/') || url.pathname === '/favicon.ico'
         || url.pathname === '/api/shell/machine')) return route.continue();   // T-1810: the server's run-time stamp
    return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({items: [], total: 0, page: {}, ingestion: {refreshing: false}})});
  });
  await page.goto('/ai/news');
  // T-1399: the version left the footer for the header's ? menu (owner 22 Oct 19:05: lose nothing)
  await page.locator('[data-testid="shell-header"] [data-control="menu"]').click();
  const version = page.getByTestId('marketmind-version');
  await expect(version).toBeVisible();
  await expect(version).toHaveText(/^Version [0-9a-f]{8}$/);
  await expect(version).not.toHaveText(/(?:dev|development|unversioned)$/i);
});
