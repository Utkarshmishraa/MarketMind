import {test, expect} from './support/test';
import fs from 'node:fs';
import path from 'node:path';

const AT = '2026-10-19T10:00:00+05:30';
const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});
const DASH = path.resolve(process.cwd(), '../../../orchestrator/dashboard');
const assets = ['desk-format.js', 'desk-model.js', 'desk-view.js', 'desk-poll.js', 'desk-v2.js', 'desk-v2.css', 'dashboard.css'];

test('Desk opens the wrapped inbox evidence and shows family backtest numbers with the small-sample qualifier', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(AT));

  const card = {
    event_id: 'event-1119', status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO',
    title: 'SIMULATED backtest fixture', event_at: AT,
    payload: {idea_id: 'idea-1119', event_type: 'IDEA', kind: 'OPTION', side: 'BUY', symbol: 'SIM', price: 100,
      family: 'SIM_FAMILY', contract: {tradingsymbol: 'SIM26OCT100CE', option_type: 'CE', lot_size: 25, underlying: 'SIM'},
      detail: {entry: 100, stop: 90, targets: [120]}},
    risk_gate: {verdict: 'PASS', checks: []}, liquidity: {verdict: 'OK', bid: 99, ask: 100},
  };
  const backtest = {status: 'OK', family: 'SIM_FAMILY', side: 'CE', primary: 'MODELLED|5minute', layers: {
    'MODELLED|5minute': {symbol: {development: null}, universe: {development: {
      n: 6, t1_rate: .5, expectancy_rupees: 23, baseline: {min_n: 20, sufficient: false},
    }}},
  }};
  const html = `<html class="density-comfort"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><link rel="stylesheet" href="/dashboard.css"><link rel="stylesheet" href="/desk-v2.css"></head><body><header class="topbar">SIMULATED desk fixture</header><section id="triggered-ideas"></section><script>window.readMarketJson=r=>r.json();window.MIA_DESK_V2_ON=true</script>${assets.filter(a => a.endsWith('.js')).map(a => `<script src="/${a}"></script>`).join('')}</body></html>`;
  await page.route('**/desk-t1119-fixture', route => route.fulfill({status: 200, contentType: 'text/html', body: html}));
  for (const name of assets) await page.route(`**/${name}`, route => route.fulfill({
    status: 200, contentType: name.endsWith('.css') ? 'text/css' : 'application/javascript',
    body: fs.readFileSync(path.join(DASH, name), 'utf8'),
  }));
  await page.route('**/api/orchestrator/**', route => {
    const url = new URL(route.request().url());
    if (url.pathname.endsWith('/monitor')) return route.fulfill({json: {
      version: '1', as_of: AT, view: 'desk', active: [], waiting: [], alerts: [],
      queue: {items: [card], blocked: [], held: [], watch_only: []},
      config: {quote_stale_seconds: 120}, closed_today: {count: 0, items: []},
    }});
    if (url.pathname.endsWith('/inbox/event-1119')) return route.fulfill({json: {
      mode: 'LIVE', view: 'full', item: {...card, backtest},
    }});
    if (url.pathname.endsWith('/session/mode')) return route.fulfill({json: {
      mode: 'LIVE', calendar_verified: true, session: 'ACTIVE', schedule: {verified: true, new_alerts_allowed: true},
    }});
    return route.fulfill({json: {items: [], families: {}, alerts: [], active: [], queue: {items: []}}});
  });

  await page.goto('/desk-t1119-fixture');
  const row = page.locator('.dv-row[data-key="q:event-1119"]');
  await expect(row).toBeVisible();
  await row.click();
  const caseFile = page.locator('.dv-case');
  await expect(caseFile).toContainText('family SIM_FAMILY CE');
  await expect(caseFile).toContainText('too few trades to judge (n=6)');
  await expect(caseFile).toContainText('₹23');
  await expect(caseFile).not.toContainText('T1 50%');
  await expect(caseFile).not.toContainText('UNAVAILABLE: not in this payload');
});
