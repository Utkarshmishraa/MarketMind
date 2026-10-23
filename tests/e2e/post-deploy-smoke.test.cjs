// T-1539: the post-deploy smoke fails a page whose API read keeps answering 5xx, and compares the browser's failed
// requests with the last good run. Old smoke: 5xx and net::ERR_FAILED were console warnings only, so a deploy with a
// broken API passed (a mocked /monitor?view=alerts answering 503 every time gave [PASS]).
// The end-to-end cases run the real smoke script (Playwright) against a fake app on a local port. Run in WSL:
//   NODE_PATH=/opt/marketmind/mia/web/node_modules node --test tests/e2e/post-deploy-smoke*.test.cjs
const assert = require('node:assert/strict');
const test = require('node:test');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const http = require('node:http');
const {execFile} = require('node:child_process');
const ROOT = path.join(__dirname, '..', '..');
const SMOKE = path.join(ROOT, 'scripts', 'post-deploy-smoke.cjs');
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

function runSmoke(base, out, extra = []) {
  const env = {...process.env, NODE_PATH: process.env.NODE_PATH || '/opt/marketmind/mia/web/node_modules'};
  return new Promise(resolve => {
    execFile(process.execPath, [SMOKE, '--base', base, '--pages', '/dashboard', '--stamp', 'none', '--out', out, ...extra], {env, timeout: 90000},
      (err, stdout, stderr) => resolve({code: err ? err.code : 0, stdout: stdout + stderr}));
  });
}

async function smokeAgainst(monitor, extra) {
  const app = await fakeApp(monitor);
  const out = fs.mkdtempSync(path.join(os.tmpdir(), 'smoke-run-'));
  try {
    const run = await runSmoke(app.base, out, extra);
    const result = JSON.parse(fs.readFileSync(path.join(out, 'result.json'), 'utf8'));
    return {...run, page: result.results.find(r => r.page === '/dashboard'), monitorCalls: app.calls()};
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
