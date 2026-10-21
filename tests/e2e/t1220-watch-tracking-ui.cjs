// T-1220 (Liquide study 22 Oct 2026): the Desk lists the options the staged engine is tracking: still waiting
// (APPROACHING / WATCHING), triggered today and ended (entry not triggered), each with its level, since-time and age, under
// the watchlist cards; outside the watchlist window the panel still lists them. SIMULATED fixture (desk-fixture.cjs
// /__fixture/t1220), page clock fixed at 11:30 IST. Run (WSL): node tests/e2e/t1220-watch-tracking-ui.cjs. Exit 0 = passed.
const assert = require('node:assert/strict');
const {createServer, T0} = require('./desk-fixture.cjs');
const {chromium, expect} = require(process.env.PLAYWRIGHT_MODULE || '/opt/marketmind/mia/web/node_modules/@playwright/test');

let browser, base;
const failures = [];
async function open(width, height, query) {
  await fetch(`${base}__fixture/t1220?${query}`);
  const ctx = await browser.newContext({viewport: {width, height}, timezoneId: 'Asia/Kolkata'});
  await ctx.clock.setFixedTime(new Date(T0));
  const page = await ctx.newPage();
  await page.addInitScript(() => { try { localStorage.setItem('mia-dw-collapsed', '0'); } catch { /* preference only */ } });
  await page.route('**/*', r => ['127.0.0.1'].includes(new URL(r.request().url()).hostname) ? r.continue() : r.abort());
  await page.goto(`${base}?desk=v2`);
  await page.waitForSelector('.dv-row');
  await page.waitForFunction(() => window.MIA_DESK_WATCH?.payload?.() && document.querySelector('#dv-watchpanel .dw-otw'), null, {timeout: 20000});
  return {ctx, page};
}
async function unfold(page) {   // T-846: on the wide desk the cards panel sits in a fold under the list
  const toggle = page.locator('#dv-wcards-toggle');
  if (await toggle.isVisible() && (await toggle.getAttribute('aria-expanded')) === 'false') await toggle.click();
}
async function check(label, fn) {
  try { await fn(); console.log(`[PASS] ${label}`); } catch (e) { console.log(`[FAIL] ${label}: ${e.message}`); failures.push(`${label}: ${e.message}`); }
}

(async () => {
  const f = createServer();
  await new Promise(r => f.server.listen(0, '127.0.0.1', r));
  base = `http://127.0.0.1:${f.server.address().port}/`;
  browser = await chromium.launch({headless: true});
  try {
    for (const [w, h] of [[1366, 768], [1920, 1080]]) {
      await check(`${w}x${h} FUNCTIONAL: every tracked contract shows its state, level and since/age`, async () => {
        const {ctx, page} = await open(w, h, 'on=1');
        try {
          // folded, the toggle already says how many contracts are being watched
          await expect(page.locator('#dv-wcards-toggle')).toContainText('· 2 to watch');
          await unfold(page);
          const box = page.locator('[data-testid="watch-tracking"]');
          await expect(box).toBeVisible();
          await expect(box.locator('.dw-otwhead')).toHaveText('Options to watch · 2 waiting · 1 triggered · 1 ended');
          const rows = await box.locator('.dw-otwrow').evaluateAll(ns => ns.map(n => [n.dataset.state, n.querySelector('.dw-otwname').textContent,
            n.querySelector('.dw-otwwait').textContent, n.querySelector('.dw-otwage').textContent]));
          assert.deepEqual(rows, [
            ['APPROACHING', 'SIMULATED NIFTY 28 OCT 25200 CE', 'NIFTY above 25,200 (previous-day high)', '11:20 · 10 min ago'],
            ['WATCHING', 'SIMULATED SIMVBL 28 OCT 420 PE', 'SIMVBL below ₹431.25 (previous-day low)', '09:58 · 1 h 32 min ago'],
            ['TRIGGERED', 'SIMULATED SIMHUL 28 OCT 1860 PE', 'entry ₹31.50 traded · open', '10:24 · 1 h 6 min ago'],
            ['ENTRY NOT TRIGGERED', 'SIMULATED SIMBJF 28 OCT 1720 PE', 'entry ₹20.00 did not trade before the cut-off', '11:00 · 30 min ago']]);
          assert.match(await box.locator('.dw-otwrow').first().getAttribute('title'), /staged engine · APPROACHING · kite/);   // the source
          assert.match(await box.locator('.dw-otwhead').getAttribute('title'), /Information only: nothing here approves or places an order/);
        } finally { await ctx.close(); }
      });
      await check(`${w}x${h} UX: one compact entry per contract (contract + age, then state + level), waiting stands out, ended is muted, nothing clipped`, async () => {
        const {ctx, page} = await open(w, h, 'on=1');
        try {
          await unfold(page);
          await page.evaluate(() => document.querySelector('[data-testid="watch-tracking"]').scrollIntoView({block: 'nearest'}));   // repainted on polls: no element handle
          const geo = await page.evaluate(() => {
            const rows = [...document.querySelectorAll('.dw-otwrow')];
            const tone = n => getComputedStyle(n.querySelector('.dw-otwstate')).color;
            const cut = rows.flatMap(r => [...r.children].filter(c => c.scrollWidth > c.clientWidth + 1).map(c => `${r.dataset.state}:${c.className}`));
            // the list scrolls inside its own box: every row is reachable there, inside the viewport
            const vis = rows.map(r => { r.scrollIntoView({block: 'nearest'}); const b = r.getBoundingClientRect(); return b.width > 0 && b.left >= 0 && b.right <= innerWidth + 1 && b.top >= 0 && b.bottom <= innerHeight + 1 && b.bottom <= document.querySelector('.dw-otwlist').getBoundingClientRect().bottom + 1; });
            return {heights: rows.map(r => Math.round(r.getBoundingClientRect().height)), cut, vis, act: tone(rows[0]), watching: tone(rows[1]), up: tone(rows[2]), ended: getComputedStyle(rows[3]).color,
              base: getComputedStyle(rows[1]).color, hscroll: document.scrollingElement.scrollWidth > innerWidth};
          });
          assert.ok(geo.heights.every(v => v >= 32 && v <= 72), `two lines; a long SIMULATED name or level wraps to at most four ${JSON.stringify(geo.heights)}`);
          assert.deepEqual(geo.cut, [], 'state, contract, level and age are never cut off');
          assert.ok(geo.vis.every(Boolean), `rows inside the viewport ${JSON.stringify(geo.vis)}`);
          assert.notEqual(geo.act, geo.watching, 'APPROACHING is toned as the one to look at');
          assert.notEqual(geo.up, geo.watching, 'TRIGGERED has its own tone');
          assert.notEqual(geo.ended, geo.base, 'an ended row is muted');
          assert.equal(geo.hscroll, false);
        } finally { await ctx.close(); }
      });
    }
    await check('1366x768 FUNCTIONAL: outside the watchlist window the panel lists the tracked contracts only', async () => {
      const {ctx, page} = await open(1366, 768, 'on=1&window=closed');
      try {
        await unfold(page);
        await expect(page.locator('#dv-watchpanel')).toBeVisible();
        await expect(page.locator('#dv-watchpanel .dw-head strong')).toHaveText('Options to watch');
        await expect(page.locator('#dv-watchpanel .dw-row')).toHaveCount(0);
        await expect(page.locator('#dv-watchpanel .dw-empty')).toHaveCount(0);
        await expect(page.locator('[data-testid="watch-tracking"] .dw-otwrow')).toHaveCount(4);
      } finally { await ctx.close(); }
    });
  } finally {
    await fetch(`${base}__fixture/t1220?on=0`);
    await browser.close();
    f.server.close();
  }
  if (failures.length) { console.error(`${failures.length} failure(s)`); process.exit(1); }
  console.log('t1220-watch-tracking-ui: all passed');
  process.exit(0);
})().catch(e => { console.error(e); process.exit(1); });
