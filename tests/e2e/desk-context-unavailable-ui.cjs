// T-1559 / T-1326 (live 22-23 Oct, KALYANKJIL): the case file's "Market context (Insight)" card stayed "Context: loading…"
// for minutes although GET /market-context answered available:false NO_OPTION_DATA in 29 ms. Root cause: context-panel.js
// turned every answer but available:true into "no answer yet", and the give-up timer lived in each drawn card, so a case
// file redrawn faster than CONTEXT_WAIT_MS (every /monitor change, ~5 s live) restarted it for ever. SIMULATED fixture
// only (desk-fixture.cjs, page clock fixed). Fails on the old Desk: (1) the answer did not end the wait, (2) redraws
// every second never let the card give up.
// Run (WSL): node tests/e2e/desk-context-unavailable-ui.cjs
const assert = require('node:assert/strict');
const {createServer, T0} = require('./desk-fixture.cjs');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || '/opt/marketmind/mia/web/node_modules/@playwright/test');
let browser, base;
const failures = [];
async function check(label, fn) {
  try { await fn(); console.log(`[PASS] ${label}`); } catch (e) { console.log(`[FAIL] ${label}: ${e.message}`); failures.push(label); }
}
const fixture = q => fetch(`${base}__fixture/${q}`).then(r => r.json());
const MSG = '.dv-side [data-testid="ctx-msg"]';
async function openCase(key) {
  const ctx = await browser.newContext({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});
  await ctx.clock.setFixedTime(new Date(T0));
  const page = await ctx.newPage();
  await page.goto(`${base}?desk=v2`);
  await page.waitForSelector('#desk-v2 .dv-row', {timeout: 15000});
  await page.evaluate(k => window.MIA_DESK_V2.select(k), key);
  await page.waitForFunction(k => document.querySelector('.dv-case')?.dataset.case === k, key);
  await page.locator(MSG).scrollIntoViewIfNeeded();   // the card reads once it is on screen
  return {ctx, page};
}
const msgState = page => page.evaluate(sel => { const m = document.querySelector(sel); return m ? {state: m.dataset.state, text: m.textContent, title: m.title, hidden: m.hidden} : null; }, MSG);
(async () => {
  const f = createServer();
  await new Promise(r => f.server.listen(0, '127.0.0.1', r));
  base = `http://127.0.0.1:${f.server.address().port}/`;
  browser = await chromium.launch({headless: true});
  try {
    await check('an available:false answer ends the wait at once and its reason is the tooltip', async () => {
      await fixture('marketctx?mode=unavailable');
      const {ctx, page} = await openCase('pick:1');
      // well inside CONTEXT_WAIT_MS (6 s): the old card said "loading" until its 6 s timer, whatever the answer
      await page.waitForFunction(sel => document.querySelector(sel)?.dataset.state === 'unavailable', MSG, {timeout: 2500});
      const m = await msgState(page);
      assert.equal(m.text, 'Context: not available');
      assert.equal(m.hidden, false);
      assert.equal(m.title, 'Market context unavailable: Insight returned no context for SIMSTK1: it has no option data for this symbol. Nothing is inferred.');
      assert.ok((await fixture('marketctx-calls')).calls >= 1, 'the card asked /market-context');
      // a redraw of the case file keeps the answer (no second "loading")
      await page.evaluate(() => window.MIA_DESK_V2.select('pick:1'));
      assert.equal((await msgState(page)).state, 'unavailable');
      await ctx.close();
    });
    await check('no answer: "not available" after the wait although the case file is redrawn every second', async () => {
      await fixture('marketctx?mode=hang');
      const {ctx, page} = await openCase('pick:1');
      // the live Desk redraws the case on every /monitor change (~5 s); here once a second, each a NEW card
      const started = await page.evaluate(sel => {
        window.__redraws = 0; window.__seen = document.querySelector(sel);
        window.__redrawTimer = setInterval(() => {
          window.MIA_DESK_V2.select('pick:1');
          const now = document.querySelector(sel);
          if (now !== window.__seen) { window.__redraws += 1; window.__seen = now; }
          if (now && now.dataset.state === 'unavailable' && !window.__gaveUpAt) window.__gaveUpAt = performance.now();
        }, 1000);
        return performance.now();
      }, MSG);
      assert.equal((await msgState(page)).state, 'loading');
      await page.waitForFunction(sel => document.querySelector(sel)?.dataset.state === 'unavailable', MSG, {timeout: 9000});
      const r = await page.evaluate(() => { clearInterval(window.__redrawTimer); return {redraws: window.__redraws, at: window.__gaveUpAt || performance.now()}; });
      assert.ok(r.redraws >= 4, `the case file was redrawn (${r.redraws} new cards)`);
      assert.ok(r.at - started >= 4500, `gave up after the wait, not before (${Math.round(r.at - started)} ms)`);
      const m = await msgState(page);
      assert.equal(m.text, 'Context: not available');
      assert.match(m.title, /^Market context unavailable: Insight returned no context for SIMSTK1: no answer within 6 s/);
      await ctx.close();
    });
  } finally {
    await fixture('marketctx?mode=off');
    await browser.close();
    f.server.close();
  }
  if (failures.length) { console.log(`FAILED ${failures.length}`); process.exit(1); }
  console.log('ALL PASSED');
})();
