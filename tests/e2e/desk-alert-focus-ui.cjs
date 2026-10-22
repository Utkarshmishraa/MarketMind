// T-1261 (owner 22 Oct: "when i click alerts i goto desk but nothing shows -- card should flash which has alert"). SIMULATED
// fixture only (desk-fixture.cjs, page clock fixed at 11:30 IST). The shell's Alerts button opens the Desk with
// ?focus=<alert id>, or posts {mm: 'shell-focus', v: 1, id} to the Desk frame when it is already open; the Desk selects
// the alerted card, scrolls it into view and flashes it (data-focus / data-flash); with no active alert it says
// "No active alerts". Fails on the old Desk (no focus input: no data-focus, no note). Run (WSL): node tests/e2e/desk-alert-focus-ui.cjs
const assert = require('node:assert/strict');
const {createServer, T0} = require('./desk-fixture.cjs');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || '/opt/marketmind/mia/web/node_modules/@playwright/test');
const CARD = '.dv-row[data-key="pos:p3"]';   // the fixture's CRITICAL (al-crit, STOP_HIT on p3)
let browser, base;
const failures = [];
async function context(opts = {}) {
  const ctx = await browser.newContext({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata', ...opts});
  await ctx.clock.setFixedTime(new Date(T0));
  return ctx;
}
async function inView(target, sel) {
  return target.evaluate(s => {
    const n = document.querySelector(s); if (!n) return false;
    const r = n.getBoundingClientRect();
    for (let p = n.parentElement; p; p = p.parentElement) {
      if (!/auto|scroll/.test(getComputedStyle(p).overflowY)) continue;
      const b = p.getBoundingClientRect(); if (r.top < b.top - 1 || r.bottom > b.bottom + 1) return false;
    }
    return r.height > 0 && r.top >= 0 && r.bottom <= innerHeight;
  }, sel);
}
async function check(label, fn) {
  try { await fn(); console.log(`[PASS] ${label}`); } catch (e) { console.log(`[FAIL] ${label}: ${e.message}`); failures.push(label); }
}
(async () => {
  const f = createServer();
  await new Promise(r => f.server.listen(0, '127.0.0.1', r));
  base = `http://127.0.0.1:${f.server.address().port}/`;
  browser = await chromium.launch({headless: true});
  try {
    await check('?focus=<id> selects, scrolls to and flashes the alerted card', async () => {
      const ctx = await context({viewport: {width: 1366, height: 420}});   // short: the card is below the fold without the scroll
      const page = await ctx.newPage();
      await page.goto(`${base}?desk=v2&focus=al-crit`);
      await page.waitForSelector(`${CARD}[data-focus="alert"]`, {timeout: 15000});
      assert.equal(await page.locator(`${CARD}[data-flash]`).count(), 1, 'the card flashes');
      assert.equal(await page.evaluate(() => window.MIA_DESK_V2.state.selected), 'pos:p3');
      assert.ok(await inView(page, CARD), 'the alerted card is in view');
      assert.equal(await page.locator('[data-testid="focus-note"]:not([hidden])').count(), 0, 'no "No active alerts" note');
      await ctx.close();
    });
    await check('shell-focus message from the same-origin shell (Desk already open) moves to the newest alert', async () => {
      const ctx = await context();
      const page = await ctx.newPage();
      await page.goto(`${base}__frame?src=${encodeURIComponent(`${base}?desk=v2`)}&w=1300&h=700`);
      const frame = await (await page.waitForSelector('#f')).contentFrame();
      await frame.waitForSelector('.dv-row[data-key="pos:p0"]', {timeout: 15000});
      await frame.locator('.dv-row[data-key="pos:p0"]').click();
      assert.equal(await frame.evaluate(() => window.MIA_DESK_V2.state.selected), 'pos:p0');
      assert.equal(await frame.locator('[data-focus]').count(), 0, 'nothing focused before the click');
      await page.evaluate(() => document.getElementById('f').contentWindow.postMessage({mm: 'shell-focus', v: 1, id: 'latest'}, location.origin));
      await frame.waitForSelector(`${CARD}[data-focus="alert"][data-flash]`, {timeout: 5000});
      assert.equal(await frame.evaluate(() => window.MIA_DESK_V2.state.selected), 'pos:p3');
      assert.ok(await inView(frame, CARD), 'in view inside the frame');
      await ctx.close();
    });
    await check('reduced motion: a static outline, no animation', async () => {
      const ctx = await context({reducedMotion: 'reduce'});
      const page = await ctx.newPage();
      await page.goto(`${base}?desk=v2&focus=al-crit`);
      await page.waitForSelector(`${CARD}[data-flash]`, {timeout: 15000});
      const st = await page.locator(CARD).evaluate(n => ({anim: getComputedStyle(n).animationName, shadow: getComputedStyle(n).boxShadow}));
      assert.equal(st.anim, 'none', JSON.stringify(st));
      assert.notEqual(st.shadow, 'none', JSON.stringify(st));
      await ctx.close();
    });
    await check('no active alert: "No active alerts" near the top, nothing flashes', async () => {
      const ctx = await context();
      const page = await ctx.newPage();
      await page.route('**/api/orchestrator/monitor?**', async r => {
        const resp = await r.fetch(); const j = await resp.json();
        j.alerts = [];
        await r.fulfill({response: resp, json: j});
      });
      await page.goto(`${base}?desk=v2&focus=latest`);
      await page.waitForSelector('[data-testid="focus-note"]:not([hidden])', {timeout: 15000});
      assert.equal((await page.locator('[data-testid="focus-note"]').textContent()).trim(), 'No active alerts');
      assert.equal(await page.locator('#desk-v2 [data-focus]').count(), 0);
      const top = await page.locator('[data-testid="focus-note"]').evaluate(n => n.getBoundingClientRect().top);
      assert.ok(top < 200, `note near the top (${top}px)`);
      await ctx.close();
    });
  } finally { await browser.close(); f.server.close(); }
  if (failures.length) { console.error(`FAILED ${failures.length}: ${failures.join('; ')}`); process.exit(1); }
  console.log('desk-alert-focus-ui: all passed');
})().catch(e => { console.error(e); process.exit(1); });
