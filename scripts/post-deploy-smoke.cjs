#!/usr/bin/env node
// T-1133 (owner, 20 Oct 2026: "put playwright in place so it can run on gate deployment and capture any issues").
// Read-only Playwright smoke of the LIVE stack after a deploy: every page loads, renders content, throws no uncaught
// error, and serves the deployed build. Any non-GET request from the pages is aborted, so the smoke can never write,
// approve or order. T-1275: plus ONE write that changes nothing (scripts/smoke-write-probe.cjs: POST along the browser's
// path through the web write proxy, refused by decisions at body validation); it fails the smoke when browser writes do
// not reach the backend with the service token (the T-1273 defect: every write answered the proxy's own 404).
// Usage: node scripts/post-deploy-smoke.cjs [--base <url, default production's>] [--sha <deployed sha>] [--out <dir>]
// Exit 0 = PASS, 1 = FAIL (the caller rolls back). Console errors are recorded as warnings (Kite-off days log them).
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('playwright');
const {writeProbe} = require('./smoke-write-probe.cjs');
const {trackQuiet, firstContentMs} = require('./page-timing.cjs');
// T-1515: the per-page budgets (one config, mia/config/ui/perf-budget.json): over budget is a WARNING with the figure
const BUDGET = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'mia', 'config', 'ui', 'perf-budget.json'), 'utf8'));

const arg = (name, dflt) => { const i = process.argv.indexOf(`--${name}`); return i > 0 ? process.argv[i + 1] : dflt; };
// T-1575: production's URL from the one list of environments (deploy/docker/environments.json)
const PROD_URL = require(path.join(__dirname, '..', 'deploy', 'docker', 'environments.json')).environments.prod.url;
const BASE = arg('base', PROD_URL);
const SHA = (arg('sha', '') || '').slice(0, 8);
// 20 Oct: a one-service hotfix (e.g. the Desk service) leaves the web app's build stamp as it was; the caller passes
// --stamp none so the stamp is checked only when the web app itself was deployed
const STAMP = (arg('stamp', SHA) || '').slice(0, 8);
const OUT = arg('out', path.join(__dirname, '..', 'local-data', 'deploy-smoke', SHA || 'latest'));
const ALL_PAGES = ['/dashboard', '/orchestrator', '/personal-trades', '/market-insight', '/chart', '/news', '/backtesting', '/system', '/portfolio'];
// T-1253: a one-service hotfix smokes that service's pages (--pages /a,/b from scripts/hotfix_plan.py); default every page
const ASKED = String(arg('pages', '') || '').split(',').map(p => p.trim()).filter(p => p.startsWith('/'));
const PAGES = ASKED.length ? ASKED : ALL_PAGES;

(async () => {
  fs.mkdirSync(OUT, {recursive: true});
  // 20 Oct (first prod/dev switchover): the container reported healthy before its port answered from WSL, so every page
  // failed with ERR_CONNECTION_REFUSED and the deploy rolled back. Wait up to 90 s for the app to answer, then test.
  const ready = Date.now() + 90000;
  for (;;) {
    try { const r = await fetch(BASE + '/dashboard', {signal: AbortSignal.timeout(5000)}); if (r.status < 500) break; } catch { /* not up yet */ }
    if (Date.now() > ready) { console.log(`[FAIL] post-deploy smoke — ${BASE} did not answer within 90 s`); process.exit(1); }
    await new Promise(r => setTimeout(r, 2000));
  }
  const browser = await chromium.launch();
  const results = [];
  for (const p of PAGES) {
    const page = await browser.newPage({viewport: {width: 1366, height: 768}});
    const r = {page: p, fails: [], warnings: []};
    page.on('pageerror', e => r.fails.push(`uncaught: ${String(e.message || e).slice(0, 200)}`));
    page.on('console', m => { if (m.type() === 'error') r.warnings.push(`console: ${m.text().slice(0, 200)}`); });
    await page.route('**/*', route => (['GET', 'HEAD', 'OPTIONS'].includes(route.request().method()) ? route.continue() : route.abort()));
    const t0 = Date.now();
    // T-1515: settled = no data read in flight for 500 ms; the page's long-lived event streams are named, not waited for
    const quiet = trackQuiet(page);
    try {
      const resp = await page.goto(BASE + p, {waitUntil: 'domcontentloaded', timeout: 30000});
      if (!resp || resp.status() >= 400) r.fails.push(`HTTP ${resp ? resp.status() : 'no response'}`);
      const [content, settle] = await Promise.all([firstContentMs(page, t0), quiet.wait()]);
      r.firstContentMs = content;
      r.settledMs = settle.settledMs;
      r.streams = settle.streams;
      if (settle.timedOut) r.warnings.push(`data reads still running after ${settle.settledMs / 1000} s: ${settle.busy.join(' ')}`);
      const kpiReady = BUDGET.defaults.kpiReadyMs;
      if (content == null) r.warnings.push('no card or main content with text within 15 s');
      else if (content > kpiReady) r.warnings.push(`first content after ${content} ms (budget ${kpiReady} ms)`);
      const text = await page.locator('body').innerText();
      if (text.trim().length < 200) r.fails.push(`almost empty page (${text.trim().length} chars)`);
      if (STAMP && STAMP !== 'none' && p === '/dashboard' && !(await page.content()).includes(STAMP.slice(0, 7))) r.fails.push(`build stamp is not ${STAMP.slice(0, 7)}`);
      await page.screenshot({path: path.join(OUT, `${p.slice(1).replace(/\W+/g, '-')}.png`)});
    } catch (e) {
      r.fails.push(`load: ${String(e.message || e).split('\n')[0].slice(0, 200)}`);
    }
    r.ms = Date.now() - t0;
    results.push(r);
    await page.close();
  }
  await browser.close();
  const probe = await writeProbe(BASE);
  results.push({page: 'write probe', fails: probe.ok ? [] : [probe.reason], warnings: [], ms: 0, status: probe.status});
  fs.writeFileSync(path.join(OUT, 'result.json'), JSON.stringify({base: BASE, sha: SHA || null, at: new Date().toISOString(), results}, null, 1));
  const failed = results.filter(r => r.fails.length);
  for (const r of results) {
    const timing = r.settledMs == null ? '' : ` · first content ${r.firstContentMs ?? '-'} ms, settled ${r.settledMs} ms`;
    console.log(`${r.fails.length ? 'FAIL' : 'ok  '} ${r.page.padEnd(17)} ${String(r.ms).padStart(6)} ms${timing}${r.warnings.length ? ` · ${r.warnings.length} warning(s)` : ''}${r.fails.length ? ` · ${r.fails.join(' | ')}` : ''}`);
  }
  console.log(failed.length ? `[FAIL] post-deploy smoke — ${failed.length} of ${results.length} checks (${OUT})` : `[PASS] post-deploy smoke — ${results.length - 1} pages + write probe (${OUT})`);
  process.exit(failed.length ? 1 : 0);
})().catch(e => { console.log(`[FAIL] post-deploy smoke — ${e.message}`); process.exit(1); });
