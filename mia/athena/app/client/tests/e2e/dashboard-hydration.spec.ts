import {test, expect, type Page} from './support/test';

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
