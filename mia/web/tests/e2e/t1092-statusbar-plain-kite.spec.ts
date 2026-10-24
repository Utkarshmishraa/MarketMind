import {test, expect, type Page} from './support/test';
import {BASE_URL} from './support/env';
import {CONFIG_CONTEXT_PATH, SHELL_MACHINE_PATH} from './support/config-context';

const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});

async function mockShell(page: Page, state: 'connected' | 'expired') {
  const appOrigin = new URL(BASE_URL).origin;
  await page.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url());
    if (request.method() !== 'GET' && request.method() !== 'HEAD' && request.method() !== 'OPTIONS') return route.abort();
    if (url.origin === appOrigin && !url.pathname.startsWith('/api/') && !url.pathname.startsWith('/mia-backend/')) return route.continue();
    if (url.pathname.endsWith('/api/orchestrator/session/mode')) return route.fulfill(json({mode: 'LIVE', session: state === 'connected' ? 'ACTIVE' : 'PRE_MARKET', trading_day: true}));
    if (url.pathname.endsWith('/broker/kite/status')) return route.fulfill(json(state === 'connected'
      ? {connected: true, hasCredentials: true, tokenExpired: false, tokenUnverified: false, connectedSince: '2026-10-19T01:35:00Z'}
      : {connected: false, hasCredentials: true, tokenExpired: true, tokenUnverified: false}));
    if (url.pathname.endsWith('/api/market/indices')) return route.fulfill(json({status: 'OK', indices: [{timestamp: '2026-10-19T04:29:58Z'}]}));
    if (url.pathname.endsWith('/api/data-sources')) return route.fulfill(json({selection: {indices: 'KITE', option_chain: 'KITE'}}));
    if (url.pathname.endsWith('/api/orchestrator/settings-overview')) return route.fulfill(json({settings: [
      {id: 'rules.trading_mode', value: 'SHADOW'},
    ]}));
    // T-1208: the stale limit is the Orchestrator's config/context read; the machine role is this web server's route
    if (url.pathname.endsWith(CONFIG_CONTEXT_PATH)) return route.fulfill(json({staleSeconds: 120}));
    if (url.pathname === SHELL_MACHINE_PATH) return route.fulfill(json({role: 'live', readOnly: true}));
    return route.fulfill(json({mode: 'SIMULATED', items: [], checks: [], symbols: [], status: 'UNKNOWN'}));
  });
}

for (const state of ['connected', 'expired'] as const) {
  test(`T-1092 ${state} Kite status uses plain chip text`, async ({page}) => {
    const now = state === 'connected' ? new Date('2026-10-19T10:00:00+05:30') : new Date('2026-10-19T07:30:00+05:30');
    await page.setViewportSize({width: 1366, height: 768});
    await page.clock.setFixedTime(now);
    await mockShell(page, state);
    await page.goto('/dashboard');

    const strip = page.getByTestId('market-status');   // T-1399: Kite is in the Market panel, one plain word, full words in its title
    const kite = strip.locator('[data-chip="kite"]');
    if (state === 'connected') {
      await expect(kite).toHaveText('Kite OK');
      await expect(kite).toHaveAttribute('title', /Kite connected · 07:05/);
      await expect(kite).toHaveAttribute('data-tone', 'ok');
    } else {
      await expect(kite).toHaveText('Kite logged out');
      await expect(kite).toHaveAttribute('title', /Kite token expired at 06:00/);
      await expect(kite).toHaveAttribute('data-tone', 'crit');
    }
    const chips = strip.locator('[data-chip]:visible');
    for (const chip of await chips.all()) {
      await expect(chip).toHaveAttribute('title', /\S/);
      const text = await chip.evaluate(element => (element as HTMLElement).innerText);
      expect(text).not.toMatch(/(?:^|\s)\?(?:\s|$)/);
    }
  });
}
