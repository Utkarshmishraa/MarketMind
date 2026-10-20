import {test, expect, type Page} from './support/test';
import {BASE_URL} from './support/env';
import {VISUAL, expectScreen, linuxOnly} from './support/visual';
import path from 'node:path';

// /settings redirects to /system. Bundle the actual legacy component in memory so
// its browser capture exercises its CSS and interactions without a production route.
let legacyHtml: Promise<string> | undefined;
function legacySettingsFixture() {
  return legacyHtml ??= (async () => {
    const {build} = await import('vite');
    const root = process.cwd();
    const result = await build({
      configFile: false, envFile: false, root, logLevel: 'error',
      esbuild: {jsx: 'automatic'},
      resolve: {alias: {'@': root}},
      define: {'process.env': {NODE_ENV: 'production'}},
      plugins: [{name: 't1057-settings-fixture',
        resolveId(id) { if (id === 't1057-settings') return '\0t1057-settings'; },
        load(id) {
          if (id !== '\0t1057-settings') return;
          return `import React from 'react'; import {createRoot} from 'react-dom/client';
            import {LegacySettingsPage} from ${JSON.stringify(path.join(root, 'components/settings/LegacySettingsPage.jsx'))};
            import ${JSON.stringify(path.join(root, 'app/globals.css'))};
            createRoot(document.getElementById('fixture')).render(React.createElement(LegacySettingsPage));`;
        },
      }],
      build: {write: false, minify: false, rollupOptions: {input: 't1057-settings', output: {format: 'iife', inlineDynamicImports: true}}},
    });
    const output = (Array.isArray(result) ? result[0] : result).output;
    const js = output.filter(item => item.type === 'chunk').map(item => item.code).join('\n');
    const css = output.filter(item => item.type === 'asset' && item.fileName.endsWith('.css')).map(item => item.source).join('\n');
    return `<html><head><meta charset="utf-8"><style>${css}</style></head><body><p>SIMULATED legacy Settings component fixture</p><div id="fixture"></div><script>${js}</script></body></html>`;
  })();
}

async function fixtures(page: Page) {
  await page.clock.setFixedTime(new Date('2026-10-08T11:41:58+05:30'));
  await page.route('**/*', route => {
    const url = new URL(route.request().url());
    if (url.origin === new URL(BASE_URL).origin && !url.pathname.startsWith('/api/') && !url.pathname.startsWith('/mia-backend/')) return route.continue();
    const json = (body: unknown) => route.fulfill({contentType: 'application/json', body: JSON.stringify(body)});
    if (url.pathname.endsWith('/broker/kite/status')) return json({connected: true});
    if (url.pathname.endsWith('/zerodha/live-prices')) return route.fulfill({status: 503, contentType: 'application/json',
      body: JSON.stringify({detail: 'Kite WebSocket is disconnected — holding prices may be stale until it reconnects.'})});
    if (url.pathname.endsWith('/zerodha/holdings/manual')) return json({rows: [
      {id: 'simulated-1', instrument: 'RELIANCE', qty: 3, avgCost: 100, ltp: 125, invested: 300, curVal: 375, pnl: 75, netChg: 25, dayChg: 1.25},
      {id: 'simulated-2', instrument: 'INFY', qty: 1, avgCost: 200, ltp: 180, invested: 200, curVal: 180, pnl: -20, netChg: -10, dayChg: -.5},
    ], count: 2, rupees: true});
    if (url.pathname.endsWith('/zerodha/holdings')) return json([
      {symbol: 'RELIANCE', quantity: 3, avgPrice: 100, ltp: 125, pnl: 75, dayChangePct: 1.25},
      {symbol: 'INFY', quantity: 1, avgPrice: 200, ltp: 180, pnl: -20, dayChangePct: -.5},
    ]);
    if (url.pathname.includes('/analysis')) return json({
      summary: {lastClose: 125, currentRsi: 55, rsiLabel: 'neutral', high52w: 140, low52w: 90, drawdownFromHighPct: -10.71,
        supertrend: 'bullish', atr: 2, avgVolume20d: 100000, ema50: 120, ema200: 110}, candles: [], strategies: [],
      decisionPanelAnalysis: {signal: 'WATCH', price: {ltp: 125, pctChange: -1.5}, indicators: {rsi: 55}},
    });
    return route.fulfill({status: 503, contentType: 'application/json', body: JSON.stringify({detail: 'SIMULATED T-1057 unavailable fixture'})});
  });
}

for (const [width, height] of [[1366, 768], [1673, 908]]) {
  test(`T-1057 portfolio and stock decision palette ${width}`, VISUAL, async ({page}) => {
    linuxOnly();
    await page.setViewportSize({width, height});
    await fixtures(page);
    await page.goto('/portfolio');
    const kiteRows = page.getByTestId('kite-holdings-table').locator('tbody tr');
    await expect(kiteRows).toHaveCount(2);
    const secondKiteRowFits = await kiteRows.nth(1).evaluate(row => {
      const panel = row.closest('[data-testid="kite-holding-tiles"]');
      return {fits: row.getBoundingClientRect().bottom <= panel.getBoundingClientRect().bottom,
        rowBottom: row.getBoundingClientRect().bottom, panelBottom: panel.getBoundingClientRect().bottom,
        panelHeight: panel.clientHeight, scrollHeight: panel.scrollHeight};
    });
    expect(secondKiteRowFits, JSON.stringify(secondKiteRowFits)).toMatchObject({fits: true});
    const analyze = page.getByRole('button', {name: 'Analyze RELIANCE', exact: true});
    await expect(analyze).toBeVisible();
    await expect(page.getByText('Kite WebSocket is disconnected — holding prices may be stale until it reconnects.', {exact: true})).toBeVisible();
    await expectScreen(page, `portfolio-${width}x${height}`);
    await analyze.click();
    await expect(page.getByText('UNIFIED DECISION ANALYSIS', {exact: true})).toBeVisible();
    const change = page.getByText('-1.5%', {exact: true});
    await expect(change).toBeVisible();
    expect(await change.evaluate(el => (el as HTMLElement).style.color)).toBe('var(--sell-text)');
    await expectScreen(page, `stock-analysis-${width}x${height}`);
  });
  test(`T-1057 legacy settings palette ${width}`, VISUAL, async ({page}) => {
    linuxOnly();
    await page.setViewportSize({width, height});
    await fixtures(page);
    const html = await legacySettingsFixture();
    await page.route('**/__t1057-settings', route => route.fulfill({contentType: 'text/html', body: html}));
    await page.goto('/__t1057-settings');
    await expect(page.getByRole('heading', {name: 'Settings', exact: true})).toHaveText('Settings');
    await page.getByRole('button', {name: 'Broker Connections', exact: true}).click();
    await expect(page.getByText('Broker Connections', {exact: true}).last()).toBeVisible();
    await expectScreen(page, `legacy-settings-${width}x${height}`);
  });
}
