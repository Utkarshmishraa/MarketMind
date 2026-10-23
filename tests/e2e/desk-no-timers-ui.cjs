// T-1445 (owner 23 Oct evening: "each card is showing some timer, we dont want timer running everywhere"). SIMULATED fixture
// (desk-fixture.cjs), page clock fixed. The rule on the Desk:
//  1. a fresh card shows no age chip and no "N s" counter anywhere on a card; the exact time is a tooltip;
//  2. a stale card shows a coarse chip, 'STALE' with whole minutes (never seconds);
//  3. ONE 'Updated HH:MM' in the Desk header (the tools line).
// Fails on the old code (ticket chip '● 3 s', list/case premium '… · 3 s · ask', no Updated note).
// Run (WSL): node tests/e2e/desk-no-timers-ui.cjs
const assert = require('node:assert/strict');
const http = require('node:http');
const {createServer, T0} = require('./desk-fixture.cjs');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || '/opt/marketmind/mia/web/node_modules/@playwright/test');
let browser, base;
const failures = [];
const SECONDS = /(^|[^\w.])\d+\s?s(\b|$)(?!\w)| s ago\b/;   // "3 s", "12s", "45 s ago"
async function check(label, fn) {
  try { await fn(); console.log(`[PASS] ${label}`); } catch (e) { console.log(`[FAIL] ${label}: ${e.message}`); failures.push(label); }
}
const get = p => new Promise(r => http.get(base + p.replace(/^\//, ''), res => { res.resume(); res.on('end', r); }));
async function open(vp) {
  const ctx = await browser.newContext({viewport: vp, timezoneId: 'Asia/Kolkata'});
  await ctx.clock.setFixedTime(new Date(T0));
  const page = await ctx.newPage();
  await page.goto(`${base}?desk=v2`, {waitUntil: 'domcontentloaded'});
  await page.waitForSelector('#desk-v2 .dv-row', {timeout: 30000});
  return {ctx, page};
}
const cardTexts = page => page.evaluate(() => [...document.querySelectorAll('#desk-v2 .dv-row, #desk-v2 .dv-ticket, #desk-v2 .dv-factcard')].filter(n => n.offsetParent !== null).map(n => n.textContent.replace(/\s+/g, ' ').trim()));
(async () => {
  const f = createServer();
  await new Promise(r => f.server.listen(0, '127.0.0.1', r));
  base = `http://127.0.0.1:${f.server.address().port}/`;
  browser = await chromium.launch({headless: true});
  try {
    for (const vp of [{width: 1366, height: 768}, {width: 1920, height: 1080}]) {
      await check(`${vp.width}: fresh cards have no age chip and no seconds counter; one "Updated HH:MM" in the header`, async () => {
        const {ctx, page} = await open(vp);
        for (const key of ['q:25100', 'pos:p3']) {
          await page.evaluate(k => window.MIA_DESK_V2.select(k), key);
          await page.waitForSelector('.dv-ticket');
          assert.equal(await page.locator('.dv-ticket .dv-age:not([hidden])').count(), 0, `${key}: no visible age chip on a fresh card`);
          assert.match(await page.locator('.dv-ticket .dv-age').first().getAttribute('title'), /Quote of \d\d:\d\d/, `${key}: the exact time is the tooltip`);
        }
        const bad = (await cardTexts(page)).filter(t => SECONDS.test(t));
        assert.deepEqual(bad.map(t => t.slice(0, 160)), [], 'no "N s" counter or "N s ago" text on a card');
        const upd = page.locator('[data-testid="desk-updated"]');
        assert.equal(await upd.count(), 1, 'one Updated note');
        assert.match(await upd.textContent(), /^Updated \d\d:\d\d$/);
        assert.equal(await page.locator('.dv-tools [data-testid="desk-updated"]').count(), 1, 'it sits in the Desk header (tools line)');
        await ctx.close();
      });
    }
    await check('a stale card shows STALE with whole minutes, never seconds', async () => {
      await get('/__fixture/t589?on=1');
      try {
        const {ctx, page} = await open({width: 1366, height: 768});
        await page.evaluate(() => window.MIA_DESK_V2.select('pos:p3'));
        await page.waitForSelector('.dv-ticket');
        const chip = page.locator('.dv-ticket .dv-age:not([hidden])');
        assert.equal(await chip.count(), 1, 'the stale card shows its chip');
        assert.match(await chip.textContent(), /STALE · \d+ min/, await chip.textContent());
        assert.doesNotMatch(await chip.textContent(), /\d+ ?s\b(?!\w)/, 'no seconds');
        await ctx.close();
      } finally { await get('/__fixture/t589?on=0'); }
    });
  } finally {
    await browser.close();
    f.server.close();
  }
  if (failures.length) { console.log(`FAILED ${failures.length}`); process.exit(1); }
  console.log('ALL PASSED');
})();
