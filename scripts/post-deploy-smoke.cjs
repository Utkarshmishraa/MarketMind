#!/usr/bin/env node
// T-1133 (owner, 20 Oct 2026: "put playwright in place so it can run on gate deployment and capture any issues").
// Read-only Playwright smoke of the LIVE stack after a deploy: every page loads, renders content, throws no uncaught
// error, and serves the deployed build. Any non-GET request from the pages is aborted, so the smoke can never write,
// approve or order. T-1275: plus ONE write that changes nothing (scripts/smoke-write-probe.cjs: POST along the browser's
// path through the web write proxy, refused by ideas at body validation); it fails the smoke when browser writes do
// not reach the backend with the service token (the T-1273 defect: every write answered the proxy's own 404).
// T-1539: a page whose /api read still answers 5xx after one retry FAILS the smoke (5xx was only a
// console warning, so a deploy with a broken API passed); requests that failed in the browser (net::ERR_FAILED ...)
// are counted per page and compared with the last good run (--baseline <its result.json>).
// T-1404 (T-1394 section 10, F2): a read-only performance probe per page, reported against that page's budget in the one
// config (core/config/ui/perf-budget.json): first content, LCP, CLS, transfer / JS / CSS / data KB, DOM nodes. Over budget
// is a WARNING with both figures (the budgets gate in the release gate's Playwright specs, not in the live smoke).
// T-1661 (owner 24 Oct: "capture slowness automatically"): every page's SETTLED time (until no /api read
// has been in flight for 1 s, capped) and every data read's duration and size, against the budgets in the one config.
// T-1692 (24 Oct): slowness never fails the smoke. A deploy restarts every service, so the first reads hit cold caches
// (24 Oct: c899f2c4 and the old 859872e2 both read 1.5-2.6 s cold, and the 3x rule rolled back a good release);
// over budget and over 3x it are warnings printed first, and the live probe + auto-tickets follow them up (owner 22 Oct:
// gates warn, the owner decides). Only errors (5xx, failed loads, the write probe) fail it. No screenshots (owner 24 Oct). --probe = the scheduled live perf probe (run by the host
// watchdog through scripts/perf-probe.sh): read-only pages only (no write probe, no build stamp, no screenshot, no
// retries), writes <out>/<UTC stamp>.json + latest.json (default local-data/perf-probe) and never fails on budgets.
// Usage: node scripts/post-deploy-smoke.cjs [--base <url, default production's>] [--sha <deployed sha>] [--out <dir>]
//        [--pages /a,/b] [--stamp <sha|none>] [--baseline <last good run's result.json>] [--probe [--keep <n>]]
//        [--budget <file>] [--env prod|dev (default: the environment whose loopback port --base uses)]
// Exit 0 = PASS, 1 = FAIL (the caller rolls back). Console errors are recorded as warnings (Kite-off days log them).
const fs = require('node:fs');
const path = require('node:path');
const {writeProbe} = require('./smoke-write-probe.cjs');
const {trackQuiet, firstContentMs, isStream, CAP_MS} = require('./page-timing.cjs');

const arg = (name, dflt) => { const i = process.argv.indexOf(`--${name}`); return i > 0 ? process.argv[i + 1] : dflt; };
// T-1661: the scheduled read-only perf probe (no write probe, no stamp, no screenshots)
const PROBE = process.argv.includes('--probe');
// T-1515: the per-page budgets (one config, core/config/ui/perf-budget.json): over budget is a WARNING with the figure.
// --budget <file> is for the node tests only (a fixture budget).
const BUDGET = JSON.parse(fs.readFileSync(arg('budget', path.join(__dirname, '..', 'core', 'config', 'ui', 'perf-budget.json')), 'utf8'));
// T-1575: production's URL from the one list of environments (deploy/docker/environments.json)
const ENVIRONMENTS = require(path.join(__dirname, '..', 'deploy', 'docker', 'environments.json')).environments;
const PROD_URL = ENVIRONMENTS.prod.url;
const BASE = arg('base', PROD_URL);

/** T-1699: the environment (environments.json entry) a base URL belongs to: a loopback host on that environment's
 * published port (Run-Docker smokes the dev stack at http://127.0.0.1:3000, its url is http://localhost:3000), else null. */
function environmentOf(base, envs = ENVIRONMENTS) {
  let u;
  try { u = new URL(base); } catch { return null; }
  if (!['127.0.0.1', 'localhost', '[::1]'].includes(u.hostname)) return null;
  const port = Number(u.port || (u.protocol === 'https:' ? 443 : 80));
  return Object.values(envs).find(e => Number(e.port) === port) || null;
}
// --env <name> names the environment outright (the node tests' fake app runs on a random port)
const SMOKE_ENV = arg('env', '') ? ENVIRONMENTS[arg('env', '')] || null : environmentOf(BASE);
const KITE_LOGIN = !SMOKE_ENV || SMOKE_ENV.kite_login !== false;
const SHA = (arg('sha', '') || '').slice(0, 8);
// 20 Oct: a one-service hotfix (e.g. the Desk service) leaves the web app's build stamp as it was; the caller passes
// --stamp none so the stamp is checked only when the web app itself was deployed
const STAMP = (arg('stamp', SHA) || '').slice(0, 8);
const OUT = arg('out', PROBE ? path.join(__dirname, '..', 'local-data', 'perf-probe')
  : path.join(__dirname, '..', 'local-data', 'deploy-smoke', SHA || 'latest'));
const ALL_PAGES = ['/home', '/ideas', '/trades', '/option-chain', '/charts', '/news', '/research', '/system', '/trades?tab=holdings'];
// T-1253: a one-service hotfix smokes that service's pages (--pages /a,/b from scripts/hotfix_plan.py); default every page
const ASKED = String(arg('pages', '') || '').split(',').map(p => p.trim()).filter(p => p.startsWith('/'));
const PAGES = ASKED.length ? ASKED : ALL_PAGES;

// --- T-1539: API reads that keep answering 5xx -------------------------------------------------------------------
/** A read of the app's own API (same origin, /api/...): its 5xx answers are checked. */
function isApiRead(url, base) {
  try {
    const u = new URL(url);
    return u.origin === new URL(base).origin && u.pathname.startsWith('/api/');
  } catch { return false; }
}

/** A 503 the services give BY DESIGN while the market session is closed or Kite is logged out (ideas'
 * tracker_quotes, candle and broker-session routes): an honest state, recorded as a warning, not a broken deploy. */
const HONEST_503 = /market session is not active|market hours|kite|broker session|credentials unavailable/i;
/** T-1699 (24 Oct 12:12: `mm dev up` served the local copy but reported FAILED): on an environment without a Kite login
 * (environments.json kite_login false, the dev stack) the instrument catalogues have no source BY DESIGN: the server's
 * index catalogue ("Index catalogue unavailable; check broker connection") and ideas' watch catalogue ("Insight
 * instrument catalogue unavailable (503)"). Production, where Kite is expected, keeps failing on them. */
const NO_KITE_503 = /check broker connection|instrument catalogue unavailable/i;
const isHonestUnavailable = (status, detail, kiteLogin = KITE_LOGIN) => status === 503
  && (HONEST_503.test(String(detail || '')) || (!kiteLogin && NO_KITE_503.test(String(detail || ''))));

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
/** A page's budget = the defaults overridden by pages[name]; a null value = that figure is not budgeted there. The page's
 * name comes from perf-budget.json routes, the one page -> budget map (T-1661; a page not listed is held to the defaults). */
function pageBudget(pagePath, budget = BUDGET) {
  const name = (budget.routes || {})[pagePath];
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

/** In each frame of the page (read-only): load time, bytes moved by kind, LCP, layout shift and DOM size. T-2102: plus
 * the largest files moved ({path, kind, B}) and the largest layout shifts with the elements that moved ({value, nodes}),
 * so a page over its byte or CLS budget names its cause in the probe file. */
async function framePerf() {
  const nav = performance.getEntriesByType('navigation')[0];
  let transferB = nav ? nav.transferSize || 0 : 0, jsB = 0, cssB = 0, dataB = 0;
  const files = [];
  for (const e of performance.getEntriesByType('resource')) {
    const size = e.transferSize || 0;   // 0 for a cached file or a cross-origin one without Timing-Allow-Origin
    const file = e.name.split('?')[0];
    transferB += size;
    let kind = 'other';
    if (e.initiatorType === 'script' || /\.m?js$/.test(file)) { jsB += size; kind = 'js'; }
    else if (e.initiatorType === 'css' || /\.css$/.test(file)) { cssB += size; kind = 'css'; }
    else if (e.initiatorType === 'fetch' || e.initiatorType === 'xmlhttprequest') { dataB += size; kind = 'data'; }
    let at = e.name;
    try { const u = new URL(e.name); at = u.pathname + u.search; } catch { /* keep the raw name */ }
    files.push({path: at.slice(0, 200), kind, B: size});
  }
  const largest = files.sort((a, b) => b.B - a.B).slice(0, 8);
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
  const nodeName = n => {
    if (!n || n.nodeType !== 1) return n && n.nodeName ? n.nodeName.toLowerCase() : '?';
    const tid = n.getAttribute('data-testid');
    const cls = typeof n.className === 'string' ? n.className.trim().split(/\s+/)[0] : '';
    return `${n.tagName.toLowerCase()}${tid ? `[data-testid=${tid}]` : n.id ? `#${n.id}` : cls ? `.${cls}` : ''}`;
  };
  const counted = shifts ? shifts.filter(s => !s.hadRecentInput) : null;
  const shiftList = counted ? [...counted].sort((a, b) => b.value - a.value).slice(0, 5).map(s => ({
    value: Math.round(s.value * 10000) / 10000, atMs: Math.round(s.startTime), nodes: (s.sources || []).map(x => nodeName(x.node)).slice(0, 4),
  })) : null;
  return {
    loadMs: nav && nav.loadEventEnd ? Math.round(nav.loadEventEnd) : null, transferB, jsB, cssB, dataB,
    lcpMs: lcp && lcp.length ? Math.round(lcp[lcp.length - 1].startTime) : null,
    cls: counted ? counted.reduce((a, s) => a + s.value, 0) : null,
    domNodes: document.getElementsByTagName('*').length, largest, shifts: shiftList,
  };
}

/** The page's figures: bytes, layout shift and DOM nodes summed over its frames (the Desk runs in one); load time and
 * LCP from the top frame. T-2102: plus the largest files (KB) and layout shifts over all frames, largest first. */
function mergeFrames(frames, firstContent) {
  const top = frames[0];
  const sum = k => frames.reduce((a, f) => a + (f[k] || 0), 0);
  const kb = k => Math.round(sum(k) / 1024);
  const cls = frames.some(f => f.cls != null) ? Math.round(sum('cls') * 1000) / 1000 : null;
  const largest = frames.flatMap(f => f.largest || []).sort((a, b) => b.B - a.B).slice(0, 8)
    .map(f => ({path: f.path, kind: f.kind, KB: Math.round(f.B / 102.4) / 10}));
  const shifts = frames.flatMap((f, i) => (f.shifts || []).map(s => ({...s, frame: i}))).sort((a, b) => b.value - a.value).slice(0, 5);
  return {firstContentMs: firstContent, loadMs: top ? top.loadMs : null, lcpMs: top ? top.lcpMs : null, cls,
    transferKB: kb('transferB'), jsKB: kb('jsB'), cssKB: kb('cssB'), dataKB: kb('dataB'), domNodes: sum('domNodes'), largest, shifts};
}

async function measurePerf(page, firstContent) {
  const frames = [];
  for (const frame of page.frames()) {
    try { frames.push(await frame.evaluate(`(${framePerf.toString()})()`)); } catch { /* a frame that navigated away */ }
  }
  return mergeFrames(frames, firstContent);
}

// --- T-1661: settled time and every data read against its budget ------------------------------------------------
const SETTLED_QUIET_MS = 1000;        // settled = no /api read in flight for 1 s
const PROBE_CAP_MS = 20000;           // the probe waits a little longer than the smoke (Options took 6 s on 24 Oct)
// Fallbacks while perf-budget.json has no figure: a page's settled budget (pages[name].settledMs / defaults.settledMs;
// null = not budgeted) and a read's budget (reads[name] / reads.default / defaults.readMs; owner 24 Oct: 500 ms a read)
const SETTLED_FALLBACK_MS = 3000;
const READ_FALLBACK_MS = 500;
const SLOW_READ_FACTOR = 3;           // a read slower than 3x its budget is listed apart (a warning; T-1692)

/** A data read's stable name: its last path segment without the /api/ prefix and without
 * id-like segments, plus ?view=... when the read is one view of a route (monitor?view=alerts). */
function readName(url) {
  let u;
  try { u = new URL(url); } catch { return String(url); }
  const segs = u.pathname.split('/').filter(Boolean);
  if (segs[0] === 'api') segs.splice(0, 1);
  const named = segs.filter(x => !/^\d+$/.test(x) && !/^[0-9a-f-]{12,}$/i.test(x));
  const name = named.at(-1) || u.pathname;
  const view = u.searchParams.get('view');
  return view ? `${name}?view=${view}` : name;
}

/** A read's budget in ms from the one config: reads[name], reads.default, defaults.readMs, else 500. */
function readBudgetMs(name, budget = BUDGET) {
  const own = budget.reads || {};
  const v = own[name] ?? own.default ?? (budget.defaults || {}).readMs;
  return typeof v === 'number' ? v : READ_FALLBACK_MS;
}

/** A page's settled budget in ms (its merged pageBudget): settledMs, null = not budgeted, absent = the fallback. */
const settledBudgetMs = pb => (pb.settledMs === null ? null : typeof pb.settledMs === 'number' ? pb.settledMs : SETTLED_FALLBACK_MS);

/** Times every same-origin API GET of a page (not the streams): {name, path, status, ms, bytes, honest}. */
function readTimer(page, base, now = Date.now) {
  const started = new Map();
  const reads = [];
  const pending = [];
  page.on('request', req => {
    if (req.method() === 'GET' && isApiRead(req.url(), base) && !isStream(req)) started.set(req, now());
  });
  const finish = (req, failed) => {
    if (!started.has(req)) return;
    const ms = Math.round(now() - started.get(req));
    started.delete(req);
    pending.push((async () => {
      let status = null, bytes = null, detail = '';
      if (!failed) {
        try {
          const resp = await req.response();
          if (resp) { status = resp.status(); if (status >= 500) detail = errorDetail(await resp.text().catch(() => '')); }
        } catch { /* the page closed */ }
        try { bytes = (await req.sizes()).responseBodySize; } catch { /* no sizes for this request */ }
      }
      const u = new URL(req.url());
      reads.push({name: readName(req.url()), path: u.pathname + u.search, status, ms, bytes, honest: isHonestUnavailable(status, detail)});
    })());
  };
  page.on('requestfinished', req => finish(req, false));
  page.on('requestfailed', req => finish(req, true));
  return {done: async () => { await Promise.all(pending); return reads; }};
}

/** Timed rows (each with budgetMs) against their budgets. Counted: answered, and not an honest closed-market /
 * Kite-off 503. fails = slower than factor x budget (the smoke fails on them); warnings = over budget within that. */
function overReport(rows, label, factor = SLOW_READ_FACTOR) {
  const counted = rows.filter(r => r.status != null && !r.honest);
  const fails = counted.filter(r => r.ms > factor * r.budgetMs)
    .map(r => `${label(r)} took ${r.ms} ms, over ${factor}x its budget ${r.budgetMs} ms (${r.path})`);
  const warnings = counted.filter(r => r.ms > r.budgetMs && r.ms <= factor * r.budgetMs)
    .map(r => `${label(r)} ${r.ms} ms over budget ${r.budgetMs} ms`);
  return {rows, fails, warnings};
}

/** A page's data reads against their budgets (overReport). */
function readReport(reads, budget = BUDGET, factor = SLOW_READ_FACTOR) {
  return overReport(reads.map(r => ({...r, budgetMs: readBudgetMs(r.name, budget)})), r => `data read ${r.name}`, factor);
}

// --- T-1661 (owner 24 Oct: "similar check for our api response time"): key API reads timed directly ---------------
/** The key API reads of the one config (perf-budget.json apiReads: {service, route, path}), GET paths only. */
const apiReadList = (budget = BUDGET) => (Array.isArray(budget.apiReads) ? budget.apiReads : [])
  .filter(e => e && typeof e.path === 'string' && e.path.startsWith('/') && e.service && e.route);

/** An API read's budget: its own budgetMs, else apiP95Ms[service], else the read budget of its name. */
function apiBudgetMs(entry, budget = BUDGET) {
  // T-4146: a route that only passes a question on to Kite has its own measured budget (kitePassThrough), as page_timing.api_budget
  const kite = (Array.isArray(budget.kitePassThrough) ? budget.kitePassThrough : [])
    .find(k => k && k.service === entry.service && k.route === entry.route);
  const own = entry.budgetMs ?? (kite && kite.budgetMs) ?? (budget.apiP95Ms || {})[entry.service];
  return typeof own === 'number' ? own : readBudgetMs(readName(`http://x${entry.path}`), budget);
}

/** Each key API read once, in turn, through the front door (GET, 15 s cap): {kind: 'api', key, ..., ms, status}. */
async function timeApiReads(base, budget = BUDGET, {get = fetch, now = Date.now} = {}) {
  const rows = [];
  for (const e of apiReadList(budget)) {
    const t0 = now();
    let status = null, bytes = null, detail = '';
    try {
      const resp = await get(base + e.path, {method: 'GET', signal: AbortSignal.timeout(15000)});
      const text = await resp.text();
      status = resp.status;
      bytes = Buffer.byteLength(text);
      if (status >= 500) detail = errorDetail(text);
    } catch (err) {
      detail = String(err.message || err).split('\n')[0].slice(0, 160);
    }
    rows.push({kind: 'api', key: `[perf] api ${e.service} ${e.route}`, service: e.service, route: e.route, path: e.path,
      status, ms: Math.round(now() - t0), bytes, budgetMs: apiBudgetMs(e, budget), honest: isHonestUnavailable(status, detail),
      ...(status == null ? {error: detail} : {})});
  }
  return rows;
}

/** The key API reads against their budgets (overReport). */
const apiReport = (rows, factor = SLOW_READ_FACTOR) => overReport(rows, r => `API read ${r.service} ${r.route}`, factor);

/** The probe's over-budget list with the stable keys the watchdog's auto-ticket uses: one row per slow page
 * ("[perf] /option-chain settled") and per slow read name, its slowest answer ("[perf] read atm-signals"). */
function probeOver(results, apiRows = []) {
  const over = new Map();
  for (const a of apiRows) {
    if (a.status == null || a.honest || !(a.ms > a.budgetMs)) continue;
    over.set(a.key, {key: a.key, kind: 'api', name: `${a.service} ${a.route}`, service: a.service, route: a.route, ms: a.ms, budgetMs: a.budgetMs});
  }
  for (const r of results) {
    if (r.settledMs != null && r.settledBudgetMs != null && r.settledMs > r.settledBudgetMs) {
      const key = `[perf] ${r.page} settled`;
      over.set(key, {key, kind: 'page', name: r.page, page: r.page, ms: r.settledMs, budgetMs: r.settledBudgetMs});
    }
    for (const x of r.reads || []) {
      if (x.status == null || x.honest || !(x.ms > x.budgetMs)) continue;
      const key = `[perf] read ${x.name}`;
      const prev = over.get(key);
      if (!prev || x.ms > prev.ms) over.set(key, {key, kind: 'read', name: x.name, page: r.page, ms: x.ms, budgetMs: x.budgetMs});
    }
  }
  return [...over.values()];
}

/** UTC stamp for a probe file name: 20261024T093000Z. */
const fileStamp = (d = new Date()) => d.toISOString().replace(/[-:]/g, '').replace(/\.\d+Z$/, 'Z');

const PROBE_FILE = /^\d{8}T\d{6}Z\.json$/;
// owner 24 Oct: "i dont want unnecessary things left around": newest --keep probe files (ops.conf PERF_PROBE_KEEP, 48 =
// one day) plus latest.json; scripts/cleanup-check.sh flags more, Daily-Cleanup.ps1 is the backstop
const PROBE_KEEP = Math.max(1, Number(arg('keep', 48)) || 48);

/** <out>/<stamp>.json and latest.json (whole file or none: written to a temp name, then renamed), then the folder
 * trimmed to the newest `keep` probe files. Returns the names removed. */
function writeProbeFiles(out, body, stamp = fileStamp(), keep = PROBE_KEEP) {
  fs.mkdirSync(out, {recursive: true});
  const text = JSON.stringify(body, null, 1);
  fs.writeFileSync(path.join(out, `${stamp}.json`), text);
  const tmp = path.join(out, 'latest.json.tmp');
  fs.writeFileSync(tmp, text);
  fs.renameSync(tmp, path.join(out, 'latest.json'));
  const files = fs.readdirSync(out).filter(n => PROBE_FILE.test(n)).sort();
  const gone = files.slice(0, Math.max(0, files.length - keep));
  for (const n of gone) fs.rmSync(path.join(out, n), {force: true});
  return gone;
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
  // T-1661: settled = no /api read in flight for 1 s (T-1515: event streams are named, not waited for)
  const quiet = trackQuiet(page, {quietMs: SETTLED_QUIET_MS, capMs: PROBE ? PROBE_CAP_MS : CAP_MS, counts: req => isApiRead(req.url(), BASE)});
  const timer = readTimer(page, BASE);
  const budget = pageBudget(p);
  r.settledBudgetMs = settledBudgetMs(budget);
  try {
    const resp = await page.goto(BASE + p, {waitUntil: 'domcontentloaded', timeout: 30000});
    if (!resp || resp.status() >= 400) r.fails.push(`HTTP ${resp ? resp.status() : 'no response'}`);
    const [content, settle] = await Promise.all([firstContentMs(page, t0), quiet.wait()]);
    r.firstContentMs = content;
    r.settledMs = settle.settledMs;
    r.streams = settle.streams;
    r.timedOut = settle.timedOut;
    // T-1661: a settled time over budget is a warning, listed (and printed) first
    if (r.settledBudgetMs != null && settle.settledMs > r.settledBudgetMs) r.warnings.unshift(`settled ${settle.settledMs} ms over budget ${r.settledBudgetMs} ms`);
    if (settle.timedOut) r.warnings.push(`data reads still running after ${settle.settledMs / 1000} s: ${settle.busy.join(' ')}`);
    if (content == null) r.warnings.push('no card or main content with text within 15 s');
    // T-1404: every budgeted figure of this page against its budget (over = a warning with both figures)
    const perf = await measurePerf(page, content);
    const report = budgetReport(perf, budget);
    r.perf = {budget: budget.name, ...perf, checks: report.checks};
    r.warnings.push(...report.warnings);
    const text = await page.locator('body').innerText();
    if (text.trim().length < 200) r.fails.push(`almost empty page (${text.trim().length} chars)`);
    if (!PROBE && STAMP && STAMP !== 'none' && p === '/home') {
      const problem = stampProblem(await page.request.get(`${BASE}/api/shell/machine`).then(x => x.json()).catch(() => null), STAMP);
      if (problem) r.fails.push(problem);
    }
  } catch (e) {
    r.fails.push(`load: ${String(e.message || e).split('\n')[0].slice(0, 200)}`);
  }
  r.ms = Date.now() - t0;
  await Promise.all(pending);
  // T-1661/T-1692: every data read against its budget; over it (or over 3x it) is a warning, never a failure
  const reads = readReport(await timer.done());
  r.reads = reads.rows;
  r.slow = [...r.warnings.filter(w => w.startsWith('settled ')), ...reads.fails, ...reads.warnings];
  r.warnings.push(...reads.fails, ...reads.warnings);
  if (PROBE) { r.failedRequests = countFailed(failedErrors); await page.close(); return r; }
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
  const waitS = PROBE ? 20 : 90;
  const ready = Date.now() + waitS * 1000;
  for (;;) {
    try { const r = await fetch(BASE + '/home', {signal: AbortSignal.timeout(5000)}); if (r.status < 500) break; } catch { /* not up yet */ }
    if (Date.now() > ready) {
      // T-1661: an app that does not answer is not a slow app: the probe file says so and the watchdog skips it
      if (PROBE) writeProbeFiles(OUT, {schema: 'mm.perf_probe.v1', base: BASE, at: new Date().toISOString(), error: `${BASE} did not answer within ${waitS} s`, results: [], over: []});
      console.log(`[FAIL] ${PROBE ? 'perf probe' : 'post-deploy smoke'} — ${BASE} did not answer within ${waitS} s`);
      return 1;
    }
    await new Promise(r => setTimeout(r, 2000));
  }
  const {chromium} = require('playwright');
  const browser = await chromium.launch();
  const results = [];
  for (const p of PAGES) results.push(await checkPage(browser, p, baseline));
  await browser.close();
  // T-1661/T-1692: the key API reads, timed directly (browser or not); slowness is a warning like a page's read
  const apiRows = await timeApiReads(BASE);
  if (PROBE) return reportProbe(results, apiRows);
  const api = apiReport(apiRows);
  results.push({page: 'API reads', fails: [], warnings: [...api.fails, ...api.warnings], slow: [...api.fails, ...api.warnings], ms: 0, apiReads: api.rows});
  const probe = await writeProbe(BASE);
  results.push({page: 'write probe', fails: probe.ok ? [] : [probe.reason], warnings: [], ms: 0, status: probe.status});
  fs.writeFileSync(path.join(OUT, 'result.json'), JSON.stringify({base: BASE, sha: SHA || null, at: new Date().toISOString(), baseline: baseline && baseline.sha, results}, null, 1));
  const failed = results.filter(r => r.fails.length);
  // T-1661: slowness first (settled over budget, reads over budget or over 3x it)
  for (const r of results) for (const line of r.slow || []) console.log(`slow ${r.page.padEnd(17)} ${line}`);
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

/** T-1661: the probe's file (local-data/perf-probe/<stamp>.json + latest.json) and its one-line summary. Exit 0. */
function reportProbe(results, apiRows = []) {
  const over = probeOver(results, apiRows);
  const body = {schema: 'mm.perf_probe.v1', base: BASE, at: new Date().toISOString(),
    // T-2102: the page's weights (transfer / JS / CSS / data KB), LCP, CLS and DOM size against its budget (perf.checks),
    // the largest files and layout shifts. The probe measured them and dropped them: every page read null in the file.
    results: results.map(r => ({page: r.page, ms: r.ms, firstContentMs: r.firstContentMs, settledMs: r.settledMs,
      settledBudgetMs: r.settledBudgetMs, timedOut: !!r.timedOut, streams: r.streams, reads: r.reads, perf: r.perf || null,
      fails: r.fails, warnings: r.warnings})),
    apiReads: apiRows, over};
  writeProbeFiles(OUT, body);
  for (const r of results) console.log(`probe ${r.page.padEnd(17)} settled ${r.settledMs ?? '-'} ms (budget ${r.settledBudgetMs ?? '-'}), ${(r.reads || []).length} reads`);
  for (const r of results.filter(x => x.perf)) {
    const p = r.perf;
    console.log(`weight ${r.page.padEnd(16)} [${p.budget}] transfer ${p.transferKB} KB, JS ${p.jsKB}, CSS ${p.cssKB}, data ${p.dataKB}, CLS ${p.cls ?? '-'}${p.checks.some(c => c.over) ? ` (over: ${p.checks.filter(c => c.over).map(c => c.metric).join(' ')})` : ''}`);
  }
  for (const o of over) console.log(`over  ${o.key}: ${o.ms} ms, budget ${o.budgetMs} ms`);
  for (const a of apiRows) console.log(`api   ${a.service} ${a.route}: ${a.status ?? a.error} in ${a.ms} ms (budget ${a.budgetMs})`);
  console.log(`[DONE] perf probe — ${results.length} pages, ${apiRows.length} API reads, ${over.length} over budget (${OUT})`);
  return 0;
}

/** T-1810: the web server's run-time build stamp (GET /api/shell/machine `build`, the container's MARKETMIND_BUILD_SHA)
 * against the deployed one: null when it matches, else the failure text. The page HTML no longer carries it. */
function stampProblem(machine, stamp) {
  const want = String(stamp || '').slice(0, 7), got = String((machine && machine.build) || '');
  return got.startsWith(want) ? null : `build stamp is ${got || 'missing'}, not ${want}`;
}

module.exports = {stampProblem, readName, readBudgetMs, settledBudgetMs, readTimer, readReport, probeOver, apiReadList, apiBudgetMs,
  timeApiReads, apiReport, fileStamp, writeProbeFiles,
  SETTLED_QUIET_MS, SETTLED_FALLBACK_MS, READ_FALLBACK_MS, SLOW_READ_FACTOR,
  pageBudget, budgetReport, mergeFrames, isApiRead, isHonestUnavailable, environmentOf, errorDetail, apiWatch, apiVerdicts, countFailed, readBaseline, compareFailed};

if (require.main === module) {
  main().then(code => process.exit(code), e => { console.log(`[FAIL] post-deploy smoke — ${e.message}`); process.exit(1); });
}
