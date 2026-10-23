// Desk case file card order (owner 23 Oct) and the held-row premium (T-1437). SIMULATED fixture (desk-fixture.cjs), clock fixed.
//  1. The Levels card (entry or average, the stop, EVERY target T1..Tn) is the first card of the case grid, top-left, at 1366 and
//     1920; the rest follow by priority (decision / alert / my trade, risk, money, evidence, four questions, idea details,
//     context, events). The case header keeps its compact line (E, SL, T1-T3, NOW); the card is the full ladder (T4 and beyond
//     appear only on the card). Fails on the old order (four questions first, no Levels card).
//  2. T-1437: a row in "held by backtest" shows its premium with its age when the server sends item.quote_display, and says why
//     when it does not (it read "no live quote" for every held card because the server sent no display quote for them).
//  3. T-1311 / T-1327: a position row and its Levels card take SL and T1 from level_sources.mia, show your GTT apart (never as
//     a T level), and name the stream's last trade instead of "delayed (Kite snapshot)"; it is STALE only when the server says
//     so (code review 23 Oct #1: a dead feed used to stay fresh forever).
//  4. Closed-market fix: after the close (clock 19:30 IST, session CLOSED) a held card's header and Evidence name the last premium from
//     the server's MARKET_CLOSED display quote with its time and the distance to entry; old code: "distance to entry unknown
//     (no live price)" / "no live quote".
// Run (WSL): node tests/e2e/desk-case-order-ui.cjs
const assert = require('node:assert/strict');
const {createServer, T0, istAt} = require('./desk-fixture.cjs');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || '/opt/marketmind/mia/web/node_modules/@playwright/test');
const RANK = ['levels', 'decision', 'alert', 'trade', 'risk', 'money', 'evidence', 'plain', 'ai', 'idea', 'outcome', 'context', 'events', 'score'];
let browser, base;
const failures = [];
async function check(label, fn) {
  try { await fn(); console.log(`[PASS] ${label}`); } catch (e) { console.log(`[FAIL] ${label}: ${e.message}`); failures.push(label); }
}
async function open(vp, patch, at = T0) {
  const ctx = await browser.newContext({viewport: vp, timezoneId: 'Asia/Kolkata'});
  await ctx.clock.setFixedTime(new Date(at));
  const page = await ctx.newPage();
  if (patch) await page.route(u => u.pathname.endsWith('/api/orchestrator/monitor'), async route => {
    const body = await (await route.fetch()).json();
    patch(body);
    return route.fulfill({json: body});
  });
  await page.goto(`${base}?desk=v2`, {waitUntil: 'domcontentloaded'});
  await page.waitForSelector('#desk-v2 .dv-row', {timeout: 30000});
  return {ctx, page};
}
const fourTargets = body => { for (const lane of ['items', 'blocked', 'held']) for (const i of body.queue?.[lane] || []) if (i.event_id === '25100') i.payload = {...i.payload, detail: {...i.payload.detail, targets: [130, 150, 170, 190]}}; };
(async () => {
  const f = createServer();
  await new Promise(r => f.server.listen(0, '127.0.0.1', r));
  base = `http://127.0.0.1:${f.server.address().port}/`;
  browser = await chromium.launch({headless: true});
  try {
    for (const vp of [{width: 1366, height: 768}, {width: 1920, height: 1080}]) {
      for (const key of ['q:25100', 'pos:p3']) {
        await check(`${vp.width}: ${key} case grid starts with the Levels card, then the cards by priority`, async () => {
          const {ctx, page} = await open(vp, fourTargets);
          await page.evaluate(k => window.MIA_DESK_V2.select(k), key);
          await page.waitForSelector('.dv-casebody .dv-factcard[data-step="levels"]', {timeout: 10000});
          const cards = await page.evaluate(() => [...document.querySelectorAll('.dv-casebody .dv-factcard')].filter(n => !n.hidden && !n.classList.contains('is-more') && !n.classList.contains('dv-morecard'))
            .map(n => { const r = n.getBoundingClientRect(); return {step: n.dataset.step || n.className, order: Number(n.style.order), l: Math.round(r.left), t: Math.round(r.top)}; }).sort((a, b) => a.order - b.order));
          assert.equal(cards[0].step, 'levels', `Levels is first: ${JSON.stringify(cards)}`);
          assert.ok(cards.every(c => c.l >= cards[0].l - 1 && c.t >= cards[0].t - 1), `Levels sits top-left: ${JSON.stringify(cards)}`);
          const ranks = cards.map(c => RANK.indexOf(c.step)).filter(i => i >= 0);
          assert.deepEqual(ranks, [...ranks].sort((a, b) => a - b), `the cards follow the priority order: ${JSON.stringify(cards.map(c => c.step))}`);
          const lines = await page.locator('[data-testid="levels-card"] li').evaluateAll(ns => ns.map(n => n.dataset.level));
          assert.equal(lines[0], key.startsWith('pos:') ? lines[0] : 'entry');
          assert.ok(lines.includes('stop'), `the stop is on the card: ${lines}`);
          if (key === 'q:25100') assert.deepEqual(lines.filter(l => /^T\d/.test(l)), ['T1', 'T2', 'T3', 'T4'], `every target, not only T1-T3: ${lines}`);
          // the header keeps only T1-T3 (one compact line); T4 is on the card alone
          if (key === 'q:25100') assert.equal(await page.locator('.dv-ticket .dv-lvl[data-field="target"]').count(), 3, 'the header line stays at T1-T3');
          await ctx.close();
        });
      }
    }
    await check('T-1437: a held row shows its premium from the server display quote (no ticking age while fresh)', async () => {
      const {ctx, page} = await open({width: 1366, height: 768}, body => {
        for (const i of body.queue?.held || []) { delete i.liquidity; } for (const i of body.queue?.held || []) i.quote_display = {display_only: true, state: 'LIVE', bid: 21.5, ask: 22.5, ltp: 22, as_of: new Date(T0 - 20000).toISOString(), age_s: 20, reason: null};
      });
      const text = await page.evaluate(() => document.querySelector('#desk-v2 .dv-row[data-key="q:25250"]')?.textContent || '');
      assert.match(text, /22\.50/, `the held row shows the premium: ${text}`);
      assert.doesNotMatch(text, /\d+ s/, `a fresh quote shows no seconds counter (T-1445): ${text}`);
      assert.doesNotMatch(text, /no live quote/, text);
      await ctx.close();
    });
    await check('T-1311 / T-1327: a position row and its Levels card use MIA levels, your GTT apart, and name the stream last trade', async () => {
      const {ctx, page} = await open({width: 1366, height: 768}, body => {
        const p = (body.active || []).find(x => x.key === 'p3');
        // an old last trade (900 s) the server calls fresh (synced, the stream vouches for it): never STALE by its age alone
        Object.assign(p, {current_stop: 92, current_stop_source: 'MIA_RULE', targets: [125, 140], quote_stale: false, quote_age_seconds: 900,
          level_sources: {mia: {source: 'MIA_RULE', stop: 92, initial_stop: 90, targets: [125, 140]}, yours: {source: 'BROKER_GTT', gtt_stop: 85, gtt_target: 150, own_stop: null}},
          broker_gtt: {status: 'AVAILABLE', triggers: [{label: 'STOP_TRIGGER', trigger: 85, price: 84.9, quantity: 65, covers_position: true}, {label: 'TARGET_TRIGGER', trigger: 150, price: 149.9, quantity: 65, covers_position: true}]},
          price: {ltp: 110, source: 'KITE_WS_TICK_LAST', label: 'last trade 11:20:05 · Kite stream (no trade since)', age_seconds: 900, delayed: true}});
      });
      const row = await page.evaluate(() => document.querySelector('#desk-v2 .dv-row[data-key="pos:p3"]')?.textContent || '');
      assert.match(row, /last trade 11:20:05 · Kite stream \(no trade since\)/, row);
      assert.doesNotMatch(row, /Kite snapshot/, `the stream's last trade is not a snapshot: ${row}`);
      assert.doesNotMatch(row, /STALE|paused/, `the stream's last trade is not stale-paused: ${row}`);
      assert.match(row, /SL 92\.00 · T1 125\.00 · your GTT SL 85\.00 \/ T 150\.00/, row);
      await page.evaluate(() => window.MIA_DESK_V2.select('pos:p3'));
      await page.waitForSelector('[data-testid="levels-card"]', {timeout: 10000});
      const caseText = await page.evaluate(() => document.querySelector('#desk-v2')?.innerText || '');
      assert.doesNotMatch(caseText, /alerts paused/, 'the case does not say alerts are paused for a last-trade price');
      const card = await page.locator('[data-testid="levels-card"] li').evaluateAll(ns => ns.map(n => [n.dataset.level, n.textContent]));
      const at = k => (card.find(([l]) => l === k) || [])[1] || '';
      assert.match(at('stop'), /92\.00/, JSON.stringify(card));
      assert.match(at('T1'), /125\.00/, `T1 is MIA's first target, never the GTT target: ${JSON.stringify(card)}`);
      assert.match(at('yours'), /^Your GTT.*SL 85\.00 \/ T 150\.00/, JSON.stringify(card));
      assert.ok(!card.some(([l, t]) => /^T\d/.test(l) && /150\.00/.test(t)), `the GTT target is no T level: ${JSON.stringify(card)}`);
      await ctx.close();
    });
    await check('code review 23 Oct #1: a last-trade price the server calls stale (dead feed) shows STALE, never frozen fresh', async () => {
      const {ctx, page} = await open({width: 1366, height: 768}, body => {
        const p = (body.active || []).find(x => x.key === 'p3');
        Object.assign(p, {quote_stale: true, quote_state: 'STALE', quote_age_seconds: 900,
          price: {ltp: 110, source: 'KITE_WS_TICK_LAST', label: 'last trade 11:20:05 · Kite stream (no trade since)', age_seconds: 900, delayed: true, stale: true}});
      });
      const row = await page.evaluate(() => document.querySelector('#desk-v2 .dv-row[data-key="pos:p3"]')?.textContent || '');
      assert.match(row, /STALE · 15 min/, `the server's stale answer is shown (old code hid it for a last trade): ${row}`);
      await ctx.close();
    });
    await check('closed market: after the close a held card names its last premium, its time and the distance to entry', async () => {
      await fetch(`${base}__fixture/session?mode=CLOSED`);
      try {
        const {ctx, page} = await open({width: 1366, height: 768}, body => {
          for (const i of body.queue?.held || []) {
            delete i.liquidity;
            i.quote_display = {display_only: true, state: 'MARKET_CLOSED', bid: 103.8, ask: 104.2, ltp: 104, as_of: new Date(istAt('15:29')).toISOString(),
              age_s: 14460, reason: 'market closed: last premium of 15:29 IST', last_premium: 104, vs_entry_pct: 4};
          }
        }, istAt('19:30'));
        await page.evaluate(() => window.MIA_DESK_V2.select('q:25250'));
        await page.waitForSelector('.dv-ticket [data-act="dist"]', {timeout: 10000});
        const dist = await page.locator('.dv-ticket [data-act="dist"]').first().textContent();
        assert.match(dist, /last premium ₹104\.00 at 15:29 \(market closed\) · 4\.0% above entry/, `header: ${dist}`);
        const caseText = await page.evaluate(() => document.querySelector('#desk-v2')?.innerText || '');
        assert.doesNotMatch(caseText, /distance to entry unknown|NOW UNKNOWN/, 'no unknown distance after the close');
        const ev = await page.locator('.dv-casebody [data-step="evidence"]').first().evaluate(n => n.textContent);
        // T-1561: the fact formatter says it as a sentence (capital L) but keeps the paise, "(market closed)" and the distance
        assert.match(ev, /Last premium ₹104\.00 at 15:29 \(market closed\), 4\.0% above entry/, `Evidence: ${ev}`);
        assert.doesNotMatch(ev, /premium ₹104 at|at 15:29, 4\.0%/, `no copy of the line without its paise or "(market closed)": ${ev}`);
        assert.doesNotMatch(ev, /no live quote/, `Evidence: ${ev}`);
        await ctx.close();
      } finally {
        await fetch(`${base}__fixture/session?mode=LIVE`);
      }
    });
    await check('T-1437: a held row with no display quote still says why instead of a bare price', async () => {
      const {ctx, page} = await open({width: 1366, height: 768}, body => {
        for (const i of body.queue?.held || []) { delete i.liquidity; } for (const i of body.queue?.held || []) i.quote_display = {display_only: true, state: 'UNAVAILABLE', reason: 'the live quote is being fetched in the background'};
      });
      const text = await page.evaluate(() => document.querySelector('#desk-v2 .dv-row[data-key="q:25250"]')?.textContent || '');
      assert.match(text, /no live quote \(the live quote is being fetched/, text);
      await ctx.close();
    });
  } finally {
    await browser.close();
    f.server.close();
  }
  if (failures.length) { console.log(`FAILED ${failures.length}`); process.exit(1); }
  console.log('ALL PASSED');
})();
