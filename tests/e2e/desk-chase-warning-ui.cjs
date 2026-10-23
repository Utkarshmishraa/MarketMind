// T-1337 (live 22 Oct 2026: RADICO NOV 4200 PE bought at 134.00, 10.6% above MIA's 121.15 entry, reward:risk ~0.25 from
// there): the Desk's chase warning on the entry card and on your own trade. SIMULATED fixture only (desk-fixture.cjs, page
// clock fixed at 11:30 IST); the new server fields are mocked with page.route (the entry card's plain.ch list form,
// ideas/chase.py compact; an own position's `chase`). Rupees, not points. A label only: Approve stays offered (D-006).
// Fails on the old Desk: no chase chip, no chase note.
// Run (WSL): node tests/e2e/desk-chase-warning-ui.cjs
const assert = require('node:assert/strict');
const {createServer, T0} = require('./desk-fixture.cjs');
const {chromium, expect} = require(process.env.PLAYWRIGHT_MODULE || '/opt/marketmind/mia/web/node_modules/@playwright/test');
let browser, base;
const failures = [];
async function check(label, fn) {
  try { await fn(); console.log(`[PASS] ${label}`); } catch (e) { console.log(`[FAIL] ${label}: ${e.message}`); failures.push(label); }
}
const SCALE = [12, 14, 16, 20];
// [state, price, entry, moved, per_lot, pct, share_of_t1, rr_t1, rr_t2, tone, basis, age_s] (ideas/chase.py compact)
const CH = {
  PAST: ['PAST_ENTRY', 134, 121.15, 12.85, 642.5, 10.6, 60, 0.25, 0.76, 'act', 'live buy price', 3],
  STALE: ['STALE', null, 121.15, null, null, null, null, null, null, 'info', 'live buy price', 40],
};
const MINE = {state: 'PAST_ENTRY', price: 10.6, entry: 10, moved: 0.6, per_lot: 60, pct: 6, share_of_t1: 60, rr_t1: 0.15, rr_t2: null,
  tone: 'act', basis: 'your average fill', age_s: null, advisory: 'Advisory - nothing is blocked', idea_id: 'i-sim'};

async function openDesk(mode) {
  const ctx = await browser.newContext({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});
  await ctx.clock.setFixedTime(new Date(T0));
  const page = await ctx.newPage();
  await page.route('**/api/orchestrator/monitor*', async r => {
    const resp = await r.fetch(); const body = await resp.json();
    if (mode) {
      body.queue.items = body.queue.items.map(i => (i.event_id === '25100' ? {...i, plain: {...(i.plain || {}), ch: CH[mode]}} : i));
      body.active = body.active.map(p => (p.key === 'p2' ? {...p, chase: MINE} : p));
    }
    await r.fulfill({response: resp, json: body});
  });
  await page.goto(`${base}?desk=v2`);
  await page.waitForSelector('.dv-row', {timeout: 15000});
  await page.waitForFunction(() => window.MIA_DESK_V2 && document.querySelector('.dv-row[data-key="q:25100"]'), null, {timeout: 15000});
  return {ctx, page};
}
const select = async (page, key) => {
  await page.evaluate(k => window.MIA_DESK_V2.select(k), key);
  await page.waitForFunction(k => document.querySelector('.dv-case')?.dataset.case === k, key, {timeout: 10000});
};
const offScale = (page, sel) => page.evaluate(([s, scale]) => [...document.querySelectorAll(s)].filter(n => n.offsetWidth && n.offsetHeight)
  .flatMap(n => [n, ...n.querySelectorAll('*')]).map(n => [`${n.tagName.toLowerCase()}.${n.className}`, parseFloat(getComputedStyle(n).fontSize)]).filter(([, v]) => !scale.includes(v)), [sel, SCALE]);

(async () => {
  const f = createServer();
  await new Promise(r => f.server.listen(0, '127.0.0.1', r));
  base = `http://127.0.0.1:${f.server.address().port}/`;
  browser = await chromium.launch({headless: true});
  try {
    await check('entry card: amber chase chip in rupees per lot and a note with the share of the way to T1 and reward:risk from here', async () => {
      const {ctx, page} = await openDesk('PAST');
      await select(page, 'q:25100');
      const chip = page.locator('.dv-case [data-testid="chase-warning"]');
      await expect(chip).toHaveText('Chased ₹643/lot', {timeout: 10000});
      assert.ok(await chip.evaluate(n => n.classList.contains('t-act')), 'amber chip');
      const note = page.locator('.dv-case [data-testid="chase-note"]');
      for (const want of ['Live buy price ₹134.00 (3 s old) is ₹12.85 past MIA\'s entry ₹121.15', '₹643 per lot', '60% of the way to T1',
        'reward:risk from here 0.25 to T1, 0.76 to T2 (MIA\'s stop)', 'Advisory — nothing is blocked'])
        await expect(note).toContainText(want);
      assert.doesNotMatch(await note.textContent(), /points?\b/i, 'rupees, not points');
      // display only: the decision is unchanged (never a gate, D-006)
      assert.equal(await page.evaluate(() => window.MIA_DESK_V2.model().byKey.get('q:25100').approval.mode), 'approve');
      const r = await note.boundingBox();
      assert.ok(r && r.y >= 0 && r.y + r.height <= 768, `note on screen: ${JSON.stringify(r)}`);
      assert.deepEqual(await offScale(page, '.dv-case [data-testid="chase-note"], .dv-case [data-testid="chase-warning"]'), []);
      await ctx.close();
    });
    await check('stale quote: says "Price 40 s old", never a fresh-looking chase figure; not amber', async () => {
      const {ctx, page} = await openDesk('STALE');
      await select(page, 'q:25100');
      const chip = page.locator('.dv-case [data-testid="chase-warning"]');
      await expect(chip).toHaveText('Price 40 s old', {timeout: 10000});
      assert.equal(await chip.getAttribute('data-state'), 'STALE');
      const note = page.locator('.dv-case [data-testid="chase-note"]');
      await expect(note).toContainText('Price 40 s old: how far it is past MIA\'s entry ₹121.15 is not worked out from an old price');
      assert.doesNotMatch(await note.textContent(), /per lot|reward:risk/);
      assert.equal(await note.getAttribute('data-tone'), 'info');
      await ctx.close();
    });
    await check('your own trade: the note says how far your fill is past MIA\'s entry', async () => {
      const {ctx, page} = await openDesk('PAST');
      await select(page, 'pos:p2');
      await expect(page.locator('.dv-case [data-testid="chase-warning"]')).toHaveText('Chased ₹60/lot', {timeout: 10000});
      const note = page.locator('.dv-case [data-testid="chase-note"]');
      await expect(note).toContainText('Your average fill ₹10.60 is ₹0.60 past MIA\'s entry ₹10.00 · ₹60 per lot · 60% of the way to T1 · reward:risk from your fill 0.15 to T1');
      await select(page, 'pos:p1');   // a position without a chase fact shows none
      assert.equal(await page.locator('.dv-case [data-testid="chase-warning"]').count(), 0);
      await ctx.close();
    });
    await check('no chase fact from the server: no chip, no note (as before)', async () => {
      const {ctx, page} = await openDesk(null);
      await select(page, 'q:25100');
      assert.equal(await page.locator('.dv-case [data-testid="chase-warning"], .dv-case [data-testid="chase-note"]').count(), 0);
      await ctx.close();
    });
  } finally {
    await browser.close();
    f.server.close();
  }
  if (failures.length) { console.log(`FAILED ${failures.length}`); process.exit(1); }
  console.log('ALL PASSED');
})();
