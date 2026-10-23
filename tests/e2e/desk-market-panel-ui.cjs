// T-1399 (T-1394 sections 2.1 and 2.2, Desk side). SIMULATED fixture only (desk-fixture.cjs, page clock fixed at 11:30 IST).
// (1) Inside the web app (framed, body.embedded-workspace) the web shell's Market & status panel and Alert box own the index
//     prices, session + clock, Kite, SHADOW, the open risk and the alerts: the framed Desk shows none of its own copies
//     (no NIFTY / BANKNIFTY / VIX quote, no session phase or clock, no Kite / mode / risk pill, no refresh time, no alert
//     bar or banner). The NIFTY market-context line (a bias, not a price) stays. Stand-alone, the strip is unchanged.
// (2) ui-market.js (the stand-alone Desk's panel, P1 mounts it in the rail) renders the web panel's markup and texts:
//     session line, SHADOW · Kite · Data, "Open n · risk ₹x at stops", NIFTY 50 / BANK NIFTY / FIN NIFTY / MIDCAP / India
//     VIX rows with direction cue and age, and the stale / unreadable / closed / Kite logged out lines.
// Fails on the old Desk: framed, the strip carried the NIFTY / BANKNIFTY / VIX quotes and the risk pill and the alert bar
// was mounted; /ui-market.js did not exist. Run (WSL): node tests/e2e/desk-market-panel-ui.cjs
const assert = require('node:assert/strict');
const {createServer, T0} = require('./desk-fixture.cjs');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || '/opt/marketmind/mia/web/node_modules/@playwright/test');
let browser, base;
const failures = [];
async function context(opts = {}) {
  const ctx = await browser.newContext({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata', ...opts});
  await ctx.clock.setFixedTime(new Date(T0));
  return ctx;
}
async function check(label, fn) {
  try { await fn(); console.log(`[PASS] ${label}`); } catch (e) { console.log(`[FAIL] ${label}: ${e.message}`); failures.push(label); }
}
const shown = sel => `[...document.querySelectorAll(${JSON.stringify(sel)})].filter(n => n.offsetParent !== null || n.getClientRects().length).length`;

// the web panel's fixture shape (mia/web/tests/e2e/support/dashboard-fixtures.ts INDICES), stamped at the page clock
const indicesAt = (agoS) => {
  const ts = new Date(T0 - agoS * 1000).toISOString();
  const idx = (symbol, last, pct) => ({symbol, name: symbol, last, percent_change: pct, timestamp: ts});
  return {source: 'KITE_LIVE', orchestrator: {status: 'VALID', observed_at: ts}, indices: [idx('NIFTY', 25184.3, 0.42), idx('BANKNIFTY', 56412.1, -0.18),
    idx('FINNIFTY', 26655.4, 0.14), idx('MIDCPNIFTY', 13562.75, -1.23)], vix: {current: 13.12, change: -0.28, percent_change: -2.09}};
};
const LIVE = {session: {head: 'IN SESSION', tone: 'ok', id: 'SESSION', countdown: {kind: 'closes', seconds: 3 * 3600 + 19 * 60}},
  mode: {text: 'SHADOW', full: 'SHADOW · no orders'}, kite: {text: 'Kite OK', tone: 'ok', full: 'Kite connected'}, data: {text: 'Data 2 s'},
  staleSeconds: 60, riskDay: {open_risk: 16394, legs: [{}, {}, {}]}};

(async () => {
  const f = createServer();
  await new Promise(r => f.server.listen(0, '127.0.0.1', r));
  base = `http://127.0.0.1:${f.server.address().port}/`;
  const parent = base.replace('127.0.0.1', 'localhost');   // a cross-site parent, as the web page frames the Desk
  browser = await chromium.launch({headless: true});
  try {
    await check('framed: no index price, session, clock, Kite, SHADOW, risk or alert banner of its own; context line kept', async () => {
      const ctx = await context();
      const page = await ctx.newPage();
      await page.goto(`${parent}__frame?src=${encodeURIComponent(base)}&w=1300&h=700`, {waitUntil: 'domcontentloaded'});
      const frame = await (await page.waitForSelector('#f')).contentFrame();
      await frame.waitForSelector('#desk-v2 .dv-row', {timeout: 15000});
      const v = await frame.evaluate(new Function(`return {
        framed: document.body.classList.contains('embedded-workspace'),
        quotes: document.querySelectorAll('.dv-strip .dv-q').length,
        own: ['.dv-phase', '.dv-kite', '.dv-modepill', '.dv-budget', '.dv-refreshed', '.dv-insight'].filter(q => document.querySelector('.dv-strip ' + q)),
        alerts: document.querySelectorAll('.dv-alertbar, .dv-fxbanners, .dv-banners').length,
        fxShown: ${shown('.fx-banner, .fx-banner-item, .dv-banner, .alarm-banner')},
        legacy: ${shown('#nifty-price, #bn-quote, #ist-clock, #session-slot, #mode-badge, #refreshed-ago, .provider-badges')},
        stripText: document.querySelector('.dv-strip').textContent,
        ctx: ${shown('.dv-ctxline')},
        keep: ['.dv-viewseg', '.dv-help'].filter(q => document.querySelector('.dv-strip ' + q)).length,
      }`));
      assert.ok(v.framed, 'the fixture frames the Desk cross-site');
      assert.equal(v.quotes, 0, 'no NIFTY / BANKNIFTY / VIX quote in the framed strip');
      assert.deepEqual(v.own, [], 'no session / clock, Kite, mode, risk, refresh or Insight pill in the framed strip');
      assert.equal(v.alerts, 0, 'no alert bar or banner slot: the shell Alert box is the one alert place');
      assert.equal(v.fxShown, 0, 'no alerts-fx / desk banner line is visible');
      assert.equal(v.legacy, 0, 'the legacy top bar shows no price, clock, session, mode or provider badges');
      assert.doesNotMatch(v.stripText, /BANKNIFTY|VIX|SHADOW|IST/, `strip text: ${v.stripText}`);
      assert.equal(v.ctx, 1, 'the NIFTY market-context line stays (a bias, not a price)');
      assert.equal(v.keep, 2, 'Desk / Review and ? stay');
      await ctx.close();
    });

    await check('stand-alone: the strip keeps its quotes and the alert bar (no shell around it)', async () => {
      const ctx = await context();
      const page = await ctx.newPage();
      await page.goto(`${base}?desk=v2`);
      await page.waitForSelector('#desk-v2 .dv-row', {timeout: 15000});
      assert.equal(await page.locator('.dv-strip .dv-q').count(), 3);
      assert.equal(await page.locator('.dv-alertbar').count(), 1);
      await ctx.close();
    });

    await check('ui-market.js renders the Market & status panel once: session, status, open risk, 5 index rows', async () => {
      const ctx = await context();
      const page = await ctx.newPage();
      await page.goto(`${base}?desk=v2`);
      await page.waitForSelector('#desk-v2 .dv-row', {timeout: 15000});
      await page.addStyleTag({url: '/ui-tokens.css'}); await page.addStyleTag({url: '/ui-core/ui.css'});
      const render = (input) => page.evaluate(async ([inp, now]) => {
        const {renderMarketPanel} = await import('/ui-market.js');
        let host = document.getElementById('t1399-mkt');
        if (!host) { host = document.createElement('section'); host.id = 't1399-mkt'; host.style.cssText = 'position:fixed;right:0;top:0;width:280px;z-index:99'; document.body.append(host); }
        renderMarketPanel(host, inp, {now, tradesHref: '/personal-trades'});
        const rows = [...host.querySelectorAll('[data-testid="market-indices"] tr')].map(r => [...r.children].map(c => c.textContent));
        return {state: host.dataset.state, session: host.querySelector('[data-chip="phase"]').textContent,
          status: [...host.querySelectorAll('[data-testid="market-status"] [data-chip]')].map(n => n.textContent),
          risk: host.querySelector('[data-testid="open-risk"]').textContent, riskTone: host.querySelector('[data-testid="open-risk"]').dataset.tone,
          rows, warn: host.querySelector('[data-testid="market-warn"]')?.textContent || '', kiteWarn: host.querySelector('[data-testid="kite-warn"]')?.textContent || '',
          h: host.getBoundingClientRect().height, panels: document.querySelectorAll('[data-testid="market-panel"]').length,
          cut: [...host.querySelectorAll('th, td, [data-chip], [data-testid="open-risk"]')].filter(n => n.scrollWidth > n.clientWidth + 1).map(n => n.textContent)};
      }, [input, T0]);

      const live = await render({...LIVE, indices: indicesAt(7)});
      assert.equal(live.panels, 1, 'one panel');
      assert.equal(live.state, 'live');
      assert.equal(live.session, 'IN SESSION · 3 h 19 min left');
      assert.deepEqual(live.status, ['SHADOW', 'Kite OK', 'Data 2 s']);
      assert.equal(live.risk, 'Open 3 · risk ₹16,394 at stops');
      assert.equal(live.riskTone, 'crit');
      assert.doesNotMatch(live.risk, /P&L|net|profit/i, 'open risk only, never a P&L figure');
      assert.deepEqual(live.rows, [['NIFTY 50', '25,184.30', '▲ +0.42%', '7 s'], ['BANK NIFTY', '56,412.10', '▼ −0.18%', '7 s'],
        ['FIN NIFTY', '26,655.40', '▲ +0.14%', '7 s'], ['MIDCAP', '13,562.75', '▼ −1.23%', '7 s'], ['India VIX', '13.12', '▼ −2.09%', '7 s']]);
      assert.ok(live.h >= 186 - 1, `the panel keeps its height (mkt-h): ${live.h}`);
      assert.deepEqual(live.cut, [], 'nothing cut off at 280 px');

      const stale = await render({...LIVE, indices: indicesAt(150)});
      assert.equal(stale.state, 'stale');
      assert.equal(stale.warn, 'Index prices 2 min old: stops are still checked from the trade feed');

      const unreadable = await render({...LIVE, indices: null, indicesError: 'Kite session expired'});
      assert.equal(unreadable.state, 'unreadable');
      assert.equal(unreadable.warn, 'Index prices not readable: Kite session expired');
      assert.ok(unreadable.rows.every(r => r[1] === '—'), 'no number is made up');

      const closed = await render({...LIVE, closed: true, session: {head: 'CLOSED', id: 'CLOSED', countdown: {kind: 'opens', seconds: 14 * 3600}}, indices: indicesAt(3600)});
      assert.equal(closed.state, 'closed');
      assert.equal(closed.session, 'CLOSED · opens in 14 h');
      assert.ok(closed.rows.every(r => r[3] === 'close'), 'closed: the ages say "close"');

      const out = await render({...LIVE, kite: {text: 'Kite logged out', tone: 'crit', loggedOut: true}, riskDay: {open_risk: null, legs: [{}], unavailable: {used: 'no stop on X'}}, indices: indicesAt(7)});
      assert.equal(out.kiteWarn, 'Kite logged out: prices stop updating. Log in on System › Kite.');
      assert.equal(out.risk, 'Open 1 · risk not known');
      await ctx.close();
    });
  } finally { await browser.close(); f.server.close(); }
  if (failures.length) { console.error(`FAILED ${failures.length}: ${failures.join('; ')}`); process.exit(1); }
  console.log('desk-market-panel-ui: all passed');
})().catch(e => { console.error(e); process.exit(1); });
