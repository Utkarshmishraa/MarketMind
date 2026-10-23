// T-1448 (owner 23 Oct): the morning NIFTY plan left the Desk when its 09:30 row lapsed at 15:40 (it leaves the watch
// lane by rule). The NIFTY side KPI's drawer shows the premarket-plan session_plan: bias, set time, status, levels,
// contracts and the last sessions. SIMULATED fixture only (desk-fixture.cjs), page clock fixed. Fails on the old Desk.
// Run (WSL): node tests/e2e/desk-nifty-plan-ui.cjs
const assert = require('node:assert/strict');
const {createServer, T0, istAt} = require('./desk-fixture.cjs');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || '/opt/marketmind/mia/web/node_modules/@playwright/test');
let browser, base;
const failures = [];
async function check(label, fn) {
  try { await fn(); console.log(`[PASS] ${label}`); } catch (e) { console.log(`[FAIL] ${label}: ${e.message}`); failures.push(label); }
}
async function openDrawer(at) {
  const ctx = await browser.newContext({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});
  await ctx.clock.setFixedTime(new Date(at));
  const page = await ctx.newPage();
  await page.goto(`${base}?desk=v2`);
  await page.waitForSelector('.ui-kpis[data-kpi-ready="true"]', {timeout: 15000});
  await page.locator('.ui-kpi[data-kpi="nifty"]').click();
  // the plan poll answered (before it, the box says the plan has no session plan yet)
  await page.waitForFunction(() => {
    const b = document.querySelector('.ui-drawer[data-open="true"] [data-testid="desk-nifty-plan"]');
    return Boolean(b && b.querySelector('dl') && !b.textContent.includes('has no session plan'));
  }, null, {timeout: 8000});
  return {ctx, page, box: page.locator('.ui-drawer [data-testid="desk-nifty-plan"]')};
}
(async () => {
  const f = createServer();
  await new Promise(r => f.server.listen(0, '127.0.0.1', r));
  base = `http://127.0.0.1:${f.server.address().port}/`;
  browser = await chromium.launch({headless: true});
  const state = s => fetch(`${base}__fixture/sessionplan?state=${s}`);
  try {
    await check('11:30: the drawer shows the plan set 09:30, its window, levels, contract and history', async () => {
      await state('PENDING');
      const {ctx, page, box} = await openDrawer(T0);
      assert.equal((await box.getByTestId('desk-nifty-plan-set').textContent()).trim(), '09:30 IST');
      assert.equal((await box.getByTestId('desk-nifty-plan-status').textContent()).trim(), 'window open until 15:40');
      const text = await box.textContent();
      assert.match(text, /Bullish above25,210\.5 → 25,260 → 25,300/);
      assert.match(text, /Bearish below25,080 → 25,030 → 24,990/);
      assert.match(text, /SIMULATED NIFTY 25200 CE \(lot 65\)/);
      assert.ok(!/STALE/.test(text), 'a fresh bias has no age');
      assert.match(await box.getByTestId('desk-nifty-plan-history').textContent(), /2026-10-01 · set 09:30 · above 25,120 · below 24,990 · closed 15:40/);
      await ctx.close();
    });
    await check('15:50: after the window closed the plan stays with "window closed 15:40" and a stale bias says its age', async () => {
      await state('LAPSED');
      const {ctx, page, box} = await openDrawer(istAt('15:50'));
      assert.equal((await box.getByTestId('desk-nifty-plan-status').textContent()).trim(), 'window closed 15:40');
      const text = await box.textContent();
      assert.match(text, /25,210\.5/);
      assert.match(text, /TREND_UP · as of 13:50 · STALE · 2 h/);
      await ctx.close();
    });
    await check('no plan yet: UNAVAILABLE with the service reason', async () => {
      await state('UNAVAILABLE');
      const {ctx, page, box} = await openDrawer(T0);
      assert.match(await box.textContent(), /UNAVAILABLE \(no NIFTY plan recorded today yet \(SIMULATED\)\)/);
      await ctx.close();
    });
  } finally {
    await state('PENDING').catch(() => {});
    await browser.close();
    f.server.close();
  }
  if (failures.length) { console.log(`FAILED ${failures.length}`); process.exit(1); }
  console.log('ALL PASSED');
})();
