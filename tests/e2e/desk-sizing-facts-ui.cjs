// T-1120 (owner approved 23 Oct 23:10): an entry card's Risk card shows the server's one plain line of account facts
// (item.sizing.entry_facts.text: 1 lot cost · loss at stop per lot · Kite cash covers N lots · charges per lot · worst case
// per lot), a held-by-backtest card included; "unknown: <reason>" only when the server sent no sizing block (what the old
// server sent for every HELD_BACKTEST card). Facts only, never a size to take. Fails on the old Desk (no such line).
// SIMULATED fixture (desk-fixture.cjs), clock fixed, 1366x768.
// Run (WSL): node tests/e2e/desk-sizing-facts-ui.cjs
const assert = require('node:assert/strict');
const {createServer, T0} = require('./desk-fixture.cjs');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || '/opt/marketmind/mia/web/node_modules/@playwright/test');
const LINE = '1 lot costs ₹6,500 (premium ₹100.00 × lot size 65) · loss at stop ₹1,300 per lot · your Kite cash ₹2,85,000 covers 43 lots · charges per lot ₹62.70 · worst case per lot ₹6,512';
const FACTS = {unit: 'lot', lot_size: 65, one_lot_cost: 6500, loss_at_stop_per_lot: 1300, kite_cash: 285000, lots_cash_covers: 43,
  charges_per_lot: 62.7, worst_case_per_lot: 6512.4, unknown: {}, information_only: true, text: LINE};
let browser, base;
const failures = [];
async function check(label, fn) {
  try { await fn(); console.log(`[PASS] ${label}`); } catch (e) { console.log(`[FAIL] ${label}: ${e.message}`); failures.push(label); }
}
// the held card 25250 as the server sends its case-file read: with entry_facts (new server) or without sizing (old server)
async function openHeld(detail) {
  const ctx = await browser.newContext({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});
  await ctx.clock.setFixedTime(new Date(T0));
  const page = await ctx.newPage();
  await page.route(u => u.pathname.endsWith('/api/orchestrator/monitor'), async route => {
    const body = await (await route.fetch()).json();
    for (const i of body.queue?.held || []) i.status = 'HELD_BACKTEST';
    return route.fulfill({json: body});
  });
  await page.route(u => /\/api\/orchestrator\/inbox\/25250$/.test(u.pathname), async route => {
    const item = await (await route.fetch()).json();
    return route.fulfill({json: {mode: 'LIVE', view: 'full', item: detail({...item, status: 'HELD_BACKTEST'})}});
  });
  await page.goto(`${base}?desk=v2`, {waitUntil: 'domcontentloaded'});
  await page.waitForSelector('#desk-v2 .dv-row', {timeout: 30000});
  await page.evaluate(() => window.MIA_DESK_V2.select('q:25250'));
  const row = page.locator('.dv-factcard[data-step="risk"] .dv-frow[data-key="Sizing facts"] dd');
  await row.waitFor({state: 'attached', timeout: 10000});
  return {ctx, page, row};
}
(async () => {
  const f = createServer();
  await new Promise(r => f.server.listen(0, '127.0.0.1', r));
  base = `http://127.0.0.1:${f.server.address().port}/`;
  browser = await chromium.launch({headless: true});
  try {
    await check('a held option card shows the server facts line (cost, loss at stop, cash covers N lots, charges, worst case)', async () => {
      const {ctx, page, row} = await openHeld(item => ({...item, sizing: {...item.sizing, entry_facts: FACTS}}));
      assert.equal(await row.getAttribute('title'), LINE, 'the full facts line, as the server sent it');
      // T-1512: one fact row per fact, each whole (no 12-word cut), the cost of one lot first
      const rows = await page.locator('.dv-factcard[data-step="risk"] .dv-frow[data-key^="Sizing facts"]').evaluateAll(ns => ns.map(n => [n.querySelector('dt').textContent, n.querySelector('dd').textContent, n.querySelector('dd').dataset.tone]));
      assert.deepEqual(rows.map(([k, v]) => `${k} | ${v}`), ['Cost of 1 lot | ₹6,500 (premium ₹100.00 × lot size 65)', 'Loss at stop | ₹1,300 per lot',
        'Kite cash | ₹2,85,000 covers 43 lots', 'Charges per lot | ₹62.70', 'Worst case per lot | ₹6,512'], JSON.stringify(rows));
      assert.ok(rows.every(([, , t]) => t === 'calm'), 'every fact known: no warning tone');
      const card = await page.locator('.dv-factcard[data-step="risk"]').textContent();
      assert.doesNotMatch(card, /no server sizing/, card);
      assert.doesNotMatch(LINE, /suggest|recommend|you should/i);   // facts, never a size to take (D-006)
      await ctx.close();
    });
    await check('no sizing block from the server: one "unknown: <reason>" line in the warning tone, no invented figures', async () => {
      const {ctx, row} = await openHeld(item => { const out = {...item}; delete out.sizing; return out; });
      const text = await row.getAttribute('title') || await row.textContent();
      assert.match(text, /^unknown: the server sent no sizing facts/, text);
      assert.equal(await row.getAttribute('data-tone'), 'act');
      await ctx.close();
    });
  } finally {
    await browser.close();
    f.server.close();
  }
  if (failures.length) { console.log(`FAILED ${failures.length}`); process.exit(1); }
  console.log('ALL PASSED');
})();
