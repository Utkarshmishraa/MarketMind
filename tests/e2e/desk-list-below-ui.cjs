// Owner 23 Oct ("cards are disappearing from the Desk"): live debugging showed the Ideas list draws only what is in view
// and new cards pushed the others below it, so cards looked lost. Under the list one line now says how many cards are
// shown and how many wait below. Fails on the old Desk (no such line). SIMULATED fixture, fixed clock.
// T-1401: the idea sections are Decide now, Waiting for entry and Done today; each says what waits below it.
// Run (WSL): node tests/e2e/desk-list-below-ui.cjs
const assert = require('node:assert/strict');
const {createServer, T0} = require('./desk-fixture.cjs');
const {chromium, expect} = require(process.env.PLAYWRIGHT_MODULE || '/opt/marketmind/mia/web/node_modules/@playwright/test');

(async () => {
  const f = createServer();
  await new Promise(r => f.server.listen(0, '127.0.0.1', r));
  const base = `http://127.0.0.1:${f.server.address().port}/`;
  const browser = await chromium.launch({headless: true});
  let failed = 0;
  try {
    // a short window, so the fixture's Ideas list overflows
    const ctx = await browser.newContext({viewport: {width: 1366, height: 420}, timezoneId: 'Asia/Kolkata'});
    await ctx.clock.setFixedTime(new Date(T0));
    const page = await ctx.newPage();
    await page.goto(base + '?desk=v2');
    await page.waitForFunction(() => document.querySelectorAll('[data-lane="decide"] .dv-row').length > 0, null, {timeout: 15000});
    const line = page.locator('[data-testid="list-below"]:visible').first();
    await expect(line).toBeVisible({timeout: 10000});
    const text = await line.textContent();
    const m = text.match(/^Showing (\d+) of (\d+) · (\d+) more below/);
    assert.ok(m, `"${text}"`);
    assert.equal(Number(m[1]) + Number(m[3]), Number(m[2]), `shown + below = all: "${text}"`);
    assert.ok(Number(m[3]) > 0);
    // scrolled to the end: nothing waits below, the line goes away
    await page.evaluate(() => { const l = document.querySelector('.dv-list'); l.scrollTop = l.scrollHeight; l.dispatchEvent(new Event('scroll')); });
    await expect(page.locator('[data-testid="list-below"]:visible')).toHaveCount(0, {timeout: 5000});
    console.log('[PASS] "Showing N of M · K more below" under the idea sections; gone at the end of the list');
    await ctx.close();
  } catch (e) { failed += 1; console.log('[FAIL] list-below:', e.message.split('\n')[0]); }
  finally { await browser.close(); f.server.close(); }
  console.log(failed ? `FAILED ${failed}` : 'desk-list-below-ui: all passed');
  process.exit(failed ? 1 : 0);
})();
