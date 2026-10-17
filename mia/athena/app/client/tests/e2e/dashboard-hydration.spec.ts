import {test, expect, type Page} from './support/test';
import {existsSync, readdirSync} from 'node:fs';
import path from 'node:path';

// Gate failure on 0452a7b8 (t617 "/" and "/dashboard", React #425/#418/#423): once the page mounted Dashboard v2
// directly (the retired DashSwitch rendered nothing until mount), the server rendered the clock-derived board at ITS
// instant and zone ("WEEKEND · next session ...") while the browser hydrated at another ("price 4h 17m old", the
// session phase), and React threw away the server HTML. Here the browser runs in Asia/Kolkata at a fixed trading-day
// instant that never equals the server's real clock (the gate's `next start` runs in the machine's zone, usually UTC),
// so any clock-derived text in the server HTML is a mismatch. The server HTML must hold only the stable placeholder.
const NOW = '2026-10-08T11:41:58+05:30';
const QUOTE = '2026-10-08T07:24:58+05:30';
const HYDRATION = /hydrat|did not match|server-rendered HTML|Minified React error #(418|423|425)/i;

test.use({timezoneId: 'Asia/Kolkata'});

async function mockDashboard(page: Page) {
  await page.clock.setFixedTime(new Date(NOW));
  await page.route('**/*', route => {
    const p = new URL(route.request().url()).pathname;
    if (!p.startsWith('/api/') && !p.startsWith('/mia-backend/')) return route.continue();
    if (p === '/api/shell/context') return route.continue();
    if (p.endsWith('/market/indices')) return route.fulfill({json: {
      source: 'SIMULATED', indices: [{symbol: 'NIFTY', last: 25184.3, change: 104.7, percent_change: .42, low: 25061,
        high: 25201, previous_close: 25079.6, open: 25090, timestamp: QUOTE}],
    }});
    return route.fulfill({json: {}});
  });
}

for (const path of ['/', '/dashboard']) {
  test(`${path} server HTML carries no clock-derived dashboard text and hydrates without a mismatch`, async ({page}) => {
    await page.setViewportSize({width: 1366, height: 768});
    await mockDashboard(page);
    const errors: string[] = [];
    page.on('pageerror', error => errors.push(error.message.slice(0, 200)));
    page.on('console', message => { if (message.type() === 'error') errors.push(message.text().slice(0, 200)); });

    const html = await (await page.request.get(path)).text();
    expect(html, 'server renders the stable placeholder').toContain('data-testid="dash-placeholder"');
    expect(html, 'server renders no clock-derived board').not.toContain('data-testid="dash-board"');
    expect(html, 'server renders no dashboard session phase').not.toMatch(/<main[^>]*data-phase=/);

    await page.goto(path);
    await expect(page.getByTestId('dash-board')).toBeVisible();
    await expect(page.getByTestId('dash-placeholder')).toHaveCount(0);
    await expect(page.locator('main[data-layout="one-screen"]')).toHaveAttribute('data-phase', /.+/);
    await page.waitForLoadState('networkidle');
    expect(errors.filter(text => HYDRATION.test(text)), 'no hydration mismatch').toEqual([]);
  });
}

// T-910: the same class of bug on /personal-trades (React #418/#423/#425 on HEAD 08db30a8). Every page route the app
// serves is swept here: the routes are read from app/**/page.jsx, so a new page is covered without editing this list.
// The server renders at its own instant and zone, the browser hydrates in Asia/Kolkata at NOW, so any clock-, age- or
// date-derived text a page puts in its server HTML shows up as a hydration error. Each backend answers {} (the release
// gate's server has dead backend ports), so the check needs no per-page fixture and reads no live data.
const APP_DIR = path.resolve(__dirname, '../../app');

function pageRoutes(dir = APP_DIR, prefix = ''): string[] {
  const routes: string[] = [];
  for (const entry of readdirSync(dir, {withFileTypes: true})) {
    if (!entry.isDirectory() || entry.name === 'api' || entry.name.startsWith('[') || entry.name.startsWith('_')) continue;
    const segment = entry.name.startsWith('(') ? '' : `/${entry.name}`;
    routes.push(...pageRoutes(path.join(dir, entry.name), prefix + segment));
  }
  if (existsSync(path.join(dir, 'page.jsx')) || existsSync(path.join(dir, 'page.tsx')) || existsSync(path.join(dir, 'page.js'))) {
    routes.unshift(prefix || '/');
  }
  return routes;
}

// Pages whose layout is chosen by a query render that layout on the server, so each choice is swept too (with no query
// the switch waits for the remembered choice and the server renders nothing of it).
const LAYOUT_QUERIES = ['/personal-trades?pt=v2', '/personal-trades?pt=v1', '/session?session=v2', '/session?session=v1',
  '/settings?settings=v2', '/settings?settings=v1'];
const ROUTES = [...pageRoutes(), ...LAYOUT_QUERIES];

test('the hydration sweep covers every page route', () => {
  for (const route of ['/', '/dashboard', '/personal-trades', '/market-insight', '/portfolio', '/settings', '/session']) {
    expect(ROUTES).toContain(route);
  }
});

for (const route of ROUTES) {
  test(`${route} hydrates without a server/browser mismatch (server zone and clock differ from the browser)`, async ({page}) => {
    await page.setViewportSize({width: 1366, height: 768});
    await mockDashboard(page);
    const head = await page.request.get(route, {maxRedirects: 0});
    const location = head.headers()['location'];
    if (head.status() >= 300 && head.status() < 400 && location && new URL(location, head.url()).origin !== new URL(head.url()).origin) {
      // /chat sends the visitor to the AIAD app (another origin): this app renders no page there to hydrate.
      expect(location).toBeTruthy();
      return;
    }
    const errors: string[] = [];
    page.on('pageerror', error => errors.push(error.message.slice(0, 300)));
    page.on('console', message => { if (message.type() === 'error') errors.push(message.text().slice(0, 300)); });
    const response = await page.goto(route);
    expect(response?.status() ?? 0, 'the page is served').toBeLessThan(500);
    await page.waitForLoadState('networkidle');
    expect(errors.filter(text => HYDRATION.test(text)), 'no hydration mismatch').toEqual([]);
  });
}

// T-910 root cause: the layout switches server-rendered the chosen layout when the query named it. They now render a
// stable placeholder on the server and mount the layout (its clock, ages and dates) in the browser.
for (const [route, placeholder, mounted] of [
  ['/personal-trades?pt=v2', 'pt-placeholder', 'main[data-testid="pt-v2"]'],
  ['/session?session=v2', 'session-placeholder', 'main[data-session-v2]'],
] as const) {
  test(`${route} server HTML holds only the stable placeholder; the layout mounts in the browser`, async ({page}) => {
    await mockDashboard(page);
    const html = await (await page.request.get(route)).text();
    expect(html, 'server renders the stable placeholder').toContain(`data-testid="${placeholder}"`);
    expect(html, 'server renders no clock-derived layout').not.toMatch(/data-testid="pt-v2"|data-session-v2/);
    await page.goto(route);
    await expect(page.locator(mounted)).toBeVisible();
    await expect(page.getByTestId(placeholder)).toHaveCount(0);
  });
}
