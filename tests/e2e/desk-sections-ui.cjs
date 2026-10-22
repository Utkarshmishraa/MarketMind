// T-1341 / T-1334 (owner 22 Oct 2026 ~14:00: "we should put chase alert and decide one in one section and hard to exit in
// another folded by default and watchlist can stay open instead"). SIMULATED fixture only (desk-fixture.cjs, page clock
// fixed at 11:30 IST), real browser clicks. A thin-only entry alert (server hard_to_exit.entry_alert, T-1334) sits in its
// own 'Hard to exit' section, folded by default, whose header shows the count and the newest time; a chase card stays in
// To decide with the actionable entries; the Watchlist cards are open by default; each fold is remembered per viewer.
// Fails on the old Desk (no hardexit lane: the thin card was a GATE BLOCK row in To decide; Watchlist folded).
// Run (WSL): node tests/e2e/desk-sections-ui.cjs
const assert = require('node:assert/strict');
const {createServer, T0} = require('./desk-fixture.cjs');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || '/opt/marketmind/mia/web/node_modules/@playwright/test');
const iso = minAgo => new Date(T0 - minAgo * 60000).toISOString();
let browser, base;
const failures = [];
async function check(label, fn) {
  try { await fn(); console.log(`[PASS] ${label}`); } catch (e) { console.log(`[FAIL] ${label}: ${e.message}`); failures.push(label); }
}
// the fixture's /monitor plus one thin-only entry alert (as monitor._monitor_finish sends it) and one chase card
async function withCards(page) {
  await page.route('**/api/orchestrator/monitor?**', async route => {
    const resp = await route.fetch(); const body = await resp.json();
    const base = body.queue.items[1];
    const thin = {...base, event_id: 'thin1341', title: 'SIMULATED THIN', event_at: iso(4),
      payload: {...base.payload, idea_id: 'i-thin1341', contract: {...base.payload.contract, tradingsymbol: 'NIFTY26OCT24900CE', display_name: 'NIFTY OCT 24900 CE'}},
      hard_to_exit: {code: 'LIQUIDITY_THIN', verdict: 'THIN', line: 'hard to exit: volume 2 lots below minimum 100', entry_alert: true},
      risk_gate: {verdict: 'BLOCK', checks: [{name: 'option_volume', label: 'Option volume', status: 'FAIL', limit: 100, unit: 'lots'}], reasons: ['Option volume: volume 2 lots vs minimum 100']},
      approval: {state: 'OVERRIDE', never: [], min_override_chars: 10},
      liquidity: {verdict: 'THIN', bid: 99.5, ask: 100.5, as_of: iso(0.05), lot_size: 65, spread_pct: 1, volume_lots: 2, oi_lots: 900, reasons: ['volume 2 lots below minimum 100']}};
    const chase = {...base, event_id: 'chase1341', title: 'SIMULATED CHASE', event_at: iso(3),
      payload: {...base.payload, idea_id: 'i-chase1341', contract: {...base.payload.contract, tradingsymbol: 'NIFTY26OCT24950CE', display_name: 'NIFTY OCT 24950 CE'}},
      liquidity: {verdict: 'OK', bid: 111.5, ask: 112, as_of: iso(0.05), lot_size: 65, spread_pct: 0.4, volume_lots: 480, oi_lots: 5200}};
    body.queue.items = [...body.queue.items, thin, chase];
    await route.fulfill({response: resp, json: body});
  });
}
async function open(ctx, storage) {
  const page = await ctx.newPage();
  if (storage) await page.addInitScript(s => { for (const [k, v] of Object.entries(s)) localStorage.setItem(k, v); }, storage);
  await withCards(page);
  await page.goto(`${base}?desk=v2`);
  await page.waitForSelector('.dv-lane[data-lane="hardexit"] .dv-lanetitle', {state: 'attached', timeout: 15000});
  await page.waitForFunction(() => /newest/.test(document.querySelector('.dv-lane[data-lane="hardexit"] .dv-lanetitle')?.textContent || ''), null, {timeout: 15000});
  return page;
}
async function context(width = 1366, height = 768) {
  const ctx = await browser.newContext({viewport: {width, height}, timezoneId: 'Asia/Kolkata'});
  await ctx.clock.setFixedTime(new Date(T0));
  return ctx;
}
(async () => {
  const f = createServer();
  await new Promise(r => f.server.listen(0, '127.0.0.1', r));
  base = `http://127.0.0.1:${f.server.address().port}/`;
  browser = await chromium.launch({headless: true});
  try {
    await check('default folds: Hard to exit folded with its count and newest time, To decide and Watchlist open', async () => {
      const ctx = await context();
      const page = await open(ctx);
      const hard = page.locator('.dv-lane[data-lane="hardexit"]');
      assert.equal(await hard.getAttribute('data-folded'), '1', 'Hard to exit starts folded');
      assert.equal(await hard.locator('.dv-row').evaluateAll(ns => ns.filter(n => n.offsetHeight).length), 0, 'its rows are hidden while folded');
      assert.equal((await hard.locator('.dv-lanehead .num').textContent()).trim(), '1', 'the header counts it');
      assert.match(await hard.locator('.dv-lanetitle').textContent(), /^Hard to exit · thin quote · newest 11:26$/);
      assert.equal(await page.locator('.dv-lane[data-lane="approve"]').getAttribute('data-folded'), null, 'To decide does not fold');
      const wcards = page.locator('#dv-wcards-toggle');
      await wcards.waitFor({timeout: 10000});
      assert.equal(await wcards.getAttribute('aria-expanded'), 'true', 'old Desk: the Watchlist cards started folded');
      await ctx.close();
    });
    await check('a thin-only card lands in Hard to exit (HARD TO EXIT, reason to approve); a chase card stays in To decide', async () => {
      const ctx = await context();
      const page = await open(ctx);
      const hard = page.locator('.dv-lane[data-lane="hardexit"]');
      assert.equal(await page.locator('.dv-lane[data-lane="approve"] .dv-row[data-key="q:thin1341"]').count(), 0, 'not mixed into To decide');
      await hard.locator('.dv-lanefold').click();
      const thin = hard.locator('.dv-row[data-key="q:thin1341"]');
      await thin.waitFor({state: 'visible', timeout: 5000});
      assert.match(await thin.textContent(), /HARD TO EXIT/);
      assert.doesNotMatch(await thin.textContent(), /GATE BLOCK/);
      const chase = page.locator('.dv-lane[data-lane="approve"] .dv-row[data-key="q:chase1341"]');
      assert.equal(await chase.count(), 1, 'the chase card is in To decide');
      assert.match(await chase.textContent(), /CHASE/);
      await thin.click();
      await page.waitForFunction(() => document.querySelector('.dv-case')?.dataset.case === 'q:thin1341');
      assert.ok(await page.locator('.dv-case button', {hasText: /write a reason/}).count() > 0, 'approve still asks for the written reason');
      await ctx.close();
    });
    await check('each fold is remembered on this browser (Hard to exit opened, Watchlist folded)', async () => {
      const ctx = await context();
      let page = await open(ctx);
      await page.locator('.dv-lane[data-lane="hardexit"] .dv-lanefold').click();
      await page.locator('#dv-wcards-toggle').click();
      await page.waitForFunction(() => document.querySelector('#dv-wcards-toggle')?.getAttribute('aria-expanded') === 'false');
      await page.close();
      page = await open(ctx);
      assert.equal(await page.locator('.dv-lane[data-lane="hardexit"]').getAttribute('data-folded'), '0');
      await page.locator('#dv-wcards-toggle').waitFor({timeout: 10000});
      assert.equal(await page.locator('#dv-wcards-toggle').getAttribute('aria-expanded'), 'false');
      await ctx.close();
    });
    await check('phone width: Hard to exit is folded there too and its toggle works', async () => {
      const ctx = await context(390, 844);
      const page = await open(ctx);
      const hard = page.locator('.dv-lane[data-lane="hardexit"]');
      assert.equal(await hard.getAttribute('data-folded'), '1');
      await page.locator('button', {hasText: /^Ideas \d+$/}).click();   // the phone's Ideas tab holds To decide and Hard to exit
      await hard.locator('.dv-lanefold').click();
      await hard.locator('.dv-row[data-key="q:thin1341"]').waitFor({state: 'visible', timeout: 5000});
      const sizes = await page.evaluate(() => [...document.querySelectorAll('.dv-lane[data-lane="hardexit"] .dv-lanetitle, .dv-lane[data-lane="hardexit"] .dv-lanefold')].map(n => parseFloat(getComputedStyle(n).fontSize)));
      assert.ok(sizes.every(s => [12, 14, 16, 20].includes(s)), `type scale 12/14/16/20: ${sizes}`);
      assert.ok(await page.evaluate(() => document.scrollingElement.scrollWidth <= innerWidth + 1), 'no sideways scroll');
      await ctx.close();
    });
  } finally { await browser.close(); f.server.close(); }
  if (failures.length) { console.error(`FAILED ${failures.length}: ${failures.join('; ')}`); process.exit(1); }
  console.log('desk-sections-ui: all passed');
})().catch(e => { console.error(e); process.exit(1); });
