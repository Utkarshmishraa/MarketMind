// T-1280 (live 22 Oct 07:37): the NIFTY context panel stayed open over the case file after Esc and after a click on a
// row; only its own button closed it. SIMULATED fixture only (desk-fixture.cjs, page clock fixed). Esc and a click
// outside the context line / panel close it; focus returns to the toggle. Fails on the old Desk.
// Run (WSL): node tests/e2e/desk-ctx-close-ui.cjs
const assert = require('node:assert/strict');
const {createServer, T0} = require('./desk-fixture.cjs');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || '/opt/marketmind/mia/web/node_modules/@playwright/test');
let browser, base;
const failures = [];
async function check(label, fn) {
  try { await fn(); console.log(`[PASS] ${label}`); } catch (e) { console.log(`[FAIL] ${label}: ${e.message}`); failures.push(label); }
}
async function openDesk() {
  const ctx = await browser.newContext({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});
  await ctx.clock.setFixedTime(new Date(T0));
  const page = await ctx.newPage();
  await page.goto(`${base}?desk=v2`);
  // T-1401: the NIFTY context is the NIFTY side KPI's drawer
  await page.waitForSelector('.ui-kpis[data-kpi-ready="true"]', {timeout: 15000});
  await page.locator('.ui-kpi[data-kpi="nifty"]').click();
  await page.waitForSelector('.ui-drawer[data-open="true"] #dv-ctxpanel', {timeout: 5000});
  return {ctx, page};
}
(async () => {
  const f = createServer();
  await new Promise(r => f.server.listen(0, '127.0.0.1', r));
  base = `http://127.0.0.1:${f.server.address().port}/`;
  browser = await chromium.launch({headless: true});
  try {
    await check('Esc closes the NIFTY context panel and returns focus to its toggle', async () => {
      const {ctx, page} = await openDesk();
      await page.keyboard.press('Escape');
      await page.waitForSelector('.ui-drawer[data-open="false"]', {state: 'attached', timeout: 3000});
      assert.equal(await page.locator('.ui-drawer #dv-ctxpanel').count(), 0);
      assert.ok(await page.evaluate(() => document.activeElement?.dataset?.kpi === 'nifty'), 'focus back on the NIFTY side KPI');
      await ctx.close();
    });
    await check('a click on a Desk row closes the panel', async () => {
      const {ctx, page} = await openDesk();
      await page.locator('.dv-row').first().click({force: true});
      await page.waitForSelector('.ui-drawer[data-open="false"]', {state: 'attached', timeout: 3000});
      await ctx.close();
    });
    await check('a click inside the panel keeps it open', async () => {
      const {ctx, page} = await openDesk();
      await page.locator('.ui-drawer .dv-ctxline').click();
      assert.equal(await page.locator('.ui-drawer[data-open="true"] #dv-ctxpanel').count(), 1);
      await ctx.close();
    });
  } finally {
    await browser.close();
    f.server.close();
  }
  if (failures.length) { console.log(`FAILED ${failures.length}`); process.exit(1); }
  console.log('ALL PASSED');
})();
