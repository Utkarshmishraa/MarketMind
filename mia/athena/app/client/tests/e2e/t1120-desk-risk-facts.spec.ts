import {test, expect} from './support/test';
import fs from 'node:fs';
import path from 'node:path';

const AT = '2026-10-19T10:00:00+05:30';
const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});
const DASH = path.resolve(process.cwd(), '../../../orchestrator/dashboard');
const assets = ['desk-format.js', 'desk-model.js', 'desk-view.js', 'desk-poll.js', 'desk-v2.js', 'desk-v2.css', 'dashboard.css'];

test('Desk uses returned contract, charges and cash facts in the option risk card', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(AT));

  const card = {
    event_id: 'event-1120', status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO',
    title: 'SIMULATED risk fixture', event_at: AT,
    payload: {idea_id: 'idea-1120', event_type: 'IDEA', kind: 'OPTION', side: 'BUY', symbol: 'SIM', price: 100,
      contract: {tradingsymbol: 'SIM26OCT100CE', option_type: 'CE', lot_size: 50, underlying: 'SIM'},
      detail: {entry: 100, stop: 50, targets: [150]}},
    risk_gate: {verdict: 'PASS', checks: []}, liquidity: {verdict: 'OK', bid: 99, ask: 100},
  };
  const sizing = {
    fit: 'FITS', lots_that_fit: 2, lots_that_fit_by_cash: 2, binding: 'cash', text: 'Lots that fit: 2 (by cash 2). Binding: cash.',
    loss_per_lot_at_stop: 2500, costs_per_lot: 42, slippage_per_lot: 55, loss_per_lot_all_in: 2597,
    cash_per_lot: 5027.11, worst_case_per_lot: 5027.11, unavailable: {}, notes: [],
  };
  const html = `<html class="density-comfort"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><link rel="stylesheet" href="/dashboard.css"><link rel="stylesheet" href="/desk-v2.css"></head><body><header class="topbar">SIMULATED desk fixture</header><section id="triggered-ideas"></section><script>window.readMarketJson=r=>r.json();window.MIA_DESK_V2_ON=true</script>${assets.filter(a => a.endsWith('.js')).map(a => `<script src="/${a}"></script>`).join('')}</body></html>`;
  await page.route('**/desk-t1120-fixture', route => route.fulfill({status: 200, contentType: 'text/html', body: html}));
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
    if (url.pathname.endsWith('/inbox/event-1120')) return route.fulfill({json: {
      mode: 'LIVE', view: 'full', item: {...card, sizing},
    }});
    if (url.pathname.endsWith('/risk-budget')) return route.fulfill({json: {live_cash: 10094.15}});
    if (url.pathname.endsWith('/risk-day')) return route.fulfill({json: {open_risk: 0, legs: []}});
    if (url.pathname.endsWith('/session/mode')) return route.fulfill({json: {
      mode: 'LIVE', calendar_verified: true, session: 'ACTIVE', schedule: {verified: true, new_alerts_allowed: true},
    }});
    return route.fulfill({json: {items: [], families: {}, alerts: [], active: [], queue: {items: []}}});
  });

  await page.goto('/desk-t1120-fixture');
  const row = page.locator('.dv-row[data-key="q:event-1120"]');
  await expect(row).toBeVisible();
  await row.click();
  const riskCard = page.locator('.dv-factcard[data-step="risk"]');
  await expect(riskCard).toContainText('₹2,597 all-in');
  await expect(riskCard).toContainText('Lots that fit');
  await expect(riskCard).toContainText('2 (by cash 2)');
  await expect(riskCard).toContainText('Kite cash');
  await expect(riskCard).toContainText('₹10,094');
  await expect(riskCard).toContainText('₹5,027 / lot');
  await expect(riskCard).not.toContainText('charges UNAVAILABLE');
  const oneLot = riskCard.locator('.dv-frow[data-key="1 lot"] dd');
  await expect(oneLot).toHaveAttribute('title', /charges ₹42/);
  await expect(oneLot).toHaveAttribute('title', /slippage ₹55/);
  await expect(oneLot).toHaveAttribute('title', /₹2,597/);
});
