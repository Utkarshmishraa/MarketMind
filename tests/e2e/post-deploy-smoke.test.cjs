// T-1539: the post-deploy smoke fails a page whose API read keeps answering 5xx, and compares the browser's failed
// requests with the last good run. Old smoke: 5xx and net::ERR_FAILED were console warnings only, so a deploy with a
// broken API passed (a mocked /monitor?view=alerts answering 503 every time gave [PASS]).
// The end-to-end cases run the real smoke script (Playwright) against a fake app on a local port. Run in WSL:
//   node --test tests/e2e/post-deploy-smoke*.test.cjs   (node_modules: nm_for, or NODE_PATH from the gate)
const assert = require('node:assert/strict');
const test = require('node:test');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const http = require('node:http');
const {execFile} = require('node:child_process');
const ROOT = path.join(__dirname, '..', '..');
const SMOKE = path.join(ROOT, 'scripts', 'post-deploy-smoke.cjs');
// T-2290: Playwright from the install matching core/web/package-lock.json (scripts/nm-cache.sh nm_for), never a shared folder
const NODE_MODULES = process.env.NODE_PATH || require('node:child_process').execFileSync('bash',
  ['-c', '. "$0/scripts/nm-cache.sh" && nm_for "$0/core/web"', ROOT], {encoding: 'utf8'}).trim();
const smoke = require(SMOKE);

// --- the page check without a browser --------------------------------------------------------------------------
test('only same-origin /api and /mia-backend reads are API reads', () => {
  const base = 'http://127.0.0.1:4000';
  assert.equal(smoke.isApiRead('http://127.0.0.1:4000/mia-backend/orchestrator/monitor?view=alerts', base), true);
  assert.equal(smoke.isApiRead('http://127.0.0.1:4000/api/market/indices', base), true);
  assert.equal(smoke.isApiRead('http://127.0.0.1:4000/_next/static/chunk.js', base), false);
  assert.equal(smoke.isApiRead('http://example.com/api/x', base), false);
});

const watchOf = rows => { const w = smoke.apiWatch(); for (const [url, status, detail] of rows) w.record(url, status, detail); return w; };
const MON = 'http://127.0.0.1:4000/mia-backend/orchestrator/monitor?view=alerts';

test('a 5xx read that answers 5xx again on its one retry fails; a 503 then 200 passes', async () => {
  const twice = await smoke.apiVerdicts(watchOf([[MON, 503, 'Service Unavailable']]), async () => ({status: 503, detail: 'Service Unavailable'}));
  assert.equal(twice.fails.length, 1);
  assert.match(twice.fails[0], /\/mia-backend\/orchestrator\/monitor\?view=alerts still answers 503 after one retry/);
  assert.deepEqual(twice.api, [{url: MON, answers: [503], retry: 503}]);

  const blip = await smoke.apiVerdicts(watchOf([[MON, 503, '']]), async () => ({status: 200, detail: ''}));
  assert.deepEqual(blip.fails, []);
  assert.match(blip.warnings[0], /answered 503, retry 200/);

  let retried = 0;   // the page's own next poll already recovered: no retry needed, nothing to fail
  const recovered = await smoke.apiVerdicts(watchOf([[MON, 502, ''], [MON, 200, '']]), async () => { retried += 1; return {status: 502}; });
  assert.deepEqual([recovered.fails, recovered.warnings, retried], [[], [], 0]);

  const unreachable = await smoke.apiVerdicts(watchOf([[MON, 500, '']]), async () => { throw new Error('socket hang up'); });
  assert.match(unreachable.fails[0], /still answers nothing after one retry \(socket hang up\)/);
});

test('a closed-session or Kite-off 503 is an honest state (warning); other 503s and every 500/502/504 fail', async () => {
  for (const detail of ['Market session is not active', 'No closed candles returned — check Kite token and market hours', 'Saved broker session is unavailable']) {
    const v = await smoke.apiVerdicts(watchOf([[MON, 503, detail]]), async () => ({status: 503, detail}));
    assert.deepEqual(v.fails, [], detail);
    assert.match(v.warnings[0], /503 by design/);
  }
  const v500 = await smoke.apiVerdicts(watchOf([[MON, 500, 'Kite']]), async () => ({status: 500, detail: 'Kite'}));
  assert.equal(v500.fails.length, 1);   // only a 503 can be the honest closed state
  assert.equal(smoke.errorDetail('{"detail":"Market session is not active"}'), 'Market session is not active');
  assert.equal(smoke.errorDetail('<html>Bad gateway</html>'), '<html>Bad gateway</html>');
});

// T-1699 (24 Oct 12:12, smoke 20261024T064155Z-b272814d): `mm dev up` served the local copy and reported FAILED on
// these two answers, which a stack without a Kite login gives by design. Old rule: both failed everywhere.
const DEV_INDEX = 'Index catalogue unavailable; check broker connection';
const DEV_WATCH = 'Insight instrument catalogue unavailable (503)';

test('the environment of a base URL comes from its loopback port (environments.json)', () => {
  assert.equal(smoke.environmentOf('http://127.0.0.1:3000').name, 'marketmind-dev');   // how Run-Docker smokes the dev stack
  assert.equal(smoke.environmentOf('http://localhost:3000').kite_login, false);
  assert.equal(smoke.environmentOf('http://127.0.0.1:4000').name, 'marketmind-prod');
  assert.equal(smoke.environmentOf('http://127.0.0.1:59999'), null);
  assert.equal(smoke.environmentOf('http://example.com:3000'), null);
});

test('without a Kite login the catalogue 503s are honest; with one (production) they still fail', async () => {
  for (const detail of [DEV_INDEX, DEV_WATCH]) {
    assert.equal(smoke.isHonestUnavailable(503, detail, false), true, detail);
    assert.equal(smoke.isHonestUnavailable(503, detail, true), false, detail);
    assert.equal(smoke.isHonestUnavailable(500, detail, false), false, detail);   // only a 503 is a state
  }
  assert.equal(smoke.isHonestUnavailable(503, 'Service Unavailable', false), false);   // a broken dev service still fails
  assert.equal(smoke.isHonestUnavailable(503, 'Market session is not active', true), true);
});

test('failed requests are counted per error and compared with the last good run', () => {
  const failed = smoke.countFailed(['net::ERR_FAILED', 'net::ERR_FAILED', 'net::ERR_ABORTED']);
  assert.deepEqual(failed, {total: 3, byError: {'net::ERR_FAILED': 2, 'net::ERR_ABORTED': 1}});
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'smoke-baseline-'));
  const file = path.join(dir, 'result.json');
  fs.writeFileSync(file, JSON.stringify({sha: 'aaaa1111', results: [{page: '/dashboard', failedRequests: {total: 1}}, {page: 'write probe'}]}));
  const baseline = smoke.readBaseline(file);
  assert.deepEqual(baseline, {sha: 'aaaa1111', pages: {'/dashboard': 1}});
  assert.equal(smoke.compareFailed('/dashboard', failed, baseline), '3 failed request(s), last good run aaaa1111 had 1');
  assert.equal(smoke.compareFailed('/dashboard', {total: 1}, baseline), null);
  assert.equal(smoke.compareFailed('/news', failed, baseline), null);       // no figure for that page last time
  assert.equal(smoke.readBaseline(path.join(dir, 'missing.json')), null);
  fs.rmSync(dir, {recursive: true, force: true});
});

// --- the real smoke script against a fake app ------------------------------------------------------------------
const PAGE = `<!doctype html><html><body><main><div data-card data-state="ok"><h2>Alerts</h2><p id="alerts">loading</p></div>
<p>${'Fixture page for the post-deploy smoke test. '.repeat(8)}</p></main>
<script>
fetch('/mia-backend/orchestrator/monitor?view=alerts').then(r => r.text()).then(t => { document.getElementById('alerts').textContent = 'alerts answered: ' + t + ' fixture text long enough'; });
fetch('/api/broken').catch(() => {});
</script></body></html>`;

/** A fake app: /dashboard, /mia-backend/orchestrator/monitor?view=alerts answering `monitor` in turn (last one repeats),
 * /api/broken dropping the connection, and the write probe's 422. */
function fakeApp(monitor) {
  let n = 0;
  const server = http.createServer((req, res) => {
    if (req.method === 'POST' && req.url === '/mia-backend/orchestrator/api/orchestrator/alerts/ack') {
      res.writeHead(422, {'Content-Type': 'application/json'}); res.end('{"detail":[]}'); return;
    }
    if (req.url === '/dashboard') { res.writeHead(200, {'Content-Type': 'text/html'}); res.end(PAGE); return; }
    if (req.url === '/system') { res.writeHead(200, {'Content-Type': 'text/html'}); res.end(PAGE.replace('<main>', `<main>${'<span></span>'.repeat(2000)}`)); return; }
    if (req.url === '/mia-backend/orchestrator/monitor?view=alerts') {
      const [status, body] = monitor[Math.min(n, monitor.length - 1)];
      n += 1;
      res.writeHead(status, {'Content-Type': 'application/json'}); res.end(body); return;
    }
    if (req.url === '/api/broken') { req.socket.destroy(); return; }
    res.writeHead(404); res.end('not found');
  });
  return new Promise(resolve => server.listen(0, '127.0.0.1', () => resolve({server, base: `http://127.0.0.1:${server.address().port}`, calls: () => n})));
}

function runSmoke(base, out, extra = [], pages = '/dashboard') {
  const env = {...process.env, NODE_PATH: NODE_MODULES};
  return new Promise(resolve => {
    execFile(process.execPath, [SMOKE, '--base', base, '--pages', pages, '--stamp', 'none', '--out', out, ...extra], {env, timeout: 90000},
      (err, stdout, stderr) => resolve({code: err ? err.code : 0, stdout: stdout + stderr}));
  });
}

async function smokeAgainst(monitor, extra, pages = '/dashboard') {
  const app = await fakeApp(monitor);
  const out = fs.mkdtempSync(path.join(os.tmpdir(), 'smoke-run-'));
  try {
    const run = await runSmoke(app.base, out, extra, pages);
    const result = JSON.parse(fs.readFileSync(path.join(out, 'result.json'), 'utf8'));
    return {...run, page: result.results.find(r => r.page === pages), monitorCalls: app.calls()};
  } finally {
    app.server.close();
    fs.rmSync(out, {recursive: true, force: true});
  }
}

const UNAVAILABLE = [503, '{"detail":"Service Unavailable"}'];
const OK = [200, '{"alerts":[]}'];

test('smoke: /monitor?view=alerts answering 503 twice (page read + retry) FAILS the smoke', async () => {
  const run = await smokeAgainst([UNAVAILABLE]);
  assert.equal(run.code, 1, run.stdout);
  assert.match(run.stdout, /\[FAIL\] post-deploy smoke/);
  assert.ok(run.page.fails.some(f => /monitor\?view=alerts still answers 503 after one retry \(Service Unavailable\)/.test(f)), run.page.fails.join('\n'));
  assert.equal(run.monitorCalls, 2);   // the page's read and exactly one retry
});

test('smoke: a single 503 then 200 passes, and the dropped request is counted and compared with the last good run', async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'smoke-good-'));
  const good = path.join(dir, 'result.json');
  fs.writeFileSync(good, JSON.stringify({sha: 'aaaa1111', results: [{page: '/dashboard', failedRequests: {total: 0, byError: {}}}]}));
  try {
    const run = await smokeAgainst([UNAVAILABLE, OK], ['--baseline', good]);
    assert.equal(run.code, 0, run.stdout);
    assert.deepEqual(run.page.fails, []);
    assert.ok(run.page.warnings.some(w => /answered 503, retry 200/.test(w)), run.page.warnings.join('\n'));
    assert.equal(run.page.failedRequests.total, 1, JSON.stringify(run.page.failedRequests));
    assert.ok(run.page.warnings.includes('1 failed request(s), last good run aaaa1111 had 0'), run.page.warnings.join('\n'));
  } finally {
    fs.rmSync(dir, {recursive: true, force: true});
  }
});

test('smoke: a closed-market 503 stays a warning (off-market deploys are not rolled back for it)', async () => {
  const run = await smokeAgainst([[503, '{"detail":"Market session is not active"}']]);
  assert.equal(run.code, 0, run.stdout);
  assert.ok(run.page.warnings.some(w => /503 by design \(Market session is not active\)/.test(w)), run.page.warnings.join('\n'));
});

test('smoke: the dev stack (no Kite login) passes on the index-catalogue 503; production fails on it', async () => {
  const answer = [[503, JSON.stringify({detail: DEV_INDEX})]];
  const dev = await smokeAgainst(answer, ['--env', 'dev']);
  assert.equal(dev.code, 0, dev.stdout);
  assert.ok(dev.page.warnings.some(w => w.includes(`503 by design (${DEV_INDEX})`)), dev.page.warnings.join('\n'));
  const prod = await smokeAgainst(answer, ['--env', 'prod']);
  assert.equal(prod.code, 1, prod.stdout);
  assert.ok(prod.page.fails.some(f => f.includes(`still answers 503 after one retry (${DEV_INDEX})`)), prod.page.fails.join('\n'));
});

// --- T-1404: the per-page performance probe against the budget config -------------------------------------------
// Old smoke: only first content was compared, with the DEFAULT budget for every page; nothing else was measured.
const BUDGET = JSON.parse(fs.readFileSync(path.join(ROOT, 'core', 'config', 'ui', 'perf-budget.json'), 'utf8'));

test('each page is held to its own budget from the one config (defaults overridden; null = not budgeted)', () => {
  const desk = smoke.pageBudget('/orchestrator');
  assert.equal(desk.name, 'desk');
  assert.equal(desk.transferKB, BUDGET.pages.desk.transferKB);
  assert.equal(desk.jsKB, BUDGET.pages.desk.jsKB);   // T-2102: the Desk's JS and data are budgeted (were null)
  assert.equal(typeof desk.jsKB, 'number');
  assert.equal(desk.dataKB, BUDGET.pages.desk.dataKB);
  assert.equal(desk.cssKB, BUDGET.defaults.cssKB);
  assert.equal(desk.kpiReadyMs, BUDGET.defaults.kpiReadyMs);
  assert.equal(smoke.pageBudget('/dashboard').name, 'dashboard');
  assert.deepEqual({...smoke.pageBudget('/portfolio'), name: undefined}, {...BUDGET.defaults, name: undefined});
  assert.equal(smoke.pageBudget('/portfolio').name, 'defaults');
});

test('the report names every figure over its budget with both numbers and skips unbudgeted or unmeasured ones', () => {
  const perf = {firstContentMs: 2609, lcpMs: 900, cls: 0.2, transferKB: 700, jsKB: 500, cssKB: null, dataKB: 10, domNodes: 100};
  const desk = smoke.pageBudget('/orchestrator');
  const {checks, warnings} = smoke.budgetReport(perf, {...desk, domNodes: null});
  assert.deepEqual(warnings, [
    `first content 2609 ms over budget ${BUDGET.defaults.kpiReadyMs} ms`,
    `CLS 0.2 over budget ${BUDGET.defaults.cls}`,
    `transfer 700 KB over budget ${BUDGET.pages.desk.transferKB} KB`,
    `JS 500 KB over budget ${BUDGET.pages.desk.jsKB} KB`,   // T-2102: was skipped (the Desk's JS was null)
  ]);
  assert.equal(checks.find(c => c.metric === 'domNodes'), undefined);   // a figure not budgeted is skipped
  assert.equal(checks.find(c => c.metric === 'cssKB'), undefined);  // not measured
  assert.deepEqual(checks.find(c => c.metric === 'lcpMs'), {metric: 'lcpMs', value: 900, budget: BUDGET.defaults.lcpMs, over: false});
});

test('a page with a frame: bytes, shift and DOM nodes add up; load time and LCP come from the top frame', () => {
  const top = {loadMs: 400, lcpMs: 500, cls: 0.01, transferB: 2048, jsB: 1024, cssB: 0, dataB: 512, domNodes: 100,
    largest: [{path: '/a.js', kind: 'js', B: 1024}], shifts: [{value: 0.01, atMs: 40, nodes: ['div']}]};
  const frame = {loadMs: 900, lcpMs: 950, cls: 0.02, transferB: 1024, jsB: 1024, cssB: 1024, dataB: 512, domNodes: 50,
    largest: [{path: '/b.css', kind: 'css', B: 1536}], shifts: [{value: 0.02, atMs: 90, nodes: ['section']}]};
  assert.deepEqual(smoke.mergeFrames([top, frame], 300),
    {firstContentMs: 300, loadMs: 400, lcpMs: 500, cls: 0.03, transferKB: 3, jsKB: 2, cssKB: 1, dataKB: 1, domNodes: 150,
      // T-2102: the largest files and shifts over every frame, largest first (the frame index names where it moved)
      largest: [{path: '/b.css', kind: 'css', KB: 1.5}, {path: '/a.js', kind: 'js', KB: 1}],
      shifts: [{value: 0.02, atMs: 90, nodes: ['section'], frame: 1}, {value: 0.01, atMs: 40, nodes: ['div'], frame: 0}]});
});

test('smoke: every page records its read-only speed figures against its budget, over budget = a warning', async () => {
  const run = await smokeAgainst([OK], [], '/system');
  assert.equal(run.code, 0, run.stdout);                               // a budget is reported, it never fails the deploy
  const perf = run.page.perf;
  assert.equal(perf.budget, 'system');
  for (const k of ['firstContentMs', 'loadMs', 'transferKB', 'domNodes']) assert.equal(typeof perf[k], 'number', k);
  assert.ok(perf.domNodes > BUDGET.defaults.domNodes, String(perf.domNodes));
  assert.ok(perf.checks.some(c => c.metric === 'domNodes' && c.over), JSON.stringify(perf.checks));
  assert.ok(run.page.warnings.some(w => w.startsWith('DOM nodes ') && w.endsWith(`over budget ${BUDGET.defaults.domNodes}`)), run.page.warnings.join('\n'));
  assert.match(run.stdout, new RegExp(`perf /system\\s+\\[system\\] .*!domNodes \\d+/${BUDGET.defaults.domNodes}`));
});
