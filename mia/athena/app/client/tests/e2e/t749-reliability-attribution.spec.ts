import {test, expect} from './support/test';
import fs from 'node:fs';
import path from 'node:path';

const DASH = process.env.RELIABILITY_ASSET_ROOT || path.resolve(process.cwd(), '../../../orchestrator/dashboard');
const FIXED = '2026-10-14T04:35:00Z';
const assets = ['desk-format.js', 'alerts-panel.js', 'engine-strip.js', 'ideas-view.js', 'dashboard.css'];

for (const [width, height] of [[1920, 1080], [1366, 768], [390, 844]]) {
  test(`feed health and explicit influence at ${width}x${height}`, async ({page}) => {
    await page.setViewportSize({width, height});
    await page.clock.setFixedTime(new Date(FIXED));
    let classification = 'UNCONFIRMED';
    let version = 1;
    let failWrite = false;
    let showGtt = false;
    const writes: unknown[] = [];
    const errors: string[] = [];
    page.on('pageerror', error => errors.push(error.message));
    const monitor = () => ({version: String(version), as_of: FIXED,
      config: {poll_seconds: 3600, quote_stale_seconds: 60, closed_linger_seconds: 0},
      active: [{key: 'p1', position_id: 'p1', source: 'MIA_IDEA', source_label: 'Synthetic contract match',
        name: 'SYNTHETIC CE', tradingsymbol: 'SYNTHETIC_CE', exchange: 'NFO', kind: 'OPTION', underlying: 'SYNTHETIC',
        side: 'BUY', quantity: 1, avg_price: 10, ltp: 10, pnl: 0, status: 'OPEN', quote_stale: false,
        quote_age_seconds: 1, opened_at: FIXED, first_seen: FIXED, stop: 8, current_stop: 8,
        targets: [12], levels_status: 'AVAILABLE', verdict: {action: 'HOLD', headline: 'Synthetic fixture'},
        broker_gtt: showGtt ? {status: 'AVAILABLE', as_of: FIXED, triggers: [
          {label: 'STOP_TRIGGER', trigger: 7, price: 6.9, quantity: 1, covers_position: true},
          {label: 'TARGET_TRIGGER', trigger: 13, price: 12.9, quantity: 1, covers_position: true}]} : null,
        alerts: [], link_candidates: [], idea: {idea_id: 'i1', symbol: 'SYNTHETIC', entry: 10, stop: 8, targets: [12]},
        link: {link_id: 'l1', idea_id: 'i1', basis: 'AUTO_SYMBOL', entered_at: FIXED,
          attribution: {state: classification, source: classification === 'UNCONFIRMED' ? 'MATCH_ONLY' : 'USER'}}}],
      waiting: [], queue: [], alerts: [], alerts_policy: {enabled: false}, closed_today: {count: 0, items: []}});
    const feed = {health: {status: 'DEGRADED', reason: 'SYNTHETIC_B=STALE', mode: 'observe',
      market_data_state: 'PARTIAL_DATA', last_tick_age_s: 1, symbols: {subscribed: 2, ticking: 1}, signals_today: {},
      instruments: {SYNTHETIC_A: {state: 'LIVE'}, SYNTHETIC_B: {state: 'STALE', last_exchange_at: FIXED, receive_age_s: 90}}},
      signals: {mode: 'observe', signals: []}};
    await page.route('**/reliability-fixture', route => route.fulfill({contentType: 'text/html', body:
      `<html class="density-comfort"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
       <link rel="stylesheet" href="/fixture-asset/dashboard.css"></head><body>
       <header class="topbar">SIMULATED reliability fixture</header><section id="triggered-ideas"></section>
       <script>window.readMarketJson=response=>response.json()</script>
       ${assets.filter(name => name.endsWith('.js')).map(name => `<script src="/fixture-asset/${name}"></script>`).join('')}</body></html>`}));
    await page.route('**/fixture-asset/*', route => {
      const name = path.basename(new URL(route.request().url()).pathname);
      if (!assets.includes(name)) return route.abort();
      return route.fulfill({contentType: name.endsWith('.css') ? 'text/css' : 'application/javascript', body: fs.readFileSync(path.join(DASH, name), 'utf8')});
    });
    await page.route('**/api/orchestrator/**', async route => {
      const request = route.request();
      const pathname = new URL(request.url()).pathname;
      if (pathname.endsWith('/links/l1/attribution')) {
        const body = request.postDataJSON();
        writes.push(body);
        if (failWrite) return route.fulfill({status: 409, json: {detail: 'Synthetic classification failure'}});
        classification = body.state;
        version++;
        return route.fulfill({json: {state: 'ENTERED', attribution: {state: classification, source: 'USER'}}});
      }
      if (request.method() !== 'GET') return route.abort();
      if (pathname.endsWith('/signal-engine')) return route.fulfill({json: feed});
      if (pathname.endsWith('/monitor')) return route.fulfill({json: monitor()});
      if (pathname.endsWith('/ideas/top')) return route.fulfill({json: {stocks: {buy: [], sell: []}, fno: {calls: [], puts: []}}});
      if (pathname.endsWith('/ideas/config')) return route.fulfill({json: {risk_limits: {}}});
      if (pathname.endsWith('/test-mode')) return route.fulfill({json: {enabled: false, allowed: false}});
      return route.fulfill({json: {items: []}});
    });
    await page.goto('/reliability-fixture');
    expect(errors).toEqual([]);
    await expect(page.locator('.es-detail')).toContainText('feed PARTIAL DATA');
    await page.getByRole('button', {name: 'Signals today', exact: true}).click();
    await page.getByText('Market data: PARTIAL DATA', {exact: true}).click();
    await expect(page.locator('.engine-pop')).toContainText('SYNTHETIC_B: STALE');
    await expect(page.locator('.engine-pop')).toHaveScreenshot(`feed-partial-${width}x${height}.png`);
    await page.keyboard.press('Escape');
    await page.getByRole('button', {name: 'Details for SYNTHETIC CE', exact: true}).click();
    await expect(page.locator('.mon-detail:not([hidden])')).toContainText('Influence unconfirmed');
    await expect(page.locator('.mon-detail:not([hidden]) td')).toHaveScreenshot(`unconfirmed-${width}x${height}.png`);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.getByRole('button', {name: 'Idea influenced this trade', exact: true}).click();
    await expect(page.locator('.mon-detail:not([hidden])')).toContainText('Idea influence confirmed by you');
    expect(writes[0]).toEqual({state: 'CONFIRMED_IDEA', position_id: 'p1'});
    await page.getByRole('button', {name: 'Independent decision', exact: true}).click();
    await expect(page.getByRole('button', {name: 'Independent decision', exact: true})).toHaveAttribute('aria-pressed', 'true');
    showGtt = true;
    await page.reload();
    await page.getByRole('button', {name: 'Details for SYNTHETIC CE', exact: true}).click();
    const detail = page.locator('.mon-detail:not([hidden])');
    await expect(detail).toContainText('Broker GTT:');
    await expect(detail).toContainText('limit 6.9');
    await expect(detail).toContainText('rule stop 8');
    await expect(detail).toContainText('execution is not guaranteed');
    expect(writes[1]).toEqual({state: 'INDEPENDENT', position_id: 'p1'});
    failWrite = true;
    await page.getByRole('button', {name: 'Leave unconfirmed', exact: true}).click();
    await expect(page.locator('.mon-attribution [role="status"]')).toContainText('Synthetic classification failure');
    await expect(page.getByRole('button', {name: 'Independent decision', exact: true})).toHaveAttribute('aria-pressed', 'true');
  });
}
