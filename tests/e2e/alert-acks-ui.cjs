// T-283 browser test of server-side alert ack / snooze and the calendar-driven session badge against SIMULATED fixtures
// (no Kite, no orders). Serves the real dashboard files plus a tiny in-memory ack API; ideas-view.js's alert rows are
// reproduced as DOM (same classes) because the feed needs a live monitor. Run (WSL): node tests/e2e/alert-acks-ui.cjs
//   env: PLAYWRIGHT_MODULE (default: the deployed client's @playwright/test). Exit 0 when every assertion passes.
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const DASH = path.resolve(__dirname, '../../mia/orchestrator/dashboard');
const LIB = path.resolve(__dirname, '../../mia/orchestrator/dashboard/vendor/lightweight-charts.js');
const PW = process.env.PLAYWRIGHT_MODULE || '/opt/marketmind/mia/athena/app/client/node_modules/@playwright/test';
const sleep = ms => new Promise(r => setTimeout(r, ms));
const CTL = {mode: 'PRE_OPEN', opens: 1380};
const store = new Map();       // key -> state
const posts = [];
const json = (res, body, status = 200) => { res.writeHead(status, {'content-type': 'application/json'}); res.end(JSON.stringify(body)); };
const server = http.createServer((req, res) => {
  const u = new URL(req.url, 'http://x'), p = u.pathname;
  if (p === '/__ctl') { for (const [k, v] of u.searchParams) CTL[k] = /^\d+$/.test(v) ? Number(v) : v; return json(res, CTL); }
  if (p === '/') { res.writeHead(200, {'content-type': 'text/html'}); return res.end(fs.readFileSync(path.join(DASH, 'index.html'))); }
  if (p === '/chart-library.js') { res.writeHead(200, {'content-type': 'text/javascript'}); return res.end(fs.readFileSync(LIB)); }
  const m = /^\/([a-z-]+\.(js|css))$/.exec(p);
  if (m && fs.existsSync(path.join(DASH, m[1]))) { res.writeHead(200, {'content-type': m[2] === 'js' ? 'text/javascript' : 'text/css'}); return res.end(fs.readFileSync(path.join(DASH, m[1]))); }
  if (p === '/api/orchestrator/session/mode') return json(res, {mode: CTL.mode, session: 'ACTIVE', calendar_verified: true, opens_in_seconds: CTL.mode === 'PRE_OPEN' ? CTL.opens : null, closes_in_seconds: CTL.mode === 'CLOSING' ? 480 : null});
  if (p === '/api/orchestrator/alerts/acks') return json(res, {as_of: new Date().toISOString(), snooze_minutes: [5, 15], acks: [...store.values()]});
  if (p === '/api/orchestrator/alerts/ack' || p === '/api/orchestrator/alerts/snooze') {
    let body = '';
    req.on('data', c => { body += c; });
    req.on('end', () => {
      const b = JSON.parse(body); posts.push({path: p, ...b});
      if (p.endsWith('/snooze') && (b.tier === 'critical' || b.kind === 'STOP_HIT')) return json(res, {detail: 'critical'}, 409);
      const cur = store.get(b.key) || {key: b.key, symbol: b.symbol, kind: b.kind, acked: false, snoozed: false, snooze_until: null};
      if (p.endsWith('/ack')) cur.acked = true; else { cur.snoozed = true; cur.snooze_until = new Date(Date.now() + b.minutes * 60000).toISOString(); }
      store.set(b.key, cur); json(res, {ok: true});
    });
    return;
  }
  json(res, {detail: 'fixture: not found', items: []}, 404);
});
const SEED = () => {
  const feed = document.querySelector('.alerts-feed');
  feed.querySelectorAll('.alert-row').forEach(n => n.remove());
  const add = (tier, time, type, name) => {
    const row = document.createElement('div'); row.className = 'alert-row tier-' + tier;
    for (const [c, t] of [['alert-time', time], ['alert-tier', tier.toUpperCase()], ['alert-type', type], ['alert-name', name]]) { const s = document.createElement('span'); s.className = c; s.textContent = t; row.appendChild(s); }
    const b = document.createElement('button'); b.className = 'alert-ack'; b.type = 'button'; b.textContent = 'Ack'; row.appendChild(b); feed.appendChild(row);
  };
  add('critical', '10:02', 'Stop Hit', 'NIFTY 24500 CE'); add('action', '10:05', 'Target Hit', 'NIFTY 24600 CE');
};
(async () => {
  const {chromium} = require(PW);
  await new Promise(r => server.listen(0, '127.0.0.1', r));
  const URL0 = `http://127.0.0.1:${server.address().port}/`;
  const browser = await chromium.launch({headless: true});
  const errors = [], external = [];
  try {
    for (const vp of [{width: 1366, height: 768}, {width: 390, height: 844}]) {
      store.clear(); posts.length = 0; CTL.mode = 'PRE_OPEN';
      const page = await (await browser.newContext({viewport: vp})).newPage();
      page.on('pageerror', e => errors.push(String(e)));
      page.on('request', r => { if (new URL(r.url()).origin !== new URL(URL0).origin) external.push(r.url()); });
      await page.goto(URL0 + '?desk=v1', {waitUntil: 'domcontentloaded'});
      await page.waitForSelector('#session-mode');
      await page.waitForFunction(() => /PRE-OPEN · opens in 23m/.test(document.getElementById('session-mode').textContent));
      assert.equal(await page.getAttribute('#session-mode', 'data-mode'), 'PRE_OPEN');
      await page.evaluate(SEED); await sleep(2300);
      assert.equal(await page.locator('.alerts-feed .tier-critical .alert-snooze').count(), 0, 'no snooze on a CRITICAL alert');
      assert.equal(await page.locator('.alerts-feed .tier-action .alert-snooze').count(), 2, 'snooze 5m/15m on an ACTION alert');
      await page.locator('.tier-critical .alert-ack').dispatchEvent('click'); await sleep(400);
      assert.ok(posts.some(p => p.path.endsWith('/ack') && p.kind === 'STOP_HIT' && p.tier === 'critical' && p.symbol === 'NIFTY 24500 CE'), JSON.stringify(posts));
      await page.locator('.tier-action .alert-snooze').first().dispatchEvent('click'); await sleep(400);
      assert.ok(posts.some(p => p.path.endsWith('/snooze') && p.minutes === 5 && p.tier === 'action'), JSON.stringify(posts));
      await sleep(2300);
      assert.match(await page.locator('.tier-action .alert-snooze-chip').textContent(), /snoozed [45]m/);
      assert.equal(await page.locator('.tier-action .alert-snooze').count(), 0);
      // a reload: the page forgets everything local, the server remembers
      await page.reload({waitUntil: 'domcontentloaded'});
      await page.waitForSelector('#session-mode'); await sleep(600);
      await page.evaluate(SEED); await sleep(2300);
      assert.ok(await page.locator('.tier-critical').evaluate(n => n.classList.contains('is-acked')), 'ack survives a reload');
      assert.equal(await page.locator('.tier-critical .alert-ack').isDisabled(), true);
      assert.ok(await page.locator('.tier-action').evaluate(n => n.classList.contains('is-snoozed')), 'snooze survives a reload');
      for (const [mode, rx] of [['LIVE', /IN SESSION/], ['CLOSING', /CLOSING · closes in 8m/], ['HOLIDAY', /HOLIDAY/], ['CLOSED', /CLOSED/], ['UNKNOWN', /Session unknown/]]) {
        await fetch(URL0 + '__ctl?mode=' + mode); await page.reload({waitUntil: 'domcontentloaded'});
        await page.waitForFunction(r => new RegExp(r).test(document.getElementById('session-mode').textContent), rx.source);
      }
      console.log('ok', vp.width + 'x' + vp.height);
      await page.context().close();
    }
    assert.deepEqual(external, [], 'no external requests');
    assert.deepEqual(errors, [], 'no page errors');
    console.log('alert-acks-ui: PASS');
  } finally { await browser.close(); server.close(); }
})().catch(e => { console.error(e); process.exit(1); });
