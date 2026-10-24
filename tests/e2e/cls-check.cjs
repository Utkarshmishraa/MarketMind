// Current-build, mocked-data audit shared by the standalone command and client Playwright gate.
const fs = require('node:fs');
const path = require('node:path');
const ROOT = path.resolve(__dirname, '../..');
const CLIENT = path.join(ROOT, 'mia/web');
const DESK = path.join(ROOT, 'mia/orchestrator/dashboard');
const NOW = '2026-10-08T11:41:58+05:30';
const VIEWPORTS = [{width: 1366, height: 768}, {width: 1673, height: 908}, {width: 390, height: 844}];
function routes(dir = path.join(CLIENT, 'app'), prefix = '') {
  return fs.readdirSync(dir, {withFileTypes: true}).flatMap(entry => {
    if (entry.name === 'api' || entry.name.startsWith('.')) return [];
    return entry.isDirectory() ? routes(path.join(dir, entry.name), prefix + '/' + entry.name)
      : /^page\.[jt]sx?$/.test(entry.name) ? [prefix || '/'] : [];
  }).sort();
}
function probe() {
  window.__layoutAudit = {cls: 0, total: 0, shifts: [], start: 0, last: 0, session: 0};
  new PerformanceObserver(list => {
    const m = window.__layoutAudit;
    for (const e of list.getEntries()) {
      if (e.hadRecentInput) continue;
      if (!m.start || e.startTime - m.last >= 1000 || e.startTime - m.start >= 5000) {
        m.start = e.startTime; m.session = 0;
      }
      m.last = e.startTime; m.session += e.value; m.total += e.value; m.cls = Math.max(m.cls, m.session);
      m.shifts.push({value: e.value, sources: (e.sources || []).map(s => ({previous: s.previousRect, current: s.currentRect, element: s.node?.tagName,
        id: s.node?.id, class: typeof s.node?.className === 'string' ? s.node.className : '',
        text: s.node?.textContent?.trim().replace(/\s+/g, ' ').slice(0, 100)}))});
    }
  }).observe({type: 'layout-shift', buffered: true});
}
async function mock(page, base) {
  const origin = new URL(base).origin;
  await page.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url()), pathname = url.pathname;
    if (!['GET', 'HEAD', 'OPTIONS'].includes(request.method())) return route.fulfill({status: 405, json: {detail: 'Read-only SIMULATED audit'}});
    if (pathname === '/chat' && url.origin === origin) {
      const response = await route.fetch({maxRedirects: 0});
      if (response.status() !== 307) throw new Error('Chat redirect no longer returns 307');
      return route.fulfill({status: 200, contentType: 'text/html', body: '<!doctype html><title>SIMULATED redirect target</title><main><h1>Knowledge</h1><p>SIMULATED redirect target; AIAD layout is audited separately.</p></main>'});
    }
    const asset = path.resolve(DESK, pathname.replace(/^\/orchestrator-ui\/?/, '').replace(/^\//, '') || 'index.html');
    if ((pathname.startsWith('/orchestrator-ui') || /\.(js|css|svg|woff2?)$/.test(pathname)) && asset.startsWith(DESK + path.sep) && fs.existsSync(asset) && fs.statSync(asset).isFile()) {
      const ext = path.extname(asset);
      return route.fulfill({path: asset, contentType: ext === '.js' ? 'application/javascript' : ext === '.css' ? 'text/css' : ext === '.html' ? 'text/html' : undefined});
    }
    // T-1208: MIA's config is the Orchestrator's config/context read (the generated fixture); the machine role is this server's route
    if (url.origin === origin && pathname === '/api/shell/machine') return route.continue();
    if (pathname.endsWith('/api/orchestrator/config-context')) return route.fulfill({contentType: 'application/json', body: fs.readFileSync(path.join(CLIENT, 'tests/fixtures/config-context.json'))});
    if (url.origin === origin && !pathname.startsWith('/api/') && !pathname.startsWith('/mia-backend/')) return route.continue();
    if (request.resourceType() === 'eventsource') return route.fulfill({contentType: 'text/event-stream', body: ': SIMULATED connected\n\n'});
    let body = {};
    if (pathname.endsWith('/zerodha/holdings/manual')) body = {rows: [], count: 0, source: 'manual-store', updatedAt: null, migratedAt: null, rupees: true};
    if (pathname.endsWith('/settings-overview')) body = {settings: [{id: 'rules.trading_mode', value: 'SHADOW', display: 'SHADOW'}]};
    if (pathname.endsWith('/session/today')) body = {checks: [{name: 'Session recorder', status: 'PASS', detail: 'SIMULATED recorder current'}], open_positions: [], closed_positions: []};
    if (pathname.endsWith('/monitor')) body = {as_of: NOW, counts: {queue: 0, active: 0, waiting: 0}, queue: {items: []}, active: [], alerts: [], closed_today: {day: {trades: 0}, items: []}};
    if (pathname.endsWith('/batch-health')) {
      // The original failure was an incident arriving after the first paint, not an empty response.
      await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
      body = {as_of: NOW, alerts: [{severity: 'INCIDENT', job: 'ban-list', kind: 'BAN_LIST_MISSING', at: NOW,
        reason: 'SIMULATED nightly import failed', message: 'SIMULATED incident'}],
        ban_list: {trading_day: true, session: '2026-10-08', loaded: false}};
    }
    if (pathname.endsWith('/market/session')) body = {session_state: 'OPEN', is_market_open: true, provider: 'SIMULATED'};
    return route.fulfill({json: body});
  });
}
async function measure(frame) {
  return frame.evaluate(async () => {
    await document.fonts.ready;
    await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
    const small = [];
    for (const el of document.querySelectorAll('body *')) {
      const style = getComputedStyle(el), r = el.getBoundingClientRect();
      if (!el.checkVisibility({checkOpacity: true, checkVisibilityCSS: true}) || r.width <= 1 || r.height <= 1 || style.clip !== 'auto' || style.clipPath !== 'none') continue;
      const own = [...el.childNodes].filter(n => n.nodeType === Node.TEXT_NODE).map(n => n.textContent).join('').trim();
      const size = parseFloat(style.fontSize);
      if (own && size < 12) small.push({element: el.tagName, class: el.className, size, text: own.slice(0, 90)});
    }
    const m = window.__layoutAudit;
    return {cls: m?.cls ?? null, total: m?.total ?? null, width: innerWidth, documentWidth: document.documentElement.scrollWidth,
      small, largestShifts: (m?.shifts || []).sort((a, b) => b.value - a.value).slice(0, 3)};
  });
}
async function audit(page, base, route, viewport) {
  const browserErrors = [], writes = [];
  page.on('request', request => {
    if (!['GET', 'HEAD', 'OPTIONS'].includes(request.method())) writes.push(request.method() + ' ' + new URL(request.url()).pathname);
  });
  page.on('pageerror', error => browserErrors.push(error.message));
  await page.setViewportSize(viewport);
  await page.context().clock.setFixedTime(new Date(NOW));
  await page.context().addInitScript(probe);
  await mock(page, base);
  const response = await page.goto(base + route, {waitUntil: 'domcontentloaded'});
  if (!response || response.status() >= 400) throw new Error(route + ': document ' + response?.status());
  await page.waitForLoadState('networkidle');
  const metrics = await measure(page);
  let desk = null;
  if (route === '/orchestrator') {
    const handle = await page.waitForSelector('iframe[title="Market Orchestrator dashboard"]');
    const frame = await handle.contentFrame();
    await frame.waitForSelector('#desk-v2');
    desk = await measure(frame);
  }
  return {route, ...viewport, metrics, desk, browserErrors, writes};
}
module.exports = {routes, VIEWPORTS, NOW, audit, measure, mock, probe};
async function main() {
  const base = process.env.PLAYWRIGHT_BASE_URL;
  if (!base) throw new Error('Set PLAYWRIGHT_BASE_URL to an isolated CURRENT production build; no live default.');
  const {chromium} = require(process.env.PLAYWRIGHT_MODULE || path.join(CLIENT, 'node_modules/@playwright/test'));
  const browser = await chromium.launch();
  const results = [];
  try {
    for (const route of routes()) for (const viewport of VIEWPORTS) {
      const context = await browser.newContext({timezoneId: 'Asia/Kolkata', serviceWorkers: 'block'});
      try {
        const result = await audit(await context.newPage(), base.replace(/\/$/, ''), route, viewport);
        results.push(result); console.log('[T-452] ' + JSON.stringify(result));
      } finally { await context.close(); }
    }
  } finally { await browser.close(); }
  if (process.env.T452_RESULTS) fs.writeFileSync(process.env.T452_RESULTS, JSON.stringify(results, null, 2));
  const failed = results.filter(r => r.metrics.cls >= .1 || r.metrics.total >= .1 || r.metrics.documentWidth > r.metrics.width + 1 || r.metrics.small.length || (r.route !== '/orchestrator' && (r.browserErrors.length || r.writes.length)));
  if (failed.length) throw new Error(failed.length + ' client audit cases failed; see metrics above. Desk findings are reported separately.');
  console.log('T-452 passed: all current client routes, widths and font floors.');
}
if (require.main === module) main().catch(error => { console.error(error.stack || error); process.exitCode = 1; });
