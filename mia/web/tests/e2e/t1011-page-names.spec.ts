import {test, expect, type Page} from './support/test';
import {BASE_URL} from './support/env';
import {SHELL_MACHINE_PATH} from './support/config-context';

// Independent expected names: do not import the production map into the regression.
// T-1399 (T-1394 one layout): [path, title name, page heading, the header page that is current, the page tab]; Insight is
// named Options (its page heading moves with P4), the AI board is System › AI (/ai redirects), the Development board is System › Dev board.
const PAGES = [
  ['/dashboard', 'Dashboard', 'Dashboard', 'Dashboard', ''], ['/orchestrator', 'Desk', 'Desk', 'Desk', ''],
  ['/personal-trades', 'Trades', 'Trades · Today', 'Trades', 'Today'], ['/market-insight', 'Options', 'Options · NIFTY', 'Options', ''],   // T-1402: the page h1 names the open tab
  ['/chart', 'Charts', 'Charts', 'Charts', ''], ['/system?tab=ai', 'System · AI', 'System · AI', 'System', 'AI'],
  ['/backtesting', 'Backtest', 'Backtest · Idea families', 'Backtest', 'Idea families'], ['/system', 'System', 'System · Health', 'System', 'Health'],
  ['/development', 'System · Dev board', 'Development board', 'System', 'Dev board'],
] as const;

async function mockPages(page: Page) {
  const origin = new URL(BASE_URL).origin;
  await page.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url());
    if (request.method() !== 'GET' && request.method() !== 'HEAD') return route.abort();
    if (url.pathname.includes('/mia-backend/orchestrator/') && !url.pathname.includes('/api/')) {
      return route.fulfill({contentType: 'text/html', body: '<main>SIMULATED Desk fixture</main>'});
    }
    if (url.origin === origin && !url.pathname.startsWith('/api/') && !url.pathname.startsWith('/mia-backend/')) return route.continue();
    // T-1953: the shell draws the tester page list until the server says owner, so the fixture says owner (all pages)
    if (url.pathname === SHELL_MACHINE_PATH) {
      return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({role: 'live', source: 'SIMULATED fixture', access: 'owner'})});
    }
    const body = {mode: 'SIMULATED', items: [], checks: [], symbols: [], status: 'UNKNOWN', settings: [], jobs: [], alerts: [], runs: [],
      observed_at: '2026-10-08T06:11:00Z', fetchedAt: '2026-10-08T06:11:00Z'};
    return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify(body)});
  });
}

for (const [width, height] of [[390, 844], [1366, 768], [1673, 908]] as const) {
  test(`T-1011 initial and hydrated names match every page tab at ${width}px`, async ({page}, info) => {
    await page.setViewportSize({width, height});
    await page.clock.setFixedTime(new Date('2026-10-08T11:41:58+05:30'));
    await mockPages(page);
    for (const [path, name, heading, current, tab] of PAGES) {
      const response = await page.goto(path);
      expect(response?.ok(), `${path} document loads`).toBe(true);
      // This checks the server response itself, so a later useEffect cannot hide a loading-title flash.
      const html = await response!.text();
      const titles = [...html.matchAll(/<title>([^<]*)<\/title>/g)].map(match => match[1]);
      expect(titles, `${path} title before hydration`).toEqual([`${name} · MarketMind`]);
      await expect(page).toHaveTitle(`${name} · MarketMind`);
      await expect(page.getByRole('heading', {name: heading, level: 1, exact: true})).toHaveCount(1);
      // T-1940 (owner 25 Oct): the page tabs stay in the header on phones too (the page menu button is gone), so every
      // width finds the current page in the Pages navigation
      const link = page.getByRole('navigation', {name: 'Pages'}).getByRole('link', {name: current, exact: true});
      await expect(link).toBeVisible();
      await expect(link).toHaveAttribute('aria-current', 'page');
      if (tab && width !== 390) await expect(page.getByTestId('page-tabs').getByRole('link', {name: tab, exact: true})).toHaveAttribute('aria-current', 'page');
    }
  });
}

test('T-1011 Trades keeps its page name in the alternative trade-file view', async ({page}) => {
  await page.clock.setFixedTime(new Date('2026-10-08T11:41:58+05:30'));
  await mockPages(page);
  await page.goto('/personal-trades');
  await expect(page).toHaveTitle('Trades · MarketMind');
  await expect(page.getByRole('heading', {name: 'Trades · Today', level: 1, exact: true})).toHaveCount(1);   // T-1402: the h1 names the tab
});
