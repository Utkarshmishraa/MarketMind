// Browser smoke test of the Orchestrator dashboard (T-255, release gate stage). SIMULATED fixtures only: the
// /monitor answer below is a fixture, the servers run on spare ports with temp databases and no Kite credentials.
//   ORCH_URL=http://127.0.0.1:18001 node tests/e2e/smoke.cjs
// Exit 0 = all assertions pass; non-zero = failures listed. Missing Chromium is a FAILURE (no silent skip).
const PW = process.env.PLAYWRIGHT_MODULE || '/opt/marketmind/mia/web/node_modules/@playwright/test';
const ORCH = (process.env.ORCH_URL || 'http://127.0.0.1:18001').replace(/\/$/, '');
const {isExpectedOptional503Failure} = require('./smoke-policy.cjs');
const SERVICE_TOKEN = (() => { try { return require('fs').readFileSync(process.env.MARKETMIND_SERVICE_TOKEN_FILE || '', 'utf8').trim(); } catch { return ''; } })();
const sleep = ms => new Promise(r => setTimeout(r, ms));
const failures = [], notes = [];
const check = (ok, message) => { if (ok) console.log(`[PASS] ${message}`); else { console.log(`[FAIL] ${message}`); failures.push(message); } };

const T = h => `2026-10-06T0${h}:00:00+00:00`;   // only the order of these clock times matters
const row = (key, name, openedAt, extra = {}) => ({
  key, name: `SIMULATED ${name}`, tradingsymbol: name.replace(/\s/g, ''), exchange: 'NFO', side: 'BUY', kind: 'OPTION',
  quantity: 75, lots: 1, lot_size: 75, avg_price: 120, ltp: 131, pnl: 825, pnl_pct: 9.2, stop: 100, current_stop: 100,
  targets: [150, 180], opened_at: openedAt, opened_at_basis: 'ENTRY', source: 'PERSONAL', ...extra,
});
const ACTIVE = [row('p-old', 'NIFTY 24400 CE', T(4)), row('p-new', 'NIFTY 24500 PE', T(6)), row('p-mid', 'BANKNIFTY 52000 CE', T(5))];
const item = (id, category, eventType, status = 'PENDING_APPROVAL') => ({
  event_id: id, category, status, title: `SIMULATED ${eventType || category}`, created_at: T(5), segment: 'FNO',
  payload: {event_type: eventType, symbol: 'NIFTY', name: `SIMULATED ${eventType || category}`}, risk_gate: {verdict: 'N/A'},
});
let monitorBody = null;
const monitor = (version, reverse = false) => ({
  version, as_of: T(6), config: {poll_seconds: 5, closed_linger_seconds: 0},
  active: (reverse ? ACTIVE.slice().reverse() : ACTIVE).map(r => ({...r, ltp: r.ltp + (version === 'v2' ? 3 : 0)})),
  active_reason: null, closed_today: {count: 0, items: []}, waiting: [], alerts: [],
  queue: {items: [item('q-entry', 'IDEA', 'ENTRY'), item('q-stop', 'IDEA', 'STOP_HIT'), item('q-watch', 'INDEX_PLAN', 'WATCHLIST')],
          blocked: [], held: [], watch: [item('q-watch', 'INDEX_PLAN', 'WATCHLIST')], backlog: []},
});

(async () => {
  let chromium;
  try { ({chromium} = require(PW)); } catch (e) { console.log(`[FAIL] Playwright not found at ${PW}: ${e.message}`); process.exit(2); }
  let browser;
  try { browser = await chromium.launch({headless: true}); }
  catch (e) { console.log(`[FAIL] Chromium cannot start: ${e.message.split('\n')[0]}`); process.exit(2); }
  const context = await browser.newContext({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});
  // Only the throwaway servers on 127.0.0.1 may be reached: nothing else (no broker, no CDN) from this test.
  await context.route('**/*', route => {
    const url = route.request().url();
    if (!/^(http:\/\/127\.0\.0\.1|data:|about:|blob:)/.test(url)) { notes.push(`blocked external request ${url}`); return route.abort(); }
    // T-1401: the parent page that frames the Desk is served from the Orchestrator's own origin: the Desk's CSP
    // frame-ancestors allows only itself and the web app's origins, so an about:blank parent was refused (gate on cfcd0612)
    if (url === `${ORCH}/__smoke-shell`) {
      return route.fulfill({status: 200, contentType: 'text/html', body: `<!doctype html><body style="margin:0"><iframe id="f" src="${ORCH}/" title="Market Orchestrator dashboard" style="width:100vw;height:100vh;border:0;display:block" allow="autoplay"></iframe></body>`});
    }
    if (/\/api\/orchestrator\/monitor\b/.test(url)) {
      return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify(monitorBody)});
    }
    // T-1190: stand in for the web proxy, which attaches the service token server-side to the Desk's writes
    if (SERVICE_TOKEN && !['GET', 'HEAD', 'OPTIONS'].includes(route.request().method()) && url.startsWith(ORCH)) {
      return route.continue({headers: {...route.request().headers(), 'x-marketmind-service-token': SERVICE_TOKEN}});
    }
    return route.continue();
  });
  const page = await context.newPage();
  const consoleErrors = [], failed = [], pageErrors = [], clientErrors = [];
  page.on('console', m => { if (m.type() === 'error') consoleErrors.push(m.text()); });
  page.on('pageerror', e => pageErrors.push(e.message));
  page.on('requestfailed', r => failed.push(`${r.method()} ${r.url()} ${r.failure()?.errorText}`));
  page.on('response', r => {
    if (r.status() >= 500) failed.push(`${r.status()} ${r.request().method()} ${r.url()}`);
    else if (r.status() >= 400) clientErrors.push(`${r.status()} ${r.request().method()} ${r.url()}`);   // names the URL behind a console 4xx
  });

  monitorBody = monitor('v1');
  // T-1401 (owner 23 Oct: "no standalone application opening"): the Desk runs only inside the web app, which frames it; a
  // browser's top-level visit is sent to the web app's Desk page. So the smoke frames it too, like /orchestrator does.
  const top = await page.request.get(`${ORCH}/`, {headers: {'Sec-Fetch-Dest': 'document'}, maxRedirects: 0});
  check(top.status() === 302 && /\/orchestrator$/.test(top.headers().location || ''), `a top-level visit goes to the web app's Desk (${top.status()} ${top.headers().location || ''})`);
  await page.goto(`${ORCH}/__smoke-shell`);
  const desk = await (await page.waitForSelector('#f')).contentFrame();   // 21 Oct: the Desk is the only layout (no ?desk=v1)
  await desk.waitForSelector('#desk-v2 .dv-lane', {timeout: 30000}).catch(() => {});
  await sleep(6000);
  check((await desk.title()).length > 0, 'dashboard page loads');
  check(pageErrors.length === 0, `no uncaught page errors ${pageErrors.slice(0, 3).join(' | ')}`);
  // Expected on a fresh instance with no Kite and no replay data: 404/409/422/503 answers to optional panels.
  const noise = consoleErrors.filter(t => !/Failed to load resource.*(404|409|422|503)/.test(t));
  check(noise.length === 0, `no console errors ${noise.slice(0, 3).join(' | ')}${noise.length ? ` (4xx: ${clientErrors.filter(e => !/^(404|409|422|503) /.test(e)).slice(0, 3).join(' | ')})` : ''}`);
  // Optional watch panels fail closed when Kite is not configured; only their local GET 503s are expected.
  const hardFailures = failed.filter(t => !/ERR_ABORTED/.test(t) && !isExpectedOptional503Failure(t));
  check(hardFailures.length === 0, `no failed requests / 5xx ${hardFailures.slice(0, 3).join(' | ')}`);
  check(!notes.some(n => n.startsWith('blocked external')), `no request left the machine ${notes.slice(0, 2).join(' | ')}`);

  // My trades lane: fixture rows, newest first, stable across polls.
  const ROWS = '#desk-v2 .dv-lane[data-lane="active"] .dv-row:not(.dv-closedgrp)';
  const NEWEST_KEYS = ['pos:p-new', 'pos:p-mid', 'pos:p-old'];
  const keys = () => desk.$$eval(ROWS, els => els.map(e => e.dataset.key));
  const first = await keys();
  check(JSON.stringify(first) === JSON.stringify(NEWEST_KEYS), `My trades newest first (${first.join(' > ')})`);
  await desk.$$eval(ROWS, els => els.forEach((e, i) => { e.dataset.smokeId = String(i); }));
  monitorBody = monitor('v2', true);     // new version, answer order reversed, new LTP: the lane must not reshuffle
  await sleep(7500);
  const second = await keys();
  check(JSON.stringify(second) === JSON.stringify(NEWEST_KEYS), `order stable across a poll (${second.join(' > ')})`);
  const kept = await desk.$$eval(ROWS, els => els.length > 0 && els.every(e => e.dataset.smokeId !== undefined));
  check(kept, 'rows patched in place (same DOM nodes survive a poll)');

  // Approve lives in the case header of an entry idea only: no card to decide is a lifecycle notice or the index plan
  // (watch), and no list row carries an Approve button of its own. T-1348: one Ideas list; a row's phase is in the model.
  const approveKeys = await desk.evaluate(() => (window.MIA_DESK_V2?.model()?.rows || []).filter(r => r.lane === 'approve').map(r => r.key));
  const bad = approveKeys.filter(k => /q-stop|q-watch/.test(k));
  check(bad.length === 0, `no lifecycle notice or watch row to approve (${approveKeys.join(', ') || 'none'})`);
  const rowApproves = await desk.$$eval('#desk-v2 .dv-row button', els => els.filter(b => /^Approve/.test(b.textContent.trim())).length);
  check(rowApproves === 0, `no Approve button inside a list row (${rowApproves})`);

  // Wheel over a chart scrolls the page (chart factory from T-254; an older build without it is tolerated).
  const hasFactory = await desk.evaluate(() => typeof window.MIA_CHART?.create === 'function' && typeof window.LightweightCharts !== 'undefined');
  if (!hasFactory) { console.log('[SKIP] wheel test: this build has no MIA_CHART factory'); }
  else {
    await desk.evaluate(() => {
      const spacer = document.createElement('div'); spacer.style.height = '4000px'; spacer.id = 'smoke-spacer';
      const box = document.createElement('div'); box.id = 'smoke-chart'; box.style.cssText = 'height:260px;width:600px;margin:40px';
      document.body.append(box, spacer);
      window.MIA_CHART.create(box, {height: 260});
      box.scrollIntoView({block: 'center'});
    });
    await sleep(400);
    const before = await desk.evaluate(() => window.scrollY);
    const rect = await (await desk.$('#smoke-chart')).boundingBox();
    await page.mouse.move(rect.x + rect.width / 2, rect.y + rect.height / 2);
    for (let i = 0; i < 5; i += 1) { await page.mouse.wheel(0, 240); await sleep(80); }
    await sleep(300);
    const after = await desk.evaluate(() => window.scrollY);
    check(after > before + 200, `plain wheel over a chart scrolls the page (scrollY ${before} -> ${after})`);
  }

  await browser.close();
  if (failures.length) { console.log(`\nSMOKE FAILED: ${failures.length} assertion(s)`); process.exit(1); }
  console.log('\nSMOKE PASSED');
})().catch(e => { console.log(`[FAIL] smoke test crashed: ${e.stack || e}`); process.exit(3); });
