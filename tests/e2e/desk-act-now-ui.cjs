// T-1503 + T-1480 (design review 23 Oct 2026, proposal 5) on the SIMULATED Desk fixture, page clock fixed at 11:30 IST,
// real browser at the owner's sizes: 1366x768 (stand-alone), 1046x712 (the Desk frame inside the web shell on a 1366x768
// screen) and 390x844 (phone).
// T-1503: "Is the possible gain bigger than the possible loss?" is answered by the server alone (plain_facts measures the
// card's own levels); the Desk shows that answer as it comes, in its colour, even where /ideas/config would colour it
// otherwise, and has no Money-card reward:risk line of its own. Old code (T-1477, 480aa57c): the Desk replaced a grey
// server answer with its own figure and added a "gain N x the loss" line to the Money card.
// T-1480: for an open trade or an idea near its entry, the stop, the loss at the stop and the distance (to the entry, the
// trigger, or an open trade's stop) are in the case header, inside the viewport and never cut (no ellipsis, no clipping
// ancestor, nothing scrolled). Old code: no distance at all for an open trade, its loss only inside a card, a bare "+1.5%"
// for an idea, and nothing in the phone header.
// Run (WSL, repository root): PLAYWRIGHT_MODULE=/opt/marketmind/mia/web/node_modules/@playwright/test node tests/e2e/desk-act-now-ui.cjs
const assert = require('node:assert/strict');
const {createServer, T0} = require('./desk-fixture.cjs');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || '/opt/marketmind/mia/web/node_modules/@playwright/test');
let browser, base;
const failures = [];
async function check(label, fn) {
  try { await fn(); console.log(`[PASS] ${label}`); } catch (e) { console.log(`[FAIL] ${label}: ${e.message}`); failures.push(label); }
}
// the server's list form (plain_facts.compact)
const plain = gain => ({q: [['GREEN', 'Yes: made Rs 120 per lot on average (SIMULATED)'], gain, ['GREEN', 'Yes: the spread is narrow'], ['GREEN', 'Yes: on time']],
  next: 'Waiting for your decision.', rs: [-1300, 1950, 3250, 3]});
const SERVER_GAIN = ['AMBER', 'Risk Rs 1,300 to make Rs 3,250 (second target)'];
async function withCards(page) {
  await page.route('**/api/orchestrator/monitor?**', async route => {
    const resp = await route.fetch(); const body = await resp.json();
    const items = body.queue.items;
    const full = items.find(i => i.event_id === '25100');
    full.plain = plain(SERVER_GAIN);
    const extra = (id, title, stop, gain, rs) => ({...full, event_id: id, title, reward_risk: null,
      payload: {...full.payload, idea_id: `i-${id}`, detail: {...full.payload.detail, stop},
        contract: {...full.payload.contract, tradingsymbol: `NIFTY26OCT${id === 'nostop1503' ? 25600 : 25650}CE`,
          display_name: `NIFTY OCT ${id === 'nostop1503' ? 25600 : 25650} CE`}},
      plain: {...plain(gain), rs}});
    body.queue.items = [...items,
      extra('nostop1503', 'SIMULATED NO STOP', null, ['GREY', 'Unknown: levels missing'], [null, 1950, 3250, 3]),
      // levels on the card but a grey server answer: the Desk must not work out its own figure
      extra('grey1503', 'SIMULATED GREY', full.payload.detail.stop, ['GREY', 'Unknown: levels missing'], [-1300, 1950, 3250, 3])];
    await route.fulfill({response: resp, json: body});
  });
  await page.route(/\/api\/orchestrator\/inbox\/(nostop1503|grey1503)/, async route => {   // the case's evidence read of the extra cards
    const id = /nostop1503/.test(route.request().url()) ? 'nostop1503' : 'grey1503';
    const resp = await route.fetch({url: route.request().url().replace(id, '25100')}); const body = await resp.json();
    const it = body.item || body;
    const stop = id === 'nostop1503' ? null : (it.payload || {}).detail?.stop;
    it.event_id = id; it.payload = {...it.payload, idea_id: `i-${id}`, detail: {...(it.payload || {}).detail, stop}};
    it.plain = {questions: [{id: 'gain_vs_loss', colour: 'GREY', answer_text: 'Unknown: levels missing'}],
      rupees: {at_stop: id === 'nostop1503' ? null : -1300, at_t1: 1950, at_t2: 3250}};
    await route.fulfill({response: resp, json: body});
  });
  // a basis and minimum that would colour 25100 green (50 / 20 = 2.50 >= 1.5): the Desk must not use them for this answer
  await page.route('**/api/orchestrator/ideas/config', async route => {
    const resp = await route.fetch(); const body = await resp.json();
    body.risk_limits = {...(body.risk_limits || {}), rr_basis: 't2', min_risk_reward: 1.5};
    await route.fulfill({response: resp, json: body});
  });
}
async function open(width, height) {
  const ctx = await browser.newContext({viewport: {width, height}, timezoneId: 'Asia/Kolkata'});
  await ctx.clock.setFixedTime(new Date(T0));
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', e => errors.push(String(e)));
  await withCards(page);
  await page.goto(`${base}?desk=v2`);
  await page.waitForSelector('.dv-row', {state: 'attached', timeout: 30000});
  page.errors = errors;
  return {ctx, page};
}
async function select(page, key) {
  await page.evaluate(k => window.MIA_DESK_V2.select(k), key);
  await page.waitForFunction(k => { const c = document.querySelector('.dv-case'); return c && c.dataset.case === k && c.dataset.pending === '' && c.querySelector('.dv-casehead'); }, key, {timeout: 15000});
  await page.evaluate(() => document.fonts.ready);
}
// the three act-now facts: present, on screen, not cut by an ellipsis, a clipping ancestor or a scrolled ancestor
async function actFacts(page) {
  return page.evaluate(() => ['stop', 'loss', 'dist'].map(k => {
    const n = [...document.querySelectorAll(`.dv-case [data-act="${k}"]`)].find(x => x.offsetWidth);
    if (!n) return {k, bad: 'missing'};
    const r = n.getBoundingClientRect();
    let bad = '';
    if (!n.textContent.trim()) bad = 'empty';
    else if (r.top < 0 || r.bottom > innerHeight + 0.5 || r.left < 0 || r.right > innerWidth + 0.5) bad = 'outside the viewport';
    else if (n.scrollWidth > n.clientWidth + 1) bad = 'cut (text wider than its box)';
    for (let p = n.parentElement; p && !bad; p = p.parentElement) {
      const cs = getComputedStyle(p);
      if (p.scrollTop > 0) bad = `scrolled ancestor ${p.className}`;
      else if (cs.overflowX !== 'visible' || cs.overflowY !== 'visible') {
        const q = p.getBoundingClientRect();
        if (r.left < q.left - 0.5 || r.right > q.right + 0.5 || r.top < q.top - 0.5 || r.bottom > q.bottom + 0.5) bad = `clipped by ${p.className}`;
      }
    }
    return {k, text: n.textContent.trim(), bad};
  }));
}
(async () => {
  const f = createServer();
  await new Promise(r => f.server.listen(0, '127.0.0.1', r));
  base = `http://127.0.0.1:${f.server.address().port}/`;
  browser = await chromium.launch({headless: true});
  try {
    await check("T-1503 the server's gain answer is shown as it comes, in its colour; no Money reward:risk line of the Desk's own", async () => {
      const {ctx, page} = await open(1920, 1080);
      await select(page, 'q:25100');
      const ans = page.locator('[data-testid="plain-card"] .dv-plainq[data-q="gain_vs_loss"]');
      await ans.waitFor({state: 'attached', timeout: 10000});
      assert.equal(await ans.locator('.dv-plaina').textContent(), SERVER_GAIN[1]);
      assert.equal(await ans.getAttribute('data-tone'), 'care', 'the server colour, not one worked out from /ideas/config');
      assert.deepEqual(await page.locator('.dv-row[data-key="q:25100"] .dv-pdot').evaluateAll(ns => ns.map(n => n.dataset.tone)), ['good', 'care', 'good', 'good'], 'the list card dot agrees');
      assert.equal(await page.locator('[data-testid="money-rr"]').count(), 0);
      assert.match(await page.locator('[data-testid="money-card"]').innerText(), /Lose at the stop\s+−₹1,300 per lot/);
      assert.deepEqual(page.errors, []);
      await ctx.close();
    });
    for (const key of ['nostop1503', 'grey1503']) {
      await check(`T-1503 ${key}: a grey server answer stays the server's words; the Desk works out no figure of its own`, async () => {
        const {ctx, page} = await open(1920, 1080);
        await select(page, `q:${key}`);
        const ans = page.locator('[data-testid="plain-card"] .dv-plainq[data-q="gain_vs_loss"]');
        await ans.waitFor({state: 'attached', timeout: 10000});
        assert.equal(await ans.locator('.dv-plaina').textContent(), 'Unknown: levels missing');
        assert.equal(await ans.getAttribute('data-tone'), 'unk');
        assert.equal(await page.locator('[data-testid="money-rr"]').count(), 0);
        assert.deepEqual(page.errors, []);
        await ctx.close();
      });
    }
    for (const [w, h] of [[1366, 768], [1046, 712], [390, 844]]) {
      for (const [key, want] of [['q:25100', {stop: /^80\.00$/, loss: /^−₹1,300\/lot$/, dist: /^\d+(\.\d+)?% (to|above) entry$|^at entry$/}],
        ['pos:p3', {stop: /^90\.00$/, loss: /^−₹650\/lot$/, dist: /% above the stop$|^at or past the stop$/}]]) {
        await check(`T-1480 ${w}x${h} ${key}: stop, loss at the stop and distance in the header, on screen and uncut`, async () => {
          const {ctx, page} = await open(w, h);
          await select(page, key);
          const v = await actFacts(page);
          console.log(`[measure ${w} ${key}] ${JSON.stringify(v)}`);
          assert.deepEqual(v.filter(x => x.bad).map(x => `${x.k}: ${x.bad}`), []);
          for (const x of v) assert.match(x.text, want[x.k], `${x.k} = ${x.text}`);
          // in the header: above the case cards (never inside one of them)
          assert.equal(await page.evaluate(() => [...document.querySelectorAll('.dv-case [data-act]')].filter(n => n.offsetWidth).every(n => !n.closest('.dv-casebody'))), true);
          assert.equal(await page.evaluate(() => document.scrollingElement.scrollWidth <= innerWidth + 1), true, 'no sideways scroll');
          assert.deepEqual(page.errors, []);
          await ctx.close();
        });
      }
    }
  } finally { await browser.close(); f.server.close(); }
  if (failures.length) { console.error(`FAILED ${failures.length}: ${failures.join('; ')}`); process.exit(1); }
  console.log('desk-act-now-ui: all passed');
})().catch(e => { console.error(e); process.exit(1); });
