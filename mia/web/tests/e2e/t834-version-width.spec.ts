import {test, expect} from './support/test';

// T-834: the header shows the build SHA. In a proportional font its box width changed with the SHA's letters, so the
// masked version box in visual baselines (t757 at 390 px) differed on some commits and the release gate failed by commit
// id (root cause of T-807's "fails only under the gate"). Every 8-character SHA must take the same width.
for (const width of [1366, 390]) {
  test(`T-834 version label width does not depend on the commit at ${width}`, async ({page}) => {
    await page.setViewportSize({width, height: 844});
    await page.route('**/*', async route => {
      const request = route.request(), url = new URL(request.url());
      if (!['GET', 'HEAD', 'OPTIONS'].includes(request.method())) return route.abort();
      if (url.origin === new URL(process.env.PLAYWRIGHT_BASE_URL || 'http://127.0.0.1:3000').origin &&
          (url.pathname === '/ai/news' || url.pathname.startsWith('/_next/') || url.pathname === '/favicon.ico')) return route.continue();
      return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({items: [], total: 0, page: {}, ingestion: {refreshing: false}})});
    });
    await page.goto('/ai/news');
    const version = page.getByTestId('marketmind-version');
    await expect(version).toBeAttached();
    const widths = await version.evaluate(el => ['11111111', 'mmmmmmmm', 'f0f99a4c', 'a89582a2', 'dddddddd'].map(sha => {
      el.textContent = sha;
      return el.getBoundingClientRect().width;
    }));
    expect(new Set(widths).size, `widths ${widths.join(', ')}`).toBe(1);
  });
}
