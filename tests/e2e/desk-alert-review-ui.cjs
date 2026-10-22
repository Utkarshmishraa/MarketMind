// T-1343 phase 1 (owner 22 Oct 2026: "build the nightly alert review loop: flaw tags, weekly scoreboard, replay-tested
// candidates; I approve each change before it goes live"): Desk Review > "Alert flaws & tuning". SIMULATED fixture only
// (desk-fixture.cjs, page clock fixed at 11:30 IST); GET /alert-review/board is mocked with page.route. Fails on the old
// Desk: there is no such section. The server computes every count and rate; the page only shows them.
// Run (WSL): node tests/e2e/desk-alert-review-ui.cjs
const assert = require('node:assert/strict');
const {createServer, T0} = require('./desk-fixture.cjs');
const {chromium, expect} = require(process.env.PLAYWRIGHT_MODULE || '/opt/marketmind/mia/web/node_modules/@playwright/test');
let browser, base;
const failures = [];
async function check(label, fn) {
  try { await fn(); console.log(`[PASS] ${label}`); } catch (e) { console.log(`[FAIL] ${label}: ${e.message}`); failures.push(label); }
}
const SCALE = [12, 14, 16, 20];
const TAGS = ['WICK_ACTIVATION', 'PREMIUM_ONLY_TRIGGER', 'LEVELS_OUT_OF_SCALE', 'RR_FAIL_SHOWN', 'REGIME_UNMAPPED', 'LATE',
  'VERY_OLD_ENTRY', 'REPEAT_ALERT', 'STALE_INPUT', 'CHASED_FILL', 'EXIT_DETECTED_LATE', 'EXIT_ILLIQUID'];
const KIND = {WICK_ACTIVATION: 'TUNABLE', PREMIUM_ONLY_TRIGGER: 'TUNABLE', LEVELS_OUT_OF_SCALE: 'TUNABLE', RR_FAIL_SHOWN: 'SELECTION',
  REGIME_UNMAPPED: 'DEFECT', LATE: 'SELECTION', VERY_OLD_ENTRY: 'SELECTION', REPEAT_ALERT: 'DEFECT', STALE_INPUT: 'DEFECT',
  CHASED_FILL: 'SELECTION', EXIT_DETECTED_LATE: 'DEFECT', EXIT_ILLIQUID: 'TUNABLE'};
const few = (n, hits, stops) => ({status: 'INSUFFICIENT_SAMPLE', n, min_n: 30, hits, stops, expired: 0, hit_rate: null, hit_rate_ci: null,
  ci_level: 0.95, net_rupees_1_lot: null, expectancy_r: {n, mean: null, ci: null}});
const enough = {status: 'OK', n: 40, min_n: 30, hits: 12, stops: 28, expired: 0, hit_rate: 0.3, hit_rate_ci: [0.181, 0.454], ci_level: 0.95,
  net_rupees_1_lot: -18250.5, expectancy_r: {n: 40, mean: -0.21, ci: [-0.4, -0.02]}};
const block = tag => ({tag, group: 'G', kind: KIND[tag], meaning: `meaning of ${tag} (SIMULATED)`,
  chains: tag === 'WICK_ACTIVATION' ? {TAGGED: 1, CLEAR: 1, UNAVAILABLE: 3} : {TAGGED: 0, CLEAR: 2, UNAVAILABLE: 3},
  alerts: {TAGGED: 1, CLEAR: 1, UNAVAILABLE: 3},
  unavailable_reasons: tag === 'STALE_INPUT' ? [{reason: 'the first-shown quote snapshot was never written (T-1345)', n: 5}] : [],
  tagged: tag === 'RR_FAIL_SHOWN' ? enough : few(1, 0, 1), untagged: few(2, 1, 1)});
const BOARD = {schema: 'alert_review/1', status: 'OK', label: 'PAPER / SIMULATED', simulated: true, tag_version: 'flaw_tags/1@sim',
  weeks: 1, sessions: ['2026-10-21', '2026-10-22'], ideas: 11, chains: 5, min_n: 30, tags: TAGS.map(block),
  multiple_comparisons: '12 tags are shown side by side: intervals are not adjusted for multiple comparisons, and a tag\'s association with an outcome is not its cause.',
  note: 'PAPER / SIMULATED: outcomes are the paper ledger\'s 1 lot (SIMULATED).',
  candidates: {status: 'NOT_BUILT', note: 'phase 2: not built yet (replay-tested tuning candidates, T-1346)'}};

async function openDesk(body, {width = 1366, height = 768} = {}) {
  const ctx = await browser.newContext({viewport: {width, height}, timezoneId: 'Asia/Kolkata'});
  await ctx.clock.setFixedTime(new Date(T0));
  const page = await ctx.newPage();
  const seen = {board: 0, urls: []};
  await page.route('**/api/orchestrator/alert-review/board*', r => { seen.board += 1; seen.urls.push(r.request().url()); return r.fulfill({json: body}); });
  await page.goto(`${base}?desk=v2`);
  await page.waitForSelector('.dv-row', {timeout: 15000});
  await page.locator('.dv-viewseg button', {hasText: 'Review'}).click();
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
    await check('FUNCTIONAL: read only when opened; one card per flaw tag with counts, paper outcomes and reasons; candidates say phase 2', async () => {
      const {ctx, page, seen} = await openDesk(BOARD);
      assert.equal(seen.board, 0, 'not read before the section opens');
      const nav = page.locator('.dv-rnavbtn[data-section="flaws"]');
      await expect(nav).toHaveText('Alert flaws & tuning');
      const dayreview = await page.locator('.dv-rnavbtn[data-section="dayreview"]').boundingBox();
      const mine = await nav.boundingBox();
      assert.ok(mine.y > dayreview.y - 2, 'listed after "Your day vs MIA"');
      await nav.click();
      await expect(page.locator('[data-testid="flaw-cards"] > .dv-drcard[data-kind]')).toHaveCount(12, {timeout: 10000});
      assert.equal(seen.board, 1);
      assert.match(seen.urls[0], /alert-review\/board\?weeks=1$/);
      await expect(page.locator('.dv-rsec[data-section="flaws"] [role="status"]').first()).toContainText('PAPER / SIMULATED · 2026-10-21 to 2026-10-22 · 5 alerts (repeats counted once)');
      const wick = page.locator('[data-testid="flaw-WICK_ACTIVATION"]');
      for (const want of ['Wick entry', 'tunable', 'Alerts with this flaw1 of 2 checked', 'Could not check3',
        'Flagged alerts ended (paper)1 decided: 0 target 1 first · 1 stop first — too few for a rate (minimum 30)'])
        await expect(wick).toContainText(want);
      const rr = page.locator('[data-testid="flaw-RR_FAIL_SHOWN"]');
      await expect(rr).toContainText('40 decided: 12 target 1 first · 28 stop first (30%, 95% range 18%–45%) · net −₹18,251 (1 lot, paper)');
      await expect(page.locator('[data-testid="flaw-REPEAT_ALERT"]')).toContainText('defect to fix');
      await expect(page.locator('[data-testid="flaw-STALE_INPUT-unavailable"]')).toContainText('5 × the first-shown quote snapshot was never written (T-1345)');
      await expect(page.locator('[data-testid="flaw-candidates"]')).toContainText('phase 2: not built yet');
      await expect(page.locator('.dv-rsec[data-section="flaws"]')).toContainText('intervals are not adjusted for multiple comparisons');
      await expect(page.locator('.dv-rsec[data-section="flaws"]')).toContainText('not its cause');
      await page.locator('.dv-rsec[data-section="flaws"] .dv-drhead button', {hasText: '2 weeks'}).click();
      await expect.poll(() => seen.board).toBe(2);
      assert.match(seen.urls[1], /weeks=2$/);
      await ctx.close();
    });
    await check('UX: cards in vertical columns (no full-width rows), type scale 12/14/16/20, fresh state visible', async () => {
      const {ctx, page} = await openDesk(BOARD);
      await page.locator('.dv-rnavbtn[data-section="flaws"]').click();
      const cards = page.locator('[data-testid="flaw-cards"] > .dv-drcard');
      await expect(cards).toHaveCount(13, {timeout: 10000});
      const grid = await page.locator('[data-testid="flaw-cards"]').boundingBox();
      const boxes = await cards.evaluateAll(ns => ns.map(n => { const r = n.getBoundingClientRect(); return {x: Math.round(r.x), y: Math.round(r.y), w: r.width}; }));
      assert.ok(boxes.every(b => b.w < grid.width * 0.6), `no full-width card row ${JSON.stringify(boxes.slice(0, 3))}`);
      const columns = new Set(boxes.map(b => b.x));
      assert.ok(columns.size >= 2, 'at least two columns');
      const first = boxes.filter(b => b.x === boxes[0].x);
      assert.ok(first.length >= 2 && first[1].y > first[0].y, 'cards stack vertically inside a column');
      assert.deepEqual(await offScale(page, '.dv-rsec[data-section="flaws"]'), []);
      await ctx.close();
    });
    await check('UNAVAILABLE board: plain reason, no cards, nothing invented', async () => {
      const {ctx, page} = await openDesk({schema: 'alert_review/1', status: 'UNAVAILABLE', label: 'PAPER / SIMULATED',
        reason: 'no alert review stored yet (nightly batch job alert_review)', candidates: BOARD.candidates});
      await page.locator('.dv-rnavbtn[data-section="flaws"]').click();
      await expect(page.locator('.dv-rsec[data-section="flaws"]')).toContainText('Not available yet: no alert review stored yet (nightly batch job alert_review)', {timeout: 10000});
      await expect(page.locator('[data-testid="flaw-cards"]')).toHaveCount(0);
      await ctx.close();
    });
  } finally {
    await browser.close();
    f.server.close();
  }
  if (failures.length) { console.log(`FAILED ${failures.length}`); process.exit(1); }
  console.log('ALL PASSED');
})();
