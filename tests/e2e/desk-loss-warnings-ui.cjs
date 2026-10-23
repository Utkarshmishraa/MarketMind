// T-1320 / T-1321 / T-1322 / T-1323 (owner 22 Oct 2026, after 14 of 15 trades lost): the Desk's ADVISORY loss warnings.
// SIMULATED fixture only (desk-fixture.cjs, page clock fixed at 11:30 IST); the new server fields are mocked with
// page.route (risk-day `pattern`, a card's `guardrails` rows, levels.risk.checks on an own position, GET
// /personal/day-review). Fails on the old Desk: no banner, no chips, no review section. Nothing here blocks (D-006).
// T-1401: the Desk-wide warning is the KPI "Losses in a row" and its drawer (the header chip row is gone).
// Run (WSL): node tests/e2e/desk-loss-warnings-ui.cjs
const assert = require('node:assert/strict');
const {createServer, T0, iso} = require('./desk-fixture.cjs');
const {chromium, expect} = require(process.env.PLAYWRIGHT_MODULE || '/opt/marketmind/mia/web/node_modules/@playwright/test');
let browser, base;
const failures = [];
async function check(label, fn) {
  try { await fn(); console.log(`[PASS] ${label}`); } catch (e) { console.log(`[FAIL] ${label}: ${e.message}`); failures.push(label); }
}
const SCALE = [12, 14, 16, 20];
const PATTERN = {
  WARN: {label: 'Loss warnings (your own preferences)', enforcement: 'ADVISORY', blocking: false, enabled: true, status: 'WARN',
    facts: {trades_today: 15, wins: 1, losses: 14, losses_in_a_row: 3, realised_net: -14200, last_loss_at: iso(12), minutes_since_last_loss: 12},
    checks: [{name: 'loss_streak', label: 'Losing trades in a row', status: 'WARN', value: 3, limit: 3, text: '3 losing trades in a row today (your preference: warn at 3)'},
      {name: 'cooldown', label: 'Since your last losing trade', status: 'WARN', value: 12, limit: 30, text: '12 min since your last losing trade closed; your cool-down preference is 30 min'}],
    warnings: ['3 losing trades in a row today (your preference: warn at 3)', '12 min since your last losing trade closed; your cool-down preference is 30 min']},
  OK: {label: 'Loss warnings (your own preferences)', enforcement: 'ADVISORY', blocking: false, enabled: true, status: 'OK',
    facts: {trades_today: 2, wins: 2, losses: 0, losses_in_a_row: 0, realised_net: 900, last_loss_at: null, minutes_since_last_loss: null},
    checks: [{name: 'loss_streak', label: 'Losing trades in a row', status: 'OK', value: 0, limit: 3, text: 'no losing streak'}], warnings: []},
  UNKNOWN: {label: 'Loss warnings (your own preferences)', enforcement: 'ADVISORY', blocking: false, enabled: true, status: 'UNKNOWN', facts: {},
    checks: [{name: 'loss_streak', label: 'Losing trades in a row', status: 'UNKNOWN', value: null, limit: 3, text: 'unknown: the Trade Tracker did not answer (SIMULATED)'}], warnings: []},
};
const GUARDRAILS = {label: 'Personal guardrails', enforcement: 'ADVISORY', blocking: false, enabled: true, warnings: [], checks: [
  {name: 'flip', label: 'Flip after a loss', status: 'WARN', value: 9, limit: 30, text: 'NIFTY CE closed at a loss 9 min ago; this is the opposite side (PE)'},
  {name: 'loss_streak', label: 'Losing trades in a row', status: 'OK', value: 1, limit: 3, text: '1 losing trade in a row'},
  {name: 'weak_entry', label: 'Weak entry', status: 'WARN', value: 1.4, limit: 1.5, text: 'reward:risk 1.40 to T1 is under the minimum 1.5'}]};
const REVIEW = {date: '2026-10-22', as_of: iso(0), label: 'Facts, not advice',
  yours: {trades: 15, wins: 1, losses: 14, net: -32900, weak_entries: 7, flips: 5, by_underlying: [{underlying: 'NIFTY', trades: 8, net: -21400}, {underlying: 'SIMSTK', trades: 7, net: -11500}], items: []},
  mia: null, overlap: [],
  facts: ['7 of your 15 entries had reward:risk under 1.5 at entry (SIMULATED).', 'You changed NIFTY side 5 times within 30 min of a loss (SIMULATED).'],
  unavailable: [{part: 'mia', reason: 'paper ledger could not be read (SIMULATED)'}]};

async function openDesk(mode, {width = 1366, height = 768} = {}) {
  const ctx = await browser.newContext({viewport: {width, height}, timezoneId: 'Asia/Kolkata'});
  await ctx.clock.setFixedTime(new Date(T0));
  const page = await ctx.newPage();
  const seen = {dayReview: 0, riskDay: 0};
  await page.route('**/api/orchestrator/risk-day*', async r => {
    seen.riskDay += 1;
    const resp = await r.fetch(); const body = await resp.json();
    await r.fulfill({response: resp, json: mode ? {...body, pattern: PATTERN[mode]} : body});
  });
  await page.route('**/api/orchestrator/monitor*', async r => {
    const resp = await r.fetch(); const body = await resp.json();
    // q:25150: the card's own reward:risk check failed (no guardrails block in the desk view) -> fallback chip
    body.queue.items = body.queue.items.map(i => (i.event_id === '25150' ? {...i, risk_gate: {...i.risk_gate, checks: [...i.risk_gate.checks,
      {name: 'risk_reward', label: 'Reward : risk', status: 'FAIL', passed: false, value: 1.2, limit: 1.5, unit: 'ratio', reason: 'SIMULATED'}]}} : i));
    // your own position p2: its levels at entry failed reward:risk (levels.risk.checks)
    body.active = body.active.map(p => (p.key === 'p2' ? {...p, levels: {risk: {checks: [{name: 'risk_reward', label: 'Reward : risk', status: 'FAIL', value: 0.8, limit: 1.5, unit: 'ratio', reason: 'SIMULATED'}]}}} : p));
    await r.fulfill({response: resp, json: body});
  });
  await page.route('**/api/orchestrator/inbox/25100*', async r => {
    const resp = await r.fetch(); const body = await resp.json();
    await r.fulfill({response: resp, json: {...body, guardrails: GUARDRAILS}});
  });
  await page.route('**/api/orchestrator/personal/day-review*', r => { seen.dayReview += 1; seen.dayReviewUrl = r.request().url(); return r.fulfill({json: REVIEW}); });
  await page.goto(`${base}?desk=v2`);
  await page.waitForSelector('.dv-row', {timeout: 15000});
  await page.waitForFunction(() => window.MIA_DESK_V2 && document.querySelector('.dv-row[data-key="q:25150"]'), null, {timeout: 15000});
  return {ctx, page, seen};
}
const offScale = (page, sel) => page.evaluate(([s, scale]) => [...document.querySelectorAll(s)].filter(n => n.offsetWidth && n.offsetHeight)
  .flatMap(n => [n, ...n.querySelectorAll('*')]).map(n => [`${n.tagName.toLowerCase()}.${n.className}`, parseFloat(getComputedStyle(n).fontSize)]).filter(([, v]) => !scale.includes(v)), [sel, SCALE]);

(async () => {
  const f = createServer();
  await new Promise(r => f.server.listen(0, '127.0.0.1', r));
  base = `http://127.0.0.1:${f.server.address().port}/`;
  browser = await chromium.launch({headless: true});
  try {
    // T-1401 (T-1394 6.2): the Desk-wide warning is the KPI "Losses in a row"; its drawer holds the plain facts
    const lossKpi = async page => { await page.waitForSelector('.ui-kpis[data-kpi-ready="true"]', {timeout: 15000}); return page.locator('.ui-kpi[data-kpi="losses"]'); };
    const lossDrawer = async (page, kpi) => { await kpi.click(); const d = page.locator('.ui-drawer[data-open="true"] [data-testid="loss-warning"]'); await expect(d).toBeVisible({timeout: 5000}); return d; };
    await check('WARN: the Losses in a row KPI is amber with your preference; its drawer shows the plain facts and "Advisory — nothing is blocked"', async () => {
      const {ctx, page} = await openDesk('WARN');
      const k = await lossKpi(page);
      await expect(k).toBeVisible();
      assert.equal(await k.getAttribute('data-state'), 'act', 'amber');
      assert.equal((await k.locator('.ui-kpi-value').textContent()).trim(), '3');
      assert.match(await k.locator('.ui-kpi-change').textContent(), /warns at 3/);
      // the KPI strip keeps the count only: the realised net is inside the drawer, never in the strip (Q3 / T-612.7)
      assert.doesNotMatch(await page.locator('.ui-kpis').textContent(), /14,200/);
      const r = await k.boundingBox();
      assert.ok(r.y >= 0 && r.y + r.height <= 768, `KPI on screen: ${JSON.stringify(r)}`);
      const d = await lossDrawer(page, k);
      assert.equal(await d.getAttribute('data-state'), 'WARN');
      const t = await d.textContent();
      assert.equal(t.match(/⚠/g).length, 1, 'one warning icon');
      for (const want of ['3 losing trades in a row today', 'net −₹14,200', 'last loss 12 min ago', 'cool-down preference 30 min (18 min left)', 'Advisory — nothing is blocked'])
        assert.ok(t.includes(want), `"${want}" in "${t}"`);
      assert.match(await d.getAttribute('title'), /nothing is blocked, gated or changed/);
      assert.deepEqual(await offScale(page, '.ui-drawer [data-testid="loss-warning"]'), []);
      await ctx.close();
    });
    await check('OK: no warning (a quiet day says nothing amber); no pattern at all: the KPI says why it has no number', async () => {
      for (const mode of ['OK', null]) {
        const {ctx, page} = await openDesk(mode);
        const k = await lossKpi(page);
        assert.notEqual(await k.getAttribute('data-state'), 'act', `mode ${mode}: not amber`);
        if (mode === null) assert.equal((await k.locator('.ui-kpi-value').textContent()).trim(), 'Not available');
        const d = await lossDrawer(page, k);
        assert.equal(await d.getAttribute('data-state'), null, `mode ${mode}: no warning state`);
        await expect(d).toContainText('No loss warning today.');
        await ctx.close();
      }
    });
    await check('UNKNOWN: says your trades could not be read, with the reason (not amber)', async () => {
      const {ctx, page} = await openDesk('UNKNOWN');
      const k = await lossKpi(page);
      assert.notEqual(await k.getAttribute('data-state'), 'act', 'not amber');
      const d = await lossDrawer(page, k);
      assert.equal(await d.getAttribute('data-state'), 'UNKNOWN');
      await expect(d).toContainText('your trades today could not be read (the Trade Tracker did not answer (SIMULATED))');
      await expect(d).toContainText('Advisory — nothing is blocked');
      await ctx.close();
    });
    await check('entry card: red weak-entry chip next to the contract, amber flip chip and note; Approve still offered', async () => {
      const {ctx, page} = await openDesk('WARN');
      await page.evaluate(() => window.MIA_DESK_V2.select('q:25100'));
      await page.waitForFunction(() => { const c = document.querySelector('.dv-case'); return c && c.dataset.case === 'q:25100' && c.dataset.pending === ''; }, null, {timeout: 10000});
      const weak = page.locator('.dv-case [data-testid="weak-entry"]');
      await expect(weak).toHaveText('Weak entry · reward:risk 1.40 < 1.5', {timeout: 10000});
      assert.ok(await weak.evaluate(n => n.classList.contains('t-crit')), 'red chip');
      // next to the contract: same header line as the name
      const [h, w] = [await page.locator('.dv-case .dv-chl1 h2').boundingBox(), await weak.boundingBox()];
      assert.ok(Math.abs((h.y + h.height / 2) - (w.y + w.height / 2)) < 12 && w.x > h.x, `chip beside the name ${JSON.stringify([h, w])}`);
      const flip = page.locator('.dv-case [data-testid="guard-flip"]');
      await expect(flip).toHaveText('Flip');
      assert.ok(await flip.evaluate(n => n.classList.contains('t-act')), 'amber chip');
      assert.equal(await page.locator('.dv-case [data-testid="guard-loss_streak"]').count(), 0, 'an OK row is not a warning');
      const note = page.locator('.dv-case [data-testid="guard-note"]');
      await expect(note).toContainText('NIFTY CE closed at a loss 9 min ago; this is the opposite side (PE)');
      await expect(note).toContainText('Advisory — nothing is blocked');
      // display only: the decision is unchanged (never a gate, D-006)
      assert.equal(await page.evaluate(() => window.MIA_DESK_V2.model().byKey.get('q:25100').approval.mode), 'approve');
      assert.deepEqual(await offScale(page, '.dv-case .dv-chl1, .dv-case [data-testid="guard-note"]'), []);
      await ctx.close();
    });
    await check('list rows: weak-entry chip from the card\'s own reward:risk FAIL (no guardrails block) and on your own position', async () => {
      const {ctx, page} = await openDesk('WARN');
      const idea = page.locator('.dv-row[data-key="q:25150"] [data-testid="weak-entry"]');
      await expect(idea).toBeVisible();
      await expect(idea).toHaveText('Weak R:R 1.20');   // the narrow row: short form, the full sentence in the title
      assert.match(await idea.getAttribute('title'), /^Weak entry · reward:risk 1\.20 < 1\.5: .*Advisory — nothing is blocked\.$/);
      assert.ok(await idea.evaluate(n => n.classList.contains('t-crit')), 'red chip');
      assert.match(await page.locator('.dv-row[data-key="q:25150"]').getAttribute('aria-label'), /Weak entry · reward:risk 1\.20 < 1\.5$/);
      const mine = page.locator('.dv-row[data-key="pos:p2"] [data-testid="weak-entry"]');
      await expect(mine).toBeVisible();
      await expect(mine).toHaveText('Weak R:R 0.80');
      assert.equal(await page.locator('.dv-row[data-key="pos:p1"] [data-testid="weak-entry"]:not([hidden])').count(), 0, 'no chip without a FAIL');
      // the chip never makes its row taller than a row without it (heights come from the layout config, not this test)
      const rowH = k => page.locator(`.dv-row[data-key="${k}"]`).evaluate(n => Math.round(n.getBoundingClientRect().height));
      assert.equal(await rowH('pos:p2'), await rowH('pos:p1'));
      // the chip never shortens the contract name: same name width as a row without the chip
      const nameW = k => page.locator(`.dv-row[data-key="${k}"] .dv-rname`).evaluate(n => Math.round(n.getBoundingClientRect().width));
      assert.equal(await nameW('pos:p2'), await nameW('pos:p1'));
      await page.evaluate(() => window.MIA_DESK_V2.select('pos:p2'));
      await expect(page.locator('.dv-case [data-testid="weak-entry"]')).toHaveText('Weak entry · reward:risk 0.80 < 1.5');
      await ctx.close();
    });
    await check('Review › Your day vs MIA: read only when opened; two cards side by side, facts, the unavailable part with its reason', async () => {
      const {ctx, page, seen} = await openDesk('WARN');
      assert.equal(seen.dayReview, 0, 'not read before the section opens');
      await page.locator('.dv-viewseg button', {hasText: 'Review'}).click();
      await page.locator('.dv-rnavbtn[data-section="dayreview"]').click();
      const yours = page.locator('[data-testid="dayreview-yours"]'), mia = page.locator('[data-testid="dayreview-mia"]');
      await expect(yours).toBeVisible({timeout: 10000});
      assert.equal(seen.dayReview, 1);
      assert.match(seen.dayReviewUrl, /day-review\?date=\d{4}-\d{2}-\d{2}$/);
      for (const want of ['Your trades', 'Trades15', 'Wins / losses1 / 14', 'Net after costs−₹32,900', 'Weak entries (reward:risk under the minimum)7', 'Flips (opposite side soon after a loss)5', 'NIFTY8 trades · −₹21,400'])
        await expect(yours).toContainText(want);
      await expect(mia).toContainText("MIA's paper ideas");
      await expect(mia).toContainText('SIMULATED · PAPER');
      await expect(mia).toContainText('Unavailable: paper ledger could not be read (SIMULATED)');
      const [a, b] = [await yours.boundingBox(), await mia.boundingBox()];
      assert.ok(Math.abs(a.y - b.y) < 2 && b.x > a.x + a.width - 2, `side by side ${JSON.stringify([a, b])}`);
      await expect(page.locator('[data-testid="dayreview-facts"] li')).toHaveCount(2);
      await expect(page.locator('[data-testid="dayreview-unavailable"]')).toContainText('mia: paper ledger could not be read (SIMULATED)');
      assert.deepEqual(await offScale(page, '.dv-rsec[data-section="dayreview"]'), []);
      await page.locator('.dv-drhead button', {hasText: 'Refresh'}).click();
      await expect.poll(() => seen.dayReview).toBe(2);
      await ctx.close();
    });
  } finally {
    await browser.close();
    f.server.close();
  }
  if (failures.length) { console.log(`FAILED ${failures.length}`); process.exit(1); }
  console.log('ALL PASSED');
})();
