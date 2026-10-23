// T-1401 (UI P1, T-1394 sections 3 and 6.2; owner froze the layout 22 Oct ~20:50; owner 23 Oct: "no standalone application
// opening"): the Desk on the one-layout template, inside the web app's shell. SIMULATED fixture (desk-fixture.cjs) with a
// fixed page clock (11:30 IST), real browser clicks, 1366x768 and 1920x1080, the Desk framed by the shell stand-in
// (/__shell: header, rail, the Desk in the content zone, as /orchestrator frames /orchestrator-ui).
// Checks the trader's needs, with every size read from mia/config/ui/layout.json (never literal pixels):
//  - the template zones: KPI strip on top, the list column at the breakpoint's list width, the case beside it, no page
//    scroll; the card grid has at most LAYOUT.rows equal rows and LAYOUT.maxCards cards;
//  - the KPI strip: the breakpoint's KPI count of the Desk's six (Open trades, Decide now, Waiting for entry, Losses in a
//    row, NIFTY side, Done today), each with a value and its age (or the reason in words); a click opens its basis in the
//    drawer, Esc closes it; the hidden sixth is in the fifth's drawer;
//  - one fact in one place: no index price, session, clock, Kite, SHADOW, open risk, refresh time or alert banner of the
//    Desk's own (the shell's Market & status panel, header and Alert box own them);
//  - at 1366 with three open trades the list shows every open trade, every idea to decide and the Waiting head without
//    scrolling; the Waiting head opens the rest; the NIFTY side drawer holds the context and the bias chip;
//  - the shell's header Refresh re-reads the Desk and the Desk tells the shell when it was read.
// Fails on the old Desk: it had a status strip with NIFTY / BANKNIFTY / VIX, Kite, SHADOW and the risk pill, a header row
// (day line, context line, loss chip), no KPI strip, one Ideas list and a 2-row card grid.
// Run (WSL): node tests/e2e/desk-case-cards-ui.cjs   env: PLAYWRIGHT_MODULE, SHOTS (screenshots dir). Exit 0 = passed.
const assert = require('node:assert/strict');
const path = require('node:path');
const fs = require('node:fs');
const {createServer, T0} = require('./desk-fixture.cjs');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || '/opt/marketmind/mia/web/node_modules/@playwright/test');
const LAYOUT = JSON.parse(fs.readFileSync(path.resolve(__dirname, '../../mia/config/ui/layout.json'), 'utf8'));
const SHOTS = process.env.SHOTS || path.join(require('node:os').tmpdir(), 'desk-case-cards-shots');
fs.mkdirSync(SHOTS, {recursive: true});
const KPIS = ['open', 'decide', 'waiting', 'losses', 'nifty', 'done'];
let browser, base;
const failures = [];
async function check(label, fn) {
  try { await fn(); console.log(`[PASS] ${label}`); } catch (e) { console.log(`[FAIL] ${label}: ${e.message}`); failures.push(label); }
}
const bpOf = w => { const keys = Object.keys(LAYOUT.bp).filter(k => /^[0-9]+$/.test(k)).map(Number).sort((a, b) => a - b); let k = keys[0]; for (const x of keys) if (w >= x) k = x; return LAYOUT.bp[k]; };

// three open trades (the owner's usual day), a losing streak the guardrails warn about
async function routes(page, {trades = 3} = {}) {
  await page.route('**/api/orchestrator/monitor?**', async route => {
    const resp = await route.fetch(); const body = await resp.json();
    if (trades !== null) body.active = (body.active || []).slice(0, trades);
    // three ideas to decide (the tracked one waiting for your buy and two at their entry), as on the owner's usual day
    body.queue.items = (body.queue.items || []).filter(it => it.event_id !== '25150');
    await route.fulfill({response: resp, json: body});
  });
  await page.route('**/api/orchestrator/risk-day', async route => {
    const resp = await route.fetch(); const body = await resp.json();
    body.pattern = {enabled: true, status: 'WARN', facts: {losses_in_a_row: 3, realised_net: -2400},
      checks: [{name: 'loss_streak', label: 'Losing trades in a row today', status: 'WARN', value: 3, limit: 3, text: '3 losing trades in a row today.'}], warnings: []};
    await route.fulfill({response: resp, json: body});
  });
}
async function open(width, height, opts) {
  const ctx = await browser.newContext({viewport: {width, height}, timezoneId: 'Asia/Kolkata'});
  await ctx.clock.setFixedTime(new Date(T0));
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', e => errors.push(String(e)));
  await routes(page, opts);
  await page.goto(`${base}/__shell`);
  const frame = await (await page.waitForSelector('#f')).contentFrame();
  await frame.waitForSelector('.dv-row', {timeout: 30000});
  await frame.waitForSelector('.ui-kpis[data-kpi-ready="true"]', {timeout: 15000});
  return {ctx, page, frame, errors};
}

async function run() {
  const f = createServer();
  await new Promise(r => f.server.listen(0, '127.0.0.1', r));
  base = `http://127.0.0.1:${f.server.address().port}`;
  browser = await chromium.launch();
  try {
    for (const [w, h] of [[LAYOUT.viewports.laptop.w, LAYOUT.viewports.laptop.h], [LAYOUT.viewports.desktop.w, LAYOUT.viewports.desktop.h]]) {
      const bp = bpOf(w);
      const {ctx, page, frame, errors} = await open(w, h);
      await check(`${w}x${h}: template zones (KPI strip, list ${bp.list} px, case beside it), no page scroll, the grid within ${LAYOUT.rows} rows / ${LAYOUT.maxCards} cards`, async () => {
        const m = await frame.evaluate(() => {
          const r = s => { const n = document.querySelector(s); if (!n) return null; const b = n.getBoundingClientRect(); return {x: b.x, y: b.y, w: b.width, h: b.height, bottom: b.bottom, right: b.right}; };
          const body = document.querySelector('.dv-casebody');
          const cards = [...body.querySelectorAll(':scope > .dv-flow > .dv-factcard, :scope > .dv-flow > .dv-fcols > .dv-factcard, :scope > .dv-side > *')].filter(n => !n.hidden && !n.classList.contains('is-more') && n.offsetParent);
          return {kpis: r('.ui-kpis'), list: r('.dv-listcol'), kase: r('.dv-case'), scrollH: document.documentElement.scrollHeight, innerH: innerHeight, innerW: innerWidth,
            rows: Number(body.dataset.rows), cols: Number(body.dataset.cols), shown: cards.length + body.querySelectorAll(':scope > .dv-morecard').length,
            heights: [...new Set(cards.map(n => Math.round(n.getBoundingClientRect().height)))]};
        });
        assert.ok(m.kpis && m.list && m.kase, 'zones present');
        assert.equal(Math.round(m.kpis.h), LAYOUT.kpiH, 'KPI strip height = kpiH');
        assert.ok(m.kpis.y <= LAYOUT.pad + 1 && m.list.y >= m.kpis.bottom - 1, `the KPI strip is on top, the content under it ${JSON.stringify([m.kpis, m.list])}`);
        assert.ok(Math.abs(m.list.w - bp.list) <= 1, `list width ${m.list.w} = ${bp.list}`);
        assert.ok(m.kase.x >= m.list.right && Math.abs(m.kase.y - m.list.y) <= 1, 'the case is beside the list');
        assert.ok(m.scrollH <= m.innerH + 1, `no page scroll (${m.scrollH} > ${m.innerH})`);
        assert.ok(m.rows >= 1 && m.rows <= LAYOUT.rows && m.shown <= LAYOUT.maxCards, JSON.stringify(m));
        assert.equal(m.cols, bp.cols.list, 'grid columns of a page with a list');
        assert.ok(m.heights.length === 1, `equal card heights ${m.heights}`);
      });
      await check(`${w}x${h}: KPI strip: ${bp.kpis} of the six KPIs, each with a value and its age (or the reason)`, async () => {
        const k = await frame.$$eval('.ui-kpi', ns => ns.map(n => ({id: n.dataset.kpi, hidden: n.dataset.kpiHidden === 'true', value: n.querySelector('.ui-kpi-value')?.textContent || '',
          age: n.querySelector('.ui-kpi-age')?.textContent || '', ageState: n.dataset.age, title: n.getAttribute('title') || '', state: n.dataset.state, box: n.getBoundingClientRect().width})));
        assert.deepEqual(k.map(x => x.id), KPIS);
        assert.equal(k.filter(x => !x.hidden).length, bp.kpis);
        // T-1445 (owner 23 Oct: no timers running on cards): a fresh figure shows NO age chip and carries its exact time in the
        // tooltip; a stale one says STALE in whole minutes; a closed one says Closed with its time. Never a seconds counter.
        for (const x of k.filter(y => !y.hidden)) {
          assert.ok(x.value, `${x.id} has a value or a reason`);
          assert.doesNotMatch(x.age, /\d+ s\b/, `${x.id}: no ticking seconds "${x.age}"`);
          if (x.value === 'Not available') continue;
          if (x.ageState === 'fresh') {
            assert.equal(x.age, '', `${x.id}: a fresh KPI has no age chip`);
            assert.match(x.title, /updated \d{1,2}:\d{2}/, `${x.id}: the exact time is its tooltip "${x.title}"`);
          } else if (x.ageState === 'stale') assert.match(x.age, /^STALE · \d+ (min|h)/, `${x.id} age "${x.age}"`);
          else if (x.ageState === 'closed') assert.match(x.age, /^Closed · /, `${x.id} age "${x.age}"`);
          else assert.fail(`${x.id}: a value without a known age (${x.ageState}, "${x.age}")`);
        }
        const by = Object.fromEntries(k.map(x => [x.id, x]));
        assert.equal(by.open.value, '3'); assert.equal(by.losses.value, '3'); assert.equal(by.losses.state, 'act');
        assert.equal(by.nifty.value, 'Calls');
      });
      await check(`${w}x${h}: one fact in one place: no index price, session, clock, Kite, SHADOW, open risk, refresh time or alert banner in the Desk`, async () => {
        const t = await frame.evaluate(() => ({text: document.getElementById('desk-v2').innerText,
          strip: document.querySelectorAll('.dv-strip, .dv-q, .dv-alertbar, .dv-fxbanners, .dv-soundbar, .ui-mkt, .dv-hdrrow').length,
          crit: [...document.querySelectorAll('#desk-v2 .dv-banner')].filter(n => /CRITICAL/.test(n.textContent)).length}));
        assert.equal(t.strip, 0, 'no strip, quotes, alert bar, sound bar, market panel or header row of its own');
        assert.equal(t.crit, 0, 'no CRITICAL banner (the Alert box)');
        assert.doesNotMatch(t.text, /SHADOW|BANKNIFTY|India VIX|\bVIX\b|IN SESSION|risk ₹|\d\d:\d\d:\d\d IST|↻ \d/);
      });
      await check(`${w}x${h}: an idea to decide: the case card shows entry, stop, target, the price now and Track this trade / Reject inside the case`, async () => {
        await frame.evaluate(() => window.MIA_DESK_V2.select('q:25100'));
        await frame.waitForFunction(() => document.querySelector('.dv-case')?.dataset.case === 'q:25100' && document.querySelector('.dv-casebody')?.dataset.cols);
        const v = await frame.evaluate(() => {
          const kase = document.querySelector('.dv-case').getBoundingClientRect();
          const inside = n => { const r = n.getBoundingClientRect(); return r.width > 0 && r.left >= kase.left - 0.5 && r.right <= kase.right + 0.5 && r.top >= kase.top - 0.5 && r.bottom <= kase.bottom + 0.5; };
          const f = [...document.querySelectorAll('.dv-ticket [data-field="entry"], .dv-ticket [data-field="stop"], .dv-ticket [data-field="target"], .dv-ticket [data-field="now"], .dv-ticket .dv-hdec button')];
          return f.map(n => [n.dataset.field || n.textContent.trim(), inside(n)]);
        });
        for (const want of ['entry', 'stop', 'target', 'now', 'Track this trade', 'Reject']) assert.ok(v.some(([k, ok]) => k === want && ok), `${want} inside the case ${JSON.stringify(v)}`);
      });
      if (w === LAYOUT.viewports.laptop.w) {
        await check('1366: every open trade, every idea to decide and the Waiting head are on screen without scrolling the list', async () => {
          const v = await frame.evaluate(() => {
            const list = document.querySelector('.dv-list').getBoundingClientRect();
            const inView = n => { const b = n.getBoundingClientRect(); return b.top >= list.top - 1 && b.bottom <= list.bottom + 1; };
            const rows = id => [...document.querySelectorAll(`.dv-lane[data-lane="${id}"] .dv-row`)];
            const hd = [...document.querySelectorAll('.dv-tools, .dv-lanehead')].map(n => Math.round(n.getBoundingClientRect().height));
            return {list: Math.round(list.height), hd, rowH: rows('decide').map(n => Math.round(n.getBoundingClientRect().height)), keys: rows('decide').map(n => n.dataset.key), open: rows('active').length, openIn: rows('active').filter(inView).length, dec: rows('decide').length, decIn: rows('decide').filter(inView).length,
              wait: inView(document.querySelector('.dv-lane[data-lane="entry"] .dv-lanehead')), waitHead: document.querySelector('.dv-lane[data-lane="entry"] .dv-lanehead').innerText};
          });
          assert.equal(v.open, 3); assert.equal(v.openIn, 3, 'open trades in view');
          assert.ok(v.dec >= 1 && v.decIn === v.dec, `ideas to decide in view ${v.decIn}/${v.dec} ${JSON.stringify(v)}`);
          assert.ok(v.wait, `the Waiting head in view ${JSON.stringify(v)}`); assert.match(v.waitHead, /WAITING FOR ENTRY/i);
        });
        await check('1366: KPI click opens its basis in the drawer, Esc closes it; the hidden sixth is in the fifth KPI drawer', async () => {
          await frame.click('.ui-kpi[data-kpi="losses"]');
          const d = frame.locator('.ui-drawer[data-open="true"]');
          await d.waitFor({timeout: 3000});
          assert.match(await d.innerText(), /Losses in a row[\s\S]*Source\s+GET \/risk-day[\s\S]*3 losing trades in a row/);   // T-1512: the source is a fact row
          await page.keyboard.press('Escape');
          await frame.waitForSelector('.ui-drawer[data-open="false"]', {state: 'attached', timeout: 3000});
          await frame.click('.ui-kpi[data-kpi="nifty"]');
          await d.waitFor({timeout: 3000});
          const t = await d.innerText();
          assert.match(t, /Finished/, 'the sixth KPI in the fifth KPI drawer (T-1580 / T-1601: was Done today, then Expired)');
          assert.ok(await frame.locator('.ui-drawer #dv-watchslot .dw-chip').count() === 1, 'the bias chip with its contract and checks');
          assert.match(t, /NIFTY context|NIFTY ·|context/i);
          await frame.click('.ui-drawer [data-drawer-close]');
        });
        await check('1366: Waiting for entry: its KPI lists the ideas and a click selects one; the head opens the rows in place', async () => {
          await frame.click('.ui-kpi[data-kpi="waiting"]');
          const first = frame.locator('.ui-drawer .dv-drawrow').first();
          await first.waitFor({timeout: 3000});
          const key = await first.getAttribute('data-key');
          await first.click();
          await frame.waitForFunction(k => window.MIA_DESK_V2.state.selected === k, key, {timeout: 3000});
          const before = await frame.locator('.dv-lane[data-lane="entry"] .dv-row').count();
          await frame.click('.dv-lanenear');
          await frame.waitForFunction(n => document.querySelectorAll('.dv-lane[data-lane="entry"] .dv-row').length > n, before, {timeout: 3000});
        });
        await check('the shell header Refresh re-reads the Desk; the Desk tells the shell when it was read', async () => {
          await page.evaluate(() => { window.__deskRefreshed = []; window.addEventListener('message', e => { if (e.data && e.data.mm === 'desk-refreshed') window.__deskRefreshed.push(e.data.at); }); });
          const n0 = f.requests.filter(r => r.startsWith('/api/orchestrator/monitor')).length;
          await page.evaluate(() => document.getElementById('f').contentWindow.postMessage({mm: 'shell-refresh', v: 1}, location.origin));
          await page.waitForFunction(() => window.__deskRefreshed.length > 0, null, {timeout: 5000});
          assert.ok(f.requests.filter(r => r.startsWith('/api/orchestrator/monitor')).length > n0, 'monitor re-read');
          // the drawer opened and closed above never leaves the page scrolled sideways (focus into a sliding drawer)
          assert.deepEqual(await frame.evaluate(() => [document.getElementById('desk-v2').scrollLeft, document.scrollingElement.scrollLeft]), [0, 0]);
        });
      }
      await frame.waitForFunction(() => { const d = document.querySelector('.ui-drawer'); return !d || getComputedStyle(d).visibility === 'hidden'; }, null, {timeout: 5000});
      await page.screenshot({path: path.join(SHOTS, `desk-p1-${w}.png`)});
      await check(`${w}x${h}: no page error`, async () => assert.deepEqual(errors, []));
      await ctx.close();
    }
  } finally {
    await browser.close(); f.server.close();
  }
  if (failures.length) { console.log(`desk-case-cards-ui: ${failures.length} failed`); process.exit(1); }
  console.log('desk-case-cards-ui: all passed');
}
run().catch(e => { console.error(e); process.exit(1); });
