// Owner 22 Oct 10:05: the Desk list's lane titles (MY TRADES, TO DECIDE, WATCHING, ENDED) were "too light shade to
// read" (12 px in the dim grey, 6.6:1). SIMULATED fixture. They now use the main text colour at 13 px: contrast >= 9:1
// in both themes. Fails on the old Desk. Run (WSL): node tests/e2e/desk-lanehead-contrast-ui.cjs
const assert = require('node:assert/strict');
const {createServer, T0} = require('./desk-fixture.cjs');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || '/opt/marketmind/mia/web/node_modules/@playwright/test');
(async () => {
  const f = createServer();
  await new Promise(r => f.server.listen(0, '127.0.0.1', r));
  const base = `http://127.0.0.1:${f.server.address().port}/`;
  const browser = await chromium.launch({headless: true});
  let failed = 0;
  try {
    for (const scheme of ['dark', 'light']) {
      const ctx = await browser.newContext({viewport: {width: 1366, height: 768}, colorScheme: scheme, timezoneId: 'Asia/Kolkata'});
      await ctx.clock.setFixedTime(new Date(T0));
      const page = await ctx.newPage();
      await page.goto(`${base}?desk=v2`);
      await page.waitForSelector('.dv-lanehead', {timeout: 15000});
      const heads = await page.$$eval('.dv-lanehead', nodes => nodes.filter(n => n.offsetParent).map(n => {
        const lum = c => { const v = c.match(/\d+(\.\d+)?/g).slice(0, 3).map(Number).map(x => { x /= 255; return x <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4; }); return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]; };
        let bgNode = n; let bg = getComputedStyle(n).backgroundColor;
        while (bg === 'rgba(0, 0, 0, 0)' && bgNode.parentElement) { bgNode = bgNode.parentElement; bg = getComputedStyle(bgNode).backgroundColor; }
        const a = lum(getComputedStyle(n).color), b = lum(bg);
        return {text: n.textContent.trim().slice(0, 24), ratio: (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05), size: parseFloat(getComputedStyle(n).fontSize)};
      }));
      try {
        assert.ok(heads.length >= 3, 'lane titles rendered');
        for (const h of heads) {
          assert.ok(h.ratio >= 9, `${scheme}: "${h.text}" contrast ${h.ratio.toFixed(2)}:1 < 9:1`);
          assert.ok(h.size >= 12, `${scheme}: "${h.text}" is ${h.size}px`);   // T-1401: section heads are the template's 12 px line (layout budget), on the type scale
        }
        console.log(`[PASS] ${scheme}: ${heads.length} lane titles readable (min ${Math.min(...heads.map(h => h.ratio)).toFixed(1)}:1)`);
      } catch (e) { failed += 1; console.log(`[FAIL] ${e.message}`); }
      await ctx.close();
    }
  } finally { await browser.close(); f.server.close(); }
  if (failed) process.exit(1);
  console.log('ALL PASSED');
})();
