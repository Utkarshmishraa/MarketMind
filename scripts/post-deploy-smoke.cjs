#!/usr/bin/env node
// T-1133 (owner, 20 Oct 2026: "put playwright in place so it can run on gate deployment and capture any issues").
// Read-only Playwright smoke of the LIVE stack after a deploy: every page loads, renders content, throws no uncaught
// error, and serves the deployed build. Any non-GET request from the pages is aborted, so the smoke can never write,
// approve or order. T-1275: plus ONE write that changes nothing (scripts/smoke-write-probe.cjs: POST along the browser's
// path through the web write proxy, refused by decisions at body validation); it fails the smoke when browser writes do
// not reach the backend with the service token (the T-1273 defect: every write answered the proxy's own 404).
// T-1539: a page whose /api or /mia-backend read still answers 5xx after one retry FAILS the smoke (5xx was only a
// console warning, so a deploy with a broken API passed); requests that failed in the browser (net::ERR_FAILED ...)
// are counted per page and compared with the last good run (--baseline <its result.json>).
// T-1404 (T-1394 section 10, F2): a read-only performance probe per page, reported against that page's budget in the one
// config (mia/config/ui/perf-budget.json): first content, LCP, CLS, transfer / JS / CSS / data KB, DOM nodes. Over budget
// is a WARNING with both figures (the budgets gate in the release gate's Playwright specs, not in the live smoke).
// Usage: node scripts/post-deploy-smoke.cjs [--base <url, default production's>] [--sha <deployed sha>] [--out <dir>]
//        [--pages /a,/b] [--stamp <sha|none>] [--baseline <last good run's result.json>]
// Exit 0 = PASS, 1 = FAIL (the caller rolls back). Console errors are recorded as warnings (Kite-off days log them).
const fs = require('node:fs');
const path = require('node:path');
const {writeProbe} = require('./smoke-write-probe.cjs');
const {trackQuiet, firstContentMs, isStream} = require('./page-timing.cjs');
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

// --- T-1539: API reads that keep answering 5xx -------------------------------------------------------------------
/** A read of the app's own API (same origin, /api/... or /mia-backend/...): its 5xx answers are checked. */
function isApiRead(url, base) {
  try {
    const u = new URL(url);
    return u.origin === new URL(base).origin && (u.pathname.startsWith('/api/') || u.pathname.startsWith('/mia-backend/'));
  } catch { return false; }
}

/** A 503 the services give BY DESIGN while the market session is closed or Kite is logged out (decisions'
 * tracker_quotes, candle and broker-session routes): an honest state, recorded as a warning, not a broken deploy. */
const HONEST_503 = /market session is not active|market hours|kite|broker session|credentials unavailable/i;
const isHonestUnavailable = (status, detail) => status === 503 && HONEST_503.test(String(detail || ''));

/** The detail of an error answer: the JSON {detail} when there is one, else the start of the text. */
function errorDetail(text) {
  try {
    const j = JSON.parse(text);
    if (j && j.detail != null) return (typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail)).slice(0, 160);
  } catch { /* not JSON */ }
  return String(text || '').trim().slice(0, 160);
}

/** Every API read's answers in arrival order, by URL. last(url) is what the page saw most recently. */
function apiWatch() {
  const seen = new Map();
  return {
    record(url, status, detail = '') { if (!seen.has(url)) seen.set(url, []); seen.get(url).push({status, detail}); },
    urls: () => [...seen.keys()],
    last: url => seen.get(url).at(-1),
    answers: url => seen.get(url).map(a => a.status),
  };
}

/** For every API read whose LAST answer was 5xx, retry it once (a GET: read-only). Still 5xx = a FAIL, unless it is an
 * honest closed-session / Kite-off 503 (a warning). A 5xx the page itself recovered from (a later 2xx) passes. */
async function apiVerdicts(watch, retry) {
  const fails = [], warnings = [], api = [];
  for (const url of watch.urls()) {
    const last = watch.last(url);
    const row = {url, answers: watch.answers(url)};
    if (last.status >= 500) {
      let again;
      try { again = await retry(url); } catch (e) { again = {status: null, detail: String(e.message || e).split('\n')[0].slice(0, 160)}; }
      row.retry = again.status;
      const shortUrl = url.replace(/^https?:\/\/[^/]+/, '');
      if (again.status != null && again.status < 500) warnings.push(`${shortUrl} answered ${last.status}, retry ${again.status}`);
      else if (isHonestUnavailable(again.status, again.detail)) warnings.push(`${shortUrl} ${again.status} by design (${again.detail})`);
      else fails.push(`${shortUrl} still answers ${again.status ?? 'nothing'} after one retry${again.detail ? ` (${again.detail})` : ''}`);
    }
    if (row.answers.some(s => s >= 500)) api.push(row);
  }
  return {fails, warnings, api};
}

// --- T-1539: requests that failed in the browser, compared with the last good run --------------------------------
/** {total, byError} of the browser's request failures (the writes this smoke aborts on purpose are not passed in). */
function countFailed(errors) {
  const byError = {};
  for (const e of errors) byError[e] = (byError[e] || 0) + 1;
  return {total: errors.length, byError};
}

/** The last good run's failed-request count per page (from its result.json), or null when there is none. */
function readBaseline(file) {
  if (!file) return null;
  try {
    const doc = JSON.parse(fs.readFileSync(file, 'utf8'));
    const pages = {};
    for (const r of doc.results || []) if (r.failedRequests) pages[r.page] = r.failedRequests.total;
    return {sha: doc.sha || null, pages};
  } catch { return null; }
}

/** A warning when a page has MORE failed requests than in the last good run (with both figures), else null. */
function compareFailed(pagePath, failed, baseline) {
  if (!baseline || !(pagePath in baseline.pages)) return null;
  const before = baseline.pages[pagePath];
  return failed.total > before ? `${failed.total} failed request(s), last good run${baseline.sha ? ` ${baseline.sha}` : ''} had ${before}` : null;
}

// --- T-1404: the per-page performance probe against the budget config -------------------------------------------
/** The smoke's page -> its name in perf-budget.json (a page not listed there is held to the defaults). */
const BUDGET_PAGE = {'/dashboard': 'dashboard', '/orchestrator': 'desk', '/personal-trades': 'trades', '/market-insight': 'options',
  '/chart': 'charts', '/news': 'news', '/backtesting': 'backtest', '/system': 'system'};

/** A page's budget = the defaults overridden by pages[name]; a null value = that figure is not budgeted there. */
function pageBudget(pagePath, budget = BUDGET) {
  const name = BUDGET_PAGE[pagePath];
  const own = name && budget.pages[name];
  return {...budget.defaults, ...(own || {}), name: own ? name : 'defaults'};
}

// [figure measured, its budget key, label, unit]
const PERF_METRICS = [
  ['firstContentMs', 'kpiReadyMs', 'first content', ' ms'], ['lcpMs', 'lcpMs', 'LCP', ' ms'], ['cls', 'cls', 'CLS', ''],
  ['transferKB', 'transferKB', 'transfer', ' KB'], ['jsKB', 'jsKB', 'JS', ' KB'], ['cssKB', 'cssKB', 'CSS', ' KB'],
  ['dataKB', 'dataKB', 'data', ' KB'], ['domNodes', 'domNodes', 'DOM nodes', ''],
];

/** Every budgeted figure against its budget: {checks: [{metric, value, budget, over}], warnings: [over-budget lines]}. */
function budgetReport(perf, budget) {
  const checks = [], warnings = [];
  for (const [metric, key, label, unit] of PERF_METRICS) {
    const value = perf[metric], limit = budget[key];
    if (value == null || limit == null) continue;
    const over = value > limit;
    checks.push({metric, value, budget: limit, over});
    if (over) warnings.push(`${label} ${value}${unit} over budget ${limit}${unit}`);
  }
  return {checks, warnings};
}

/** In each frame of the page (read-only): load time, bytes moved by kind, LCP, layout shift and DOM size. */
async function framePerf() {
  const nav = performance.getEntriesByType('navigation')[0];
  let transferB = nav ? nav.transferSize || 0 : 0, jsB = 0, cssB = 0, dataB = 0;
  for (const e of performance.getEntriesByType('resource')) {
    const size = e.transferSize || 0;   // 0 for a cached file or a cross-origin one without Timing-Allow-Origin
    const file = e.name.split('?')[0];
    transferB += size;
    if (e.initiatorType === 'script' || /\.m?js$/.test(file)) jsB += size;
    else if (e.initiatorType === 'css' || /\.css$/.test(file)) cssB += size;
    else if (e.initiatorType === 'fetch' || e.initiatorType === 'xmlhttprequest') dataB += size;
  }
  const buffered = type => new Promise(resolve => {
    try {
      const got = [];
      const o = new PerformanceObserver(list => got.push(...list.getEntries()));
      o.observe({type, buffered: true});
      setTimeout(() => { o.disconnect(); resolve(got); }, 50);
    } catch { resolve(null); }
  });
  const lcp = await buffered('largest-contentful-paint');
  const shifts = await buffered('layout-shift');
  return {
    loadMs: nav && nav.loadEventEnd ? Math.round(nav.loadEventEnd) : null, transferB, jsB, cssB, dataB,
    lcpMs: lcp && lcp.length ? Math.round(lcp[lcp.length - 1].startTime) : null,
    cls: shifts ? shifts.filter(s => !s.hadRecentInput).reduce((a, s) => a + s.value, 0) : null,
    domNodes: document.getElementsByTagName('*').length,
  };
}

/** The page's figures: bytes, layout shift and DOM nodes summed over its frames (the Desk runs in one); load time and
 * LCP from the top frame. */
function mergeFrames(frames, firstContent) {
  const top = frames[0];
  const sum = k => frames.reduce((a, f) => a + (f[k] || 0), 0);
  const kb = k => Math.round(sum(k) / 1024);
  const cls = frames.some(f => f.cls != null) ? Math.round(sum('cls') * 1000) / 1000 : null;
  return {firstContentMs: firstContent, loadMs: top ? top.loadMs : null, lcpMs: top ? top.lcpMs : null, cls,
    transferKB: kb('transferB'), jsKB: kb('jsB'), cssKB: kb('cssB'), dataKB: kb('dataB'), domNodes: sum('domNodes')};
}

async function measurePerf(page, firstContent) {
  const frames = [];
  for (const frame of page.frames()) {
    try { frames.push(await frame.evaluate(`(${framePerf.toString()})()`)); } catch { /* a frame that navigated away */ }
  }
  return mergeFrames(frames, firstContent);
}

const READ_METHODS = ['GET', 'HEAD', 'OPTIONS'];

// --- one page --------------------------------------------------------------------------------------------------
async function checkPage(browser, p, baseline) {
  const page = await browser.newPage({viewport: {width: 1366, height: 768}});
  const r = {page: p, fails: [], warnings: []};
  const watch = apiWatch();
  const failedErrors = [];
  const pending = [];
  page.on('pageerror', e => r.fails.push(`uncaught: ${String(e.message || e).slice(0, 200)}`));
  page.on('console', m => { if (m.type() === 'error') r.warnings.push(`console: ${m.text().slice(0, 200)}`); });
  page.on('response', resp => {
    const req = resp.request();
    if (!isApiRead(resp.url(), BASE) || req.method() !== 'GET' || isStream(req)) return;
    const status = resp.status();
    if (status < 500) { watch.record(resp.url(), status); return; }
    pending.push(resp.text().then(errorDetail, () => '').then(detail => watch.record(resp.url(), status, detail)));
  });
  // the non-GET requests this smoke aborts itself are not failures of the page
  page.on('requestfailed', req => { if (READ_METHODS.includes(req.method())) failedErrors.push((req.failure() || {}).errorText || 'failed'); });
  await page.route('**/*', route => (READ_METHODS.includes(route.request().method()) ? route.continue() : route.abort()));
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
    if (content == null) r.warnings.push('no card or main content with text within 15 s');
    // T-1404: every budgeted figure of this page against its budget (over = a warning with both figures)
    const budget = pageBudget(p);
    const perf = await measurePerf(page, content);
    const report = budgetReport(perf, budget);
    r.perf = {budget: budget.name, ...perf, checks: report.checks};
    r.warnings.push(...report.warnings);
    const text = await page.locator('body').innerText();
    if (text.trim().length < 200) r.fails.push(`almost empty page (${text.trim().length} chars)`);
    if (STAMP && STAMP !== 'none' && p === '/dashboard' && !(await page.content()).includes(STAMP.slice(0, 7))) r.fails.push(`build stamp is not ${STAMP.slice(0, 7)}`);
    await page.screenshot({path: path.join(OUT, `${p.slice(1).replace(/\W+/g, '-')}.png`)});
  } catch (e) {
    r.fails.push(`load: ${String(e.message || e).split('\n')[0].slice(0, 200)}`);
  }
  r.ms = Date.now() - t0;
  await Promise.all(pending);
  const verdict = await apiVerdicts(watch, async url => {
    const again = await page.request.get(url, {timeout: 10000, failOnStatusCode: false});
    return {status: again.status(), detail: again.status() >= 500 ? errorDetail(await again.text().catch(() => '')) : ''};
  });
  r.fails.push(...verdict.fails);
  r.warnings.push(...verdict.warnings);
  r.api5xx = verdict.api;
  r.failedRequests = countFailed(failedErrors);
  const more = compareFailed(p, r.failedRequests, baseline);
  if (more) r.warnings.push(more);
  await page.close();
  return r;
}

async function main() {
  fs.mkdirSync(OUT, {recursive: true});
  const baseline = readBaseline(arg('baseline', ''));
  // 20 Oct (first prod/dev switchover): the container reported healthy before its port answered from WSL, so every page
  // failed with ERR_CONNECTION_REFUSED and the deploy rolled back. Wait up to 90 s for the app to answer, then test.
  const ready = Date.now() + 90000;
  for (;;) {
    try { const r = await fetch(BASE + '/dashboard', {signal: AbortSignal.timeout(5000)}); if (r.status < 500) break; } catch { /* not up yet */ }
    if (Date.now() > ready) { console.log(`[FAIL] post-deploy smoke — ${BASE} did not answer within 90 s`); return 1; }
    await new Promise(r => setTimeout(r, 2000));
  }
  const {chromium} = require('playwright');
  const browser = await chromium.launch();
  const results = [];
  for (const p of PAGES) results.push(await checkPage(browser, p, baseline));
  await browser.close();
  const probe = await writeProbe(BASE);
  results.push({page: 'write probe', fails: probe.ok ? [] : [probe.reason], warnings: [], ms: 0, status: probe.status});
  fs.writeFileSync(path.join(OUT, 'result.json'), JSON.stringify({base: BASE, sha: SHA || null, at: new Date().toISOString(), baseline: baseline && baseline.sha, results}, null, 1));
  const failed = results.filter(r => r.fails.length);
  for (const r of results) {
    const timing = r.settledMs == null ? '' : ` · first content ${r.firstContentMs ?? '-'} ms, settled ${r.settledMs} ms`;
    const failedReq = r.failedRequests && r.failedRequests.total ? ` · ${r.failedRequests.total} failed request(s)` : '';
    console.log(`${r.fails.length ? 'FAIL' : 'ok  '} ${r.page.padEnd(17)} ${String(r.ms).padStart(6)} ms${timing}${failedReq}${r.warnings.length ? ` · ${r.warnings.length} warning(s)` : ''}${r.fails.length ? ` · ${r.fails.join(' | ')}` : ''}`);
  }
  // T-1404: the per-page speed report against the budgets ('!' = over budget)
  for (const r of results.filter(x => x.perf)) {
    console.log(`perf ${r.page.padEnd(17)} [${r.perf.budget}] ${r.perf.checks.map(c => `${c.over ? '!' : ''}${c.metric} ${c.value}/${c.budget}`).join(', ')}`);
  }
  console.log(failed.length ? `[FAIL] post-deploy smoke — ${failed.length} of ${results.length} checks (${OUT})` : `[PASS] post-deploy smoke — ${results.length - 1} pages + write probe (${OUT})`);
  return failed.length ? 1 : 0;
}

module.exports = {pageBudget, budgetReport, mergeFrames, isApiRead, isHonestUnavailable, errorDetail, apiWatch, apiVerdicts, countFailed, readBaseline, compareFailed};

if (require.main === module) {
  main().then(code => process.exit(code), e => { console.log(`[FAIL] post-deploy smoke — ${e.message}`); process.exit(1); });
}
