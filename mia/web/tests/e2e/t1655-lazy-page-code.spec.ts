import {test, expect, type Page} from './support/test';
import {SHELL_NOW, mockShell, openAlerts} from './support/shell-fixtures';
import {NOW, mockTrades} from './support/trades-fixtures';
import {AT, mockBackends} from './support/chart-fixtures';

// T-1655 (from T-1648: page JS over its budget): code a page does not show is not downloaded with it. SIMULATED backends,
// fixed clock. Each case reads the JavaScript the page itself fetched (the app's own scripts, not a framed page's) and looks
// for a string only that code holds. Fails on the old app: /orchestrator shipped the React Desk with the framed Desk, and
// every page shipped the Contract quick view's drawer, chart and reads before any quick view was opened, and Charts
// shipped the whole Desk model (case file, KPI strip) to build its symbol list.

/** The app's own scripts fetched by the page so far (main frame only), as text. */
function scriptsOf(page: Page) {
  const bodies: Promise<string>[] = [];
  page.on('response', response => {
    const request = response.request();
    if (request.resourceType() === 'script' && request.frame() === page.mainFrame() && response.ok()) bodies.push(response.text().catch(() => ''));
  });
  return {has: async (marker: string) => (await Promise.all(bodies)).some(text => text.includes(marker))};
}

// T-1645: the Desk is the React Desk (the framed Desk is deleted). Fails on the old app: /orchestrator drew the frame.
test('T-1655 / T-1645 /orchestrator: the Desk visit downloads the React Desk and draws no frame', async ({page}) => {
  await page.clock.setFixedTime(SHELL_NOW);
  await mockShell(page);
  const scripts = scriptsOf(page);
  await page.goto('/orchestrator');
  await expect(page.locator('[data-desk="new"]')).toBeVisible();
  await expect.poll(() => scripts.has('react-desk'), {timeout: 20_000}).toBe(true);
  await expect(page.getByTestId('react-desk')).toBeAttached({timeout: 20_000});
  await expect(page.locator('iframe')).toHaveCount(0);

});

test('T-1655 the Contract quick view downloads its drawer code when it opens, not with the page', async ({page}) => {
  await page.clock.setFixedTime(NOW);
  await page.setViewportSize({width: 1366, height: 768});
  await mockTrades(page);
  await page.route('**/zerodha/candles/history*', r => r.fulfill({json: {source: 'kite (SIMULATED)', candles: []}}));
  await page.route('**/api/orchestrator/ideas*', r => r.fulfill({json: {ideas: []}}));
  const scripts = scriptsOf(page);
  await page.goto('/personal-trades');
  await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 40_000});
  await page.waitForLoadState('load');
  expect(await scripts.has('quick-view-ltp-source'), 'the quick view drawer code came with the page').toBe(false);

  await page.getByTestId('trade-row').first().locator('[data-quick-view="name"]').click();
  const drawer = page.locator('.ui-drawer[data-drawer="quick-view"]');
  await expect(drawer.getByTestId('quick-view-ltp-source')).toBeVisible({timeout: 20_000});
  expect(await scripts.has('quick-view-ltp-source')).toBe(true);
  await page.keyboard.press('Escape');
  await expect(drawer).toHaveCount(0);
  await expect(page.getByTestId('trade-row').first()).toBeFocused();
});

test('T-1655 /chart builds the Desk list from the list row model only, without the Desk case file code', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(AT));
  await mockBackends(page);
  const scripts = scriptsOf(page);
  await page.goto('/chart');
  // FUNCTIONAL: the Desk's lanes are on the rail, with the Desk's rows (the open trade under My trades)
  const active = page.locator('nav[aria-label="Symbols"] details[data-rail="desk-active"]');
  await expect(active).toBeAttached({timeout: 60_000});
  await expect(active.locator('button').first()).toBeAttached();
  await page.waitForLoadState('load');
  expect(await scripts.has('Nothing is ready to take now.'), 'the list row model (desk-rows.js) is loaded').toBe(true);
  expect(await scripts.has('the Desk check could not run'), 'the Desk model beyond the list came with Charts').toBe(false);
});

// T-1655 (item 2): the alert box rules (alerts-fx.js with desk-format.js, the shell hook, the box) are not in any page's
// first JavaScript; they arrive right after the first paint. A CRITICAL stop still shows and sounds on the first read, and
// that read is not later than the hook's own 1.5 s after the rail mounted. Fails on the old app: every page's first scripts
// (the HTML's own script tags) carried the alert rules.
const ALERT_RULES = 'browser audio not enabled yet';   // a string only alerts-fx.js holds
const AUDIO_STUB = `(() => {
  window.__osc = 0; window.__firstAlertsRead = null; window.__t0 = performance.now();
  class Param { setValueAtTime() {} linearRampToValueAtTime() {} set value(v) {} }
  class Node { connect() {} }
  class Osc extends Node { constructor() { super(); this.frequency = new Param(); } start() { window.__osc += 1; } stop() {} }
  class Gain extends Node { constructor() { super(); this.gain = new Param(); } }
  class Ctx { constructor() { this.state = 'running'; this.currentTime = 0; this.destination = new Node(); }
    resume() { return Promise.resolve(); } createOscillator() { return new Osc(); } createGain() { return new Gain(); } }
  window.AudioContext = Ctx; window.webkitAudioContext = Ctx;
  const f = window.fetch.bind(window);
  window.fetch = (input, init) => { const u = String((input && input.url) || input);
    if (window.__firstAlertsRead === null && u.includes('/monitor') && u.includes('view=alerts')) window.__firstAlertsRead = performance.now();
    return f(input, init); };
})();`;

/** The app scripts named by the page's own HTML (script tags and script preloads: its first JavaScript, before any later
 *  download), as text. */
async function firstScripts(page: Page, url: string) {
  const html = await (await page.request.get(url)).text();
  const named = [...html.matchAll(/<script[^>]+src="([^"]+)"/g), ...html.matchAll(/<link[^>]+as="script"[^>]*href="([^"]+)"|<link[^>]+href="([^"]+)"[^>]*as="script"/g)]
    .map(m => (m[1] || m[2] || '').replace(/&amp;/g, '&'));
  const srcs = [...new Set(named.filter(s => s.startsWith('/_next/')))];
  expect(srcs.length, 'the page names its scripts').toBeGreaterThan(3);
  return (await Promise.all(srcs.map(async s => (await page.request.get(s)).text()))).join('\n');
}

for (const route of ['/ai/news', '/system', '/market-insight', '/personal-trades']) {
  test(`T-1655 ${route}: the alert rules are not in the first JavaScript`, async ({page}) => {
    expect((await firstScripts(page, route)).includes(ALERT_RULES), 'alerts-fx.js came with the page').toBe(false);
  });
}

// T-1655 (item 3): the shell reads the Kite token fact (lib/kite-token.js) without the System checks model; fails on the old
// app, where the shell imported components/session/model.js (with the ban-list parser) for that one constant on every page.
const SESSION_MODEL = 'Start-of-day cash read';   // a check title only components/session/model.js holds
for (const route of ['/ai/news', '/market-insight', '/personal-trades']) {
  test(`T-1655 ${route}: the System checks model is not in the first JavaScript`, async ({page}) => {
    expect((await firstScripts(page, route)).includes(SESSION_MODEL), 'components/session/model.js came with the page').toBe(false);
  });
}

// T-1655 (item 7): a tab or drawer the page does not open first is downloaded when it is shown. Fails on the old app, whose
// first scripts carried every System tab, every Options drawer panel and History's views. What each tab shows once opened
// is checked by t1394-system / t1394-options / t1394-trades (they open them).
const NOT_FIRST: Array<[string, string, string]> = [
  ['/system', 'MarketMind server job status unavailable', 'System › Jobs (BatchWorkspace)'],
  ['/market-insight', 'Lab strike range', 'the Strike build-up lab drawer'],
  ['/personal-trades', 'Longest losing streak', 'History › Performance'],
];
for (const [route, marker, what] of NOT_FIRST) {
  test(`T-1655 ${route}: ${what} is not in the first JavaScript; it comes with its tab`, async ({page}) => {
    expect((await firstScripts(page, route)).includes(marker), `${what} came with ${route}`).toBe(false);
  });
}
test('T-1655 /system?view=jobs: the Jobs tab opens with its own code', async ({page}) => {
  await mockShell(page);
  const scripts = scriptsOf(page);
  await page.goto('/system?view=jobs');
  await expect(page.locator('main[data-system-view="jobs"] .ui-page')).toBeVisible({timeout: 30_000});
  await page.waitForLoadState('load');
  await expect.poll(() => scripts.has(NOT_FIRST[0][1]), {timeout: 20_000}).toBe(true);
});

test('T-1655 a CRITICAL stop shows and sounds on the first read after the rules arrive', async ({page}) => {
  await page.clock.setFixedTime(SHELL_NOW);
  await page.setViewportSize({width: 1366, height: 768});
  await page.addInitScript(AUDIO_STUB);
  await mockShell(page);
  const scripts = scriptsOf(page);
  await page.goto('/ui-fixture');
  await page.locator('[data-chip="clock"]').click();   // the browser's audio gesture
  await openAlerts(page);   // T-2116: after the gesture (a click outside closes the rail); the header's alert icon opens it
  // FUNCTIONAL: the stop is in the box, CRITICAL, announced, and the shell (the only tab, no Desk) plays its siren
  const stop = page.getByTestId('alert-box').locator('[data-alert="k-stop"]');
  await expect(stop).toBeVisible({timeout: 20_000});
  await expect(stop).toHaveAttribute('data-tier', 'crit');
  await expect(page.getByTestId('global-alert-announcer')).toContainText('Critical:');
  await expect.poll(() => page.evaluate(() => (window as any).__osc), {timeout: 10_000}).toBeGreaterThan(0);
  expect(await scripts.has(ALERT_RULES), 'the rules were downloaded after the first paint').toBe(true);
  // UX: the first read was not moved later by the download: 1.5 s after the rail mounted (hydration), from the page start
  const t = await page.evaluate(() => ({read: (window as any).__firstAlertsRead as number | null, t0: (window as any).__t0 as number}));
  expect(t.read, 'the alerts were read').not.toBeNull();
  expect(t.read! - t.t0, `first alerts read ${Math.round(t.read! - t.t0)} ms after the page started`).toBeLessThan(4000);
  await expect(page.getByTestId('alert-box-pending')).toHaveCount(0);
});
