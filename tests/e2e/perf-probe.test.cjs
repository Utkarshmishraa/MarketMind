// T-1661 part B: the live perf probe (post-deploy-smoke.cjs --probe) and the smoke's slow-read rule.
// Why: on 24 Oct the smoke measured first content only (Options frame 0.2 s while its data took 6 s), over-budget lines
// were warnings, and nothing measured the live app between deploys. Old behaviour these tests fail on: no settled time
// over data reads, no per-read figures, no probe files, and a read 3x over budget passed the deploy.
// Run in WSL: node --test tests/e2e/perf-probe.test.cjs   (node_modules: nm_for, or NODE_PATH from the gate)
const assert = require('node:assert/strict');
const test = require('node:test');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const http = require('node:http');
const {EventEmitter} = require('node:events');
const {execFile} = require('node:child_process');
const ROOT = path.join(__dirname, '..', '..');
const SMOKE = path.join(ROOT, 'scripts', 'post-deploy-smoke.cjs');
// T-2290: Playwright from the install matching mia/web/package-lock.json (scripts/nm-cache.sh nm_for), never a shared folder
const NODE_MODULES = process.env.NODE_PATH || require('node:child_process').execFileSync('bash',
  ['-c', '. "$0/scripts/nm-cache.sh" && nm_for "$0/mia/web"', ROOT], {encoding: 'utf8'}).trim();
const smoke = require(SMOKE);
const {trackQuiet} = require(path.join(ROOT, 'scripts', 'page-timing.cjs'));
const REAL = JSON.parse(fs.readFileSync(path.join(ROOT, 'mia', 'config', 'ui', 'perf-budget.json'), 'utf8'));

// --- settled time and read names without a browser --------------------------------------------------------------
const req = (url, type = 'fetch') => ({url: () => url, resourceType: () => type});

function fakeClock() {
  let t = 0;
  const timers = [];
  return {
    now: () => t,
    setTimer: (fn, ms) => { timers.push({at: t + ms, fn}); },
    run(until) {
      while (t <= until) {
        timers.sort((a, b) => a.at - b.at);
        const next = timers.shift();
        if (!next) return;
        t = Math.max(t, next.at);
        next.fn();
      }
    },
    at: ms => { t = ms; },
  };
}

test('settled = no app data read in flight for 1 s; a slow image or font never holds it, a slow read does', async () => {
  const base = 'http://127.0.0.1:4000';
  const page = new EventEmitter();
  const clock = fakeClock();
  const timing = trackQuiet(page, {quietMs: smoke.SETTLED_QUIET_MS, capMs: 20000, now: clock.now, setTimer: clock.setTimer,
    counts: r => smoke.isApiRead(r.url(), base)});
  const font = req(`${base}/_next/static/font.woff2`, 'font');
  const read = req(`${base}/mia-backend/orchestrator/api/orchestrator/atm-signals`);
  page.emit('request', font);
  page.emit('request', read);
  const done = timing.wait();
  clock.at(2500); page.emit('requestfinished', read);   // the font is still loading: it does not count
  clock.run(6000);
  assert.deepEqual(await done, {settledMs: 2500, timedOut: false, busy: [], streams: []});

  const page2 = new EventEmitter();
  const clock2 = fakeClock();
  const capped = trackQuiet(page2, {quietMs: 1000, capMs: 20000, now: clock2.now, setTimer: clock2.setTimer,
    counts: r => smoke.isApiRead(r.url(), base)});
  page2.emit('request', req(`${base}/api/market/indices`));
  const never = capped.wait();
  clock2.run(21000);
  const r = await never;
  assert.equal(r.timedOut, true);
  assert.equal(r.settledMs, 20000);
});

test('a read is named by its route (service prefix, ids dropped, ?view kept) and budgeted from the one config', () => {
  assert.equal(smoke.readName('http://x/mia-backend/orchestrator/api/orchestrator/atm-signals?limit=5'), 'atm-signals');
  assert.equal(smoke.readName('http://x/mia-backend/orchestrator/monitor?view=alerts'), 'monitor?view=alerts');
  assert.equal(smoke.readName('http://x/api/trades/123'), 'trades');
  assert.equal(smoke.readName('http://x/api/market/indices'), 'indices');
  const budget = {defaults: {}, reads: {default: 400, 'atm-signals': 900}};
  assert.equal(smoke.readBudgetMs('atm-signals', budget), 900);
  assert.equal(smoke.readBudgetMs('indices', budget), 400);
  assert.equal(smoke.readBudgetMs('indices', {defaults: {readMs: 250}}), 250);
  assert.equal(smoke.readBudgetMs('indices', {defaults: {}}), smoke.READ_FALLBACK_MS);
  assert.equal(smoke.READ_FALLBACK_MS, 500);                       // owner 24 Oct: 500 ms a read when not budgeted
  assert.equal(typeof smoke.readBudgetMs('indices', REAL), 'number');
  assert.equal(smoke.settledBudgetMs({settledMs: 1200}), 1200);
  assert.equal(smoke.settledBudgetMs({settledMs: null}), null);
  assert.equal(smoke.settledBudgetMs({}), smoke.SETTLED_FALLBACK_MS);
});

test('3x budget fails, over budget warns; honest closed-market 503s and failed requests are not counted', () => {
  const reads = [
    {name: 'atm-signals', path: '/a', status: 200, ms: 1600, bytes: 10, honest: false},
    {name: 'indices', path: '/b', status: 200, ms: 700, bytes: 10, honest: false},
    {name: 'candles', path: '/c', status: 503, ms: 9000, bytes: 10, honest: true},
    {name: 'broken', path: '/d', status: null, ms: 9000, bytes: null, honest: false},
  ];
  const rep = smoke.readReport(reads, {defaults: {}, reads: {default: 500}});
  assert.deepEqual(rep.fails, ['data read atm-signals took 1600 ms, over 3x its budget 500 ms (/a)']);
  assert.deepEqual(rep.warnings, ['data read indices 700 ms over budget 500 ms']);
  assert.equal(rep.rows.length, 4);
  const over = smoke.probeOver([
    {page: '/market-insight', settledMs: 6000, settledBudgetMs: 3000, reads: rep.rows},
    {page: '/dashboard', settledMs: 900, settledBudgetMs: 3000, reads: [{...reads[0], ms: 2000, budgetMs: 500}]},
  ]);
  assert.deepEqual(over.map(o => [o.key, o.ms]), [
    ['[perf] /market-insight settled', 6000], ['[perf] read atm-signals', 2000], ['[perf] read indices', 700]]);
});

test('the probe folder keeps the newest --keep probe files plus latest.json (owner: no piling up)', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'perf-keep-'));
  try {
    const old = ['20261025T000000Z.json', '20261025T003000Z.json', '20261025T010000Z.json'];
    for (const n of [...old, 'probe.log']) fs.writeFileSync(path.join(dir, n), '{}');
    const gone = smoke.writeProbeFiles(dir, {at: 'x'}, '20261025T013000Z', 2);
    assert.deepEqual(gone, old.slice(0, 2));
    assert.deepEqual(fs.readdirSync(dir).sort(), ['20261025T010000Z.json', '20261025T013000Z.json', 'latest.json', 'probe.log']);
  } finally {
    fs.rmSync(dir, {recursive: true, force: true});
  }
});

// --- the real script against a fake app ------------------------------------------------------------------------
const FILLER = 'Fixture page for the perf probe test. '.repeat(8);
// T-2102: a script file (the page's JS) and a block that lands above the content after it painted (a layout shift)
const page = reads => `<!doctype html><html><body><main><div id="late"></div><div data-card data-state="ok" data-testid="kpi-card"><h2>Card</h2><p id="t">loading</p></div>
<p>${FILLER}</p></main><script src="/static/app.js"></script><script>
Promise.all(${JSON.stringify(reads)}.map(u => fetch(u).then(r => r.text()))).then(() => { document.getElementById('t').textContent = 'data answered, fixture text long enough to count'; });
</script></body></html>`;

function fakeApp() {
  const calls = {posts: 0};
  const server = http.createServer((rq, res) => {
    const u = new URL(rq.url, 'http://x');
    if (rq.method === 'POST') {
      calls.posts += 1;
      res.writeHead(422, {'Content-Type': 'application/json'}); res.end('{"detail":[]}'); return;
    }
    if (u.pathname === '/dashboard') { res.writeHead(200, {'Content-Type': 'text/html'}); res.end(page(['/api/slow?ms=450', '/api/fast'])); return; }
    if (u.pathname === '/system') { res.writeHead(200, {'Content-Type': 'text/html'}); res.end(page(['/api/candles?ms=450', '/api/fast'])); return; }
    if (u.pathname === '/static/app.js') {
      res.writeHead(200, {'Content-Type': 'application/javascript'});
      res.end(`setTimeout(() => { const d = document.getElementById('late'); d.style.height = '300px'; }, 150); /* ${'x'.repeat(4000)} */`); return;
    }
    if (u.pathname === '/api/fast') { res.writeHead(200, {'Content-Type': 'application/json'}); res.end('{"ok":true}'); return; }
    if (u.pathname === '/api/slow') {
      setTimeout(() => { res.writeHead(200, {'Content-Type': 'application/json'}); res.end(JSON.stringify({rows: 'x'.repeat(2000)})); }, Number(u.searchParams.get('ms')));
      return;
    }
    if (u.pathname === '/api/candles') {
      setTimeout(() => { res.writeHead(503, {'Content-Type': 'application/json'}); res.end('{"detail":"Market session is not active"}'); }, Number(u.searchParams.get('ms')));
      return;
    }
    res.writeHead(404); res.end('not found');
  });
  return new Promise(resolve => server.listen(0, '127.0.0.1', () => resolve({server, base: `http://127.0.0.1:${server.address().port}`, calls})));
}

function run(args) {
  const env = {...process.env, NODE_PATH: NODE_MODULES};
  return new Promise(resolve => {
    execFile(process.execPath, [SMOKE, ...args], {env, timeout: 90000},
      (err, stdout, stderr) => resolve({code: err ? err.code : 0, stdout: stdout + stderr}));
  });
}

async function withApp(fn, extra = {}) {
  const app = await fakeApp();
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'perf-probe-'));
  // a fixture budget: reads 100 ms (3x = 300 ms), settled 300 ms; /api/fast has its own generous budget
  const budgetFile = path.join(dir, 'budget.json');
  fs.writeFileSync(budgetFile, JSON.stringify({...REAL, defaults: {...REAL.defaults, settledMs: 300}, pages: {},
    reads: {default: 100, fast: 5000}, apiReads: [], ...extra}));
  try {
    return await fn(app, dir, budgetFile);
  } finally {
    app.server.close();
    fs.rmSync(dir, {recursive: true, force: true});
  }
}

test('probe: every page settled time and every read recorded in <stamp>.json + latest.json; read-only, exit 0', async () => {
  await withApp(async (app, dir, budgetFile) => {
    const out = path.join(dir, 'perf-probe');
    const r = await run(['--probe', '--base', app.base, '--pages', '/dashboard', '--out', out, '--budget', budgetFile]);
    assert.equal(r.code, 0, r.stdout);
    const files = fs.readdirSync(out).sort();
    assert.equal(files.length, 2, files.join(' '));
    assert.match(files[0], /^\d{8}T\d{6}Z\.json$/);
    assert.equal(files[1], 'latest.json');
    const body = JSON.parse(fs.readFileSync(path.join(out, 'latest.json'), 'utf8'));
    assert.equal(body.schema, 'mm.perf_probe.v1');
    assert.deepEqual(body, JSON.parse(fs.readFileSync(path.join(out, files[0]), 'utf8')));
    const dash = body.results[0];
    assert.ok(dash.settledMs >= 450, `settled ${dash.settledMs}`);   // waited for the slow read, not first content
    assert.equal(dash.settledBudgetMs, 300);
    const slow = dash.reads.find(x => x.name === 'slow');
    assert.ok(slow.ms >= 440, JSON.stringify(slow));
    assert.equal(slow.status, 200);
    assert.ok(slow.bytes > 2000, JSON.stringify(slow));
    assert.equal(slow.budgetMs, 100);
    assert.deepEqual(body.over.map(o => o.key).sort(), ['[perf] /dashboard settled', '[perf] read slow']);
    // T-2102 (old behaviour: the probe measured the page weights and dropped them, so every page read null in the file):
    // the weights against the page's budget, the largest files and the layout shifts with the element that moved
    const perf = dash.perf;
    assert.ok(perf, 'perf recorded');
    assert.equal(perf.budget, 'defaults');
    for (const k of ['transferKB', 'jsKB', 'cssKB', 'dataKB', 'domNodes']) assert.equal(typeof perf[k], 'number', k);
    assert.ok(perf.jsKB >= 4, `js ${perf.jsKB}`);
    assert.ok(perf.dataKB >= 1, `data ${perf.dataKB}`);
    assert.ok(perf.checks.some(c => c.metric === 'jsKB'), JSON.stringify(perf.checks));
    assert.ok(perf.largest.some(f => f.path === '/static/app.js' && f.kind === 'js' && f.KB >= 4), JSON.stringify(perf.largest));
    assert.ok(perf.cls > 0, `cls ${perf.cls}`);
    assert.ok(perf.shifts.length >= 1 && perf.shifts[0].value > 0 && perf.shifts[0].nodes.length >= 1, JSON.stringify(perf.shifts));
    assert.equal(app.calls.posts, 0);                                 // no write probe in probe mode
    assert.match(r.stdout, /\[DONE] perf probe — 1 pages, 0 API reads, 2 over budget/);
  });
});

test('smoke: a read slower than 3x its budget warns and never fails the deploy (T-1692); slowness prints first', async () => {
  await withApp(async (app, dir, budgetFile) => {
    const out = path.join(dir, 'smoke');
    const r = await run(['--base', app.base, '--pages', '/dashboard', '--stamp', 'none', '--out', out, '--budget', budgetFile]);
    assert.equal(r.code, 0, r.stdout);
    const result = JSON.parse(fs.readFileSync(path.join(out, 'result.json'), 'utf8')).results.find(x => x.page === '/dashboard');
    assert.deepEqual(result.fails, []);
    assert.ok(result.warnings.some(f => /^data read slow took \d+ ms, over 3x its budget 100 ms \(\/api\/slow\?ms=450\)$/.test(f)), result.warnings.join('\n'));
    assert.match(result.warnings[0], /^settled \d+ ms over budget 300 ms$/);   // a warning, listed first
    assert.deepEqual(fs.readdirSync(out).filter(f => f.endsWith('.png')), []);   // no screenshots (owner 24 Oct)
    const lines = r.stdout.split('\n');
    const firstSlow = lines.findIndex(l => l.startsWith('slow /dashboard'));
    const pageLine = lines.findIndex(l => l.startsWith('ok   /dashboard'));
    assert.ok(firstSlow >= 0 && firstSlow < pageLine, r.stdout);
    assert.match(lines[firstSlow], /settled \d+ ms over budget 300 ms/);
  });
});

test('smoke: a slow closed-market 503 is excepted; settled over budget alone stays a warning', async () => {
  await withApp(async (app, dir, budgetFile) => {
    const out = path.join(dir, 'smoke');
    const r = await run(['--base', app.base, '--pages', '/system', '--stamp', 'none', '--out', out, '--budget', budgetFile]);
    assert.equal(r.code, 0, r.stdout);
    const result = JSON.parse(fs.readFileSync(path.join(out, 'result.json'), 'utf8')).results.find(x => x.page === '/system');
    assert.deepEqual(result.fails, []);
    const candles = result.reads.find(x => x.name === 'candles');
    assert.equal(candles.status, 503);
    assert.equal(candles.honest, true);
    assert.ok(result.warnings.some(w => /^settled \d+ ms over budget 300 ms$/.test(w)), result.warnings.join('\n'));
  });
});

// --- T-1661 (owner 24 Oct: "similar check for our api response time"): key API reads timed directly ---------------
const SLOW_API = {apiReads: [
  {service: 'decisions', route: '/api/slow', path: '/api/slow?ms=450'},
  {service: 'market-data', route: '/api/candles', path: '/api/candles?ms=450'},
  {service: 'server', route: '/api/fast', path: '/api/fast', budgetMs: 5000},
], apiP95Ms: {decisions: 100, 'market-data': 100}};

test('API reads: budget = budgetMs, else apiP95Ms[service], else the read budget; the config lists GET paths', () => {
  assert.equal(smoke.apiBudgetMs({service: 'server', route: '/x', path: '/x', budgetMs: 70}, REAL), 70);
  assert.equal(smoke.apiBudgetMs({service: 'decisions', route: '/x', path: '/x'}, REAL), REAL.apiP95Ms.decisions);
  assert.equal(smoke.apiBudgetMs({service: 'other', route: '/x', path: '/api/x'}, {defaults: {}}), smoke.READ_FALLBACK_MS);
  const listed = smoke.apiReadList(REAL);
  assert.ok(listed.length >= 3, 'perf-budget.json apiReads lists the key API reads');
  for (const e of listed) assert.match(e.path, /^\/(api|mia-backend)\//, JSON.stringify(e));
});

test('probe: the key API reads are timed directly (no browser needed) and named "[perf] api <service> <route>"', async () => {
  await withApp(async (app, dir, budgetFile) => {
    const out = path.join(dir, 'perf-probe');
    const r = await run(['--probe', '--base', app.base, '--pages', '/dashboard', '--out', out, '--budget', budgetFile]);
    assert.equal(r.code, 0, r.stdout);
    const body = JSON.parse(fs.readFileSync(path.join(out, 'latest.json'), 'utf8'));
    assert.deepEqual(body.apiReads.map(a => [a.key, a.status]), [
      ['[perf] api decisions /api/slow', 200], ['[perf] api market-data /api/candles', 503], ['[perf] api server /api/fast', 200]]);
    assert.ok(body.apiReads[0].ms >= 440, JSON.stringify(body.apiReads[0]));
    assert.equal(body.apiReads[1].honest, true);
    const keys = body.over.map(o => o.key);
    assert.ok(keys.includes('[perf] api decisions /api/slow'), keys.join(' '));
    assert.ok(!keys.includes('[perf] api market-data /api/candles'), keys.join(' '));   // closed-market 503 excepted
    assert.ok(!keys.includes('[perf] api server /api/fast'), keys.join(' '));
  }, SLOW_API);
});

test('smoke: an API read slower than 3x its budget warns and never fails the deploy (T-1692)', async () => {
  await withApp(async (app, dir, budgetFile) => {
    const out = path.join(dir, 'smoke');
    const r = await run(['--base', app.base, '--pages', '/system', '--stamp', 'none', '--out', out, '--budget', budgetFile]);
    assert.equal(r.code, 0, r.stdout);
    const api = JSON.parse(fs.readFileSync(path.join(out, 'result.json'), 'utf8')).results.find(x => x.page === 'API reads');
    assert.deepEqual(api.fails, []);
    assert.deepEqual(api.warnings.filter(f => / over 3x /.test(f)).map(f => f.replace(/\d+ ms,/, 'N ms,')),
      ['API read decisions /api/slow took N ms, over 3x its budget 100 ms (/api/slow?ms=450)']);
    assert.match(r.stdout, /slow API reads\s+API read decisions \/api\/slow took/);
  }, SLOW_API);
});
