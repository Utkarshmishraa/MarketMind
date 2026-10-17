// T-978 (owner 17 Oct 2026): the night backtest run did not finish (the laptop slept; no wake task), so the Desk status
// strip warns that the backtest results are old instead of treating them as current. SIMULATED fixture (desk-fixture.cjs
// /__fixture/backtest), page clock fixed at 11:30 IST. Run (WSL): node tests/e2e/t978-backtest-freshness-ui.cjs. Exit 0 = passed.
const assert = require('node:assert/strict');
const {createServer, T0} = require('./desk-fixture.cjs');
const {chromium, expect} = require(process.env.PLAYWRIGHT_MODULE || '/opt/marketmind/mia/athena/app/client/node_modules/@playwright/test');

let browser, base;
const failures = [];
async function open(width, height, state) {
  await fetch(`${base}__fixture/backtest?state=${state}`);
  const ctx = await browser.newContext({viewport: {width, height}, timezoneId: 'Asia/Kolkata'});
  await ctx.clock.setFixedTime(new Date(T0));
  const page = await ctx.newPage();
  await page.route('**/*', r => ['127.0.0.1'].includes(new URL(r.request().url()).hostname) ? r.continue() : r.abort());
  const policy = page.waitForResponse(r => r.url().includes('/api/orchestrator/desk/day-policy'));
  await page.goto(`${base}?desk=v2`);
  await page.waitForSelector('.dv-row');
  await policy;
  await page.evaluate(() => window.MIA_DESK_V2.render(true));
  return {ctx, page};
}
// the desk's own poll of the day policy, then a render (the page clock is frozen, so no timer would fire it)
async function refreshPolicy(page) {
  await Promise.all([page.waitForResponse(r => r.url().includes('/api/orchestrator/desk/day-policy')),
    page.evaluate(() => window.MIA_DESK_POLL.refreshNow('/api/orchestrator/desk/day-policy'))]);
  await page.evaluate(() => window.MIA_DESK_V2.render(true));
}
async function check(label, fn) {
  try { await fn(); console.log(`[PASS] ${label}`); } catch (e) { console.log(`[FAIL] ${label}: ${e.message}`); failures.push(`${label}: ${e.message}`); }
}
const stripRows = page => page.evaluate(() => {
  const strip = document.querySelector('.dv-strip');
  // items of one row overlap vertically; a wrapped item starts below the bottom of the first row's items
  const boxes = [...strip.children].filter(n => n.offsetWidth && n.offsetHeight).map(n => n.getBoundingClientRect());
  const firstBottom = Math.min(...boxes.map(r => r.bottom));
  const wrapped = boxes.filter(r => r.top >= firstBottom - 1).length;
  return {rows: wrapped ? 2 : 1, wrapped, height: Math.round(strip.getBoundingClientRect().height)};
});

(async () => {
  const f = createServer();
  await new Promise(r => f.server.listen(0, '127.0.0.1', r));
  base = `http://127.0.0.1:${f.server.address().port}/`;
  browser = await chromium.launch({headless: true});
  try {
    for (const [w, h] of [[1366, 768], [1920, 1080]]) {
      await check(`${w}x${h} FUNCTIONAL: stale results show the warning with the date and the reason`, async () => {
        const {ctx, page} = await open(w, h, 'STALE');
        try {
          const pill = page.locator('[data-testid="backtest-freshness"]');
          await expect(pill).toBeVisible();
          await expect(pill).toContainText('Backtest results from 15 Oct');
          await expect(pill).toContainText('not current');
          const title = await pill.getAttribute('title');
          assert.match(title, /^Backtest results are from Thu 15 Oct 2026; last night's run did not finish/);
          assert.equal(await pill.getAttribute('data-tone'), 'warn');
        } finally { await ctx.close(); }
      });
      await check(`${w}x${h} UX: the warning sits in the status strip and the strip stays one row`, async () => {
        const {ctx, page} = await open(w, h, 'CURRENT');
        try {
          const pill = page.locator('[data-testid="backtest-freshness"]');
          await expect(pill).toBeHidden();                                   // current results: no warning, no noise
          const before = await stripRows(page);
          if (process.env.T978_SHOTS) await page.screenshot({path: `${process.env.T978_SHOTS}/t978-strip-${w}-current.png`, clip: {x: 0, y: 0, width: w, height: 60}});
          await fetch(`${base}__fixture/backtest?state=STALE`);             // the next day-policy answer is stale
          await refreshPolicy(page);
          await expect(pill).toBeVisible();                                  // the same page now warns
          const after = await stripRows(page);
          assert.equal(after.rows, 1, JSON.stringify(after));
          assert.equal(after.height, before.height, `strip height ${before.height} -> ${after.height}`);
          const fit = await page.evaluate(() => {
            const s = document.querySelector('.dv-strip').getBoundingClientRect(), n = document.querySelector('.dv-strip [data-testid="backtest-freshness"]');
            const r = n.getBoundingClientRect();
            return {inside: r.left >= s.left - 1 && r.right <= s.right + 1 && r.right <= innerWidth, clipped: n.scrollWidth > n.clientWidth + 1, r: [r.left, r.right], s: [s.left, s.right]};
          });
          assert.ok(fit.inside && !fit.clipped, JSON.stringify(fit));        // readable, not cut off
          if (process.env.T978_SHOTS) await page.screenshot({path: `${process.env.T978_SHOTS}/t978-strip-${w}.png`, clip: {x: 0, y: 0, width: w, height: 60}});
        } finally { await ctx.close(); }
      });
    }
    await check('1366x768 FUNCTIONAL: no gate cache says unavailable, never current', async () => {
      const {ctx, page} = await open(1366, 768, 'UNAVAILABLE');
      try {
        const pill = page.locator('[data-testid="backtest-freshness"]');
        await expect(pill).toBeVisible();
        await expect(pill).toContainText('Backtest results unavailable');
        assert.match(await pill.getAttribute('title'), /not current/);
      } finally { await ctx.close(); }
    });
  } finally {
    await browser.close();
    f.server.close();
  }
  if (failures.length) { console.error(`${failures.length} failure(s)`); process.exit(1); }
  console.log('t978-backtest-freshness-ui: all passed');
  process.exit(0);
})().catch(e => { console.error(e); process.exit(1); });
