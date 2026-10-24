// T-1348 (owner 22 Oct 2026 ~15:00-15:40: "redo the entire desk left section and make it more optimised and remove
// unwanted filters and keep only relevant details"; "we should have card of enough size to show up details properly";
// "simplfy the list as its currently it stays in different phases"; "lets skip hard to exit trades ... keep on left menu
// but folded at the footer bar"; "redesign the header of the panel too"; "we can have these details in one card";
// "reduce the size of cards, keep them of same height, 10 cards at max in 2 rows") with T-1357 (Held by backtest) and
// T-1359 (plain words) on the Desk; spec docs/designs/T-1361-ux-redesign.md 2.1 (owner-approved 22 Oct).
// SIMULATED fixture (desk-fixture.cjs) with a fixed page clock (11:30 IST), real browser clicks, 1366x768 and 1920x1080.
// Fails on the old Desk: it had stage / segment / tier chips, the Watchlist panel, To decide / Watching / Ended lanes,
// 64 px rows, a 5-6 line header, six level tiles and step panels of content height.
// Owner rule 22 Oct ~16:00 ("our ui will keep changing ... let's not hardcode it's layout"): the checks are behaviour and
// the trader's needs (facts present, nothing cut or overlapping, legible type, actions work, approve needs the reason,
// rows never lost); sizes are read from desk-v2.css's one layout block, never repeated here.
// T-1401 (T-1394 6.2, owner-approved space-optimised List): the sections are My trades, Decide now, Waiting for entry and
// the folded footer (Done today, Hard to exit, Held by backtest); the header row became the KPI strip (Decide now, Losses
// in a row, NIFTY side) whose drawers hold the details.
// T-1580 (lead decision 24 Oct): the sections are My trades, Ready to take, Take with care (never folded: thin and held
// cards, approve needs a written reason), Waiting for entry price, Watch only and the folded Finished.
// Run (WSL): node tests/e2e/desk-left-column-ui.cjs   env: PLAYWRIGHT_MODULE, SHOTS (screenshots dir). Exit 0 = passed.
const assert = require('node:assert/strict');
const path = require('node:path');
const fs = require('node:fs');
const {createServer, T0} = require('./desk-fixture.cjs');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || '/opt/marketmind/mia/web/node_modules/@playwright/test');
const SHOTS = process.env.SHOTS || path.join(require('node:os').tmpdir(), 'desk-left-column-shots');
fs.mkdirSync(SHOTS, {recursive: true});
const iso = minAgo => new Date(T0 - minAgo * 60000).toISOString();
let browser, base;
const failures = [], measures = {};
async function check(label, fn) {
  try { await fn(); console.log(`[PASS] ${label}`); } catch (e) { console.log(`[FAIL] ${label}: ${e.message}`); failures.push(label); }
}
const C = ['GREEN', 'AMBER', 'RED', 'GREY'];
// T-1359 list form (server contract 22 Oct): q = [colour, answer] in question order, next, rs = [at stop, at T1, at T2, lots]
const plain = {q: [['GREEN', 'Yes: 58 of 100 past setups reached T1 (SIMULATED)'], ['AMBER', 'About the same: gain Rs 1,950 vs loss Rs 1,433'],
  ['RED', 'No: the spread is wide (2.1%)'], ['GREY', 'Unknown: no live quote']], next: 'Waiting for the option to reach Rs 112.00 (0.8% away).', rs: [-1433, 1950, 3120, 3]};
// the fixture's /monitor plus: the plain block on every idea, a thin-only card in queue.hard_to_exit (server T-1348
// shape), a held card the server marks OVERRIDE (T-1357), a card whose live premium is already under its own stop
async function withCards(page) {
  await page.route('**/api/orchestrator/monitor?**', async route => {
    const resp = await route.fetch(); const body = await resp.json();
    const b = body.queue.items[1];
    const thin = {...b, event_id: 'thin1348', title: 'SIMULATED THIN', event_at: iso(4),
      payload: {...b.payload, idea_id: 'i-thin1348', contract: {...b.payload.contract, tradingsymbol: 'NIFTY26OCT24900CE', display_name: 'NIFTY OCT 24900 CE'}},
      hard_to_exit: {code: 'LIQUIDITY_THIN', verdict: 'THIN', line: 'hard to exit: volume 2 lots below minimum 100', entry_alert: true},
      risk_gate: {verdict: 'BLOCK', checks: [{name: 'option_volume', label: 'Option volume', status: 'FAIL', limit: 100, unit: 'lots'}], reasons: ['Option volume: volume 2 lots vs minimum 100']},
      approval: {state: 'OVERRIDE', never: [], min_override_chars: 10},
      liquidity: {verdict: 'THIN', bid: 99.5, ask: 100.5, as_of: iso(0.05), lot_size: 65, spread_pct: 1, volume_lots: 2, oi_lots: 900, reasons: ['volume 2 lots below minimum 100']}};
    const held = {...b, event_id: 'held1348', title: 'SIMULATED HELD', event_at: iso(6), status: 'HELD_BACKTEST',
      payload: {...b.payload, idea_id: 'i-held1348', contract: {...b.payload.contract, tradingsymbol: 'NIFTY26OCT24800CE', display_name: 'NIFTY OCT 24800 CE'},
        backtest_hold: {code: 'NEGATIVE_EXPECTANCY_AFTER_COSTS', reason: 'expectancy below the minimum', family: 'STAGED_BREAKOUT', n: 406, t1_rate: 0.41, break_even_rate: 0.49,
          expectancy_after_costs: -211, stressed: -298, sessions: 120, as_of: '2026-10-21'}}};
    // T-1578: as the live /monitor sends it, the held card carries NO approval state (monitor annotates pending rows only);
    // the Desk then applies the approve route's rule, risk.yaml backtest_gate.allow_override (set below)
    const past = {...b, event_id: 'pastsl1348', title: 'SIMULATED PAST SL', event_at: iso(2),
      payload: {...b.payload, idea_id: 'i-past1348', contract: {...b.payload.contract, tradingsymbol: 'NIFTY26OCT25350CE', display_name: 'NIFTY OCT 25350 CE'}},
      liquidity: {verdict: 'OK', bid: 77, ask: 78, as_of: iso(0.05), lot_size: 65, spread_pct: 1.2, volume_lots: 400, oi_lots: 5200}};
    // a contract waiting for its trigger: its event (10:00) spot is 1 h 30 min old; the premium is live (quote_display, 20 s)
    const watchC = {event_id: 'wc1348', category: 'OPTION_IDEA', status: 'PENDING_APPROVAL', event_at: iso(90), title: 'SIMULATED WATCH',
      payload: {symbol: 'NIFTY', event_type: 'WATCHLIST', idea_id: 'i-wc1348', contract: {...b.payload.contract, tradingsymbol: 'NIFTY26OCT25450CE', display_name: 'NIFTY OCT 25450 CE'},
        detail: {level: 25300, spot: 25184.3}},
      quote_display: {display_only: true, state: 'LIVE', ltp: 41.2, ask: 41.5, bid: 41, as_of: iso(20 / 60), source: 'ws'}};
    body.queue.watch = [...(body.queue.watch || []), watchC];
    for (const it of body.queue.items) it.plain = plain;
    body.queue.items = [...body.queue.items, past];
    body.queue.hard_to_exit = [thin];
    body.queue.held = [...(body.queue.held || []), held];
    await route.fulfill({response: resp, json: body});
  });
  await page.route('**/api/orchestrator/ideas/config', async route => {
    const resp = await route.fetch(); const body = await resp.json();
    body.parameters = {staged: {earliest: '09:45', latest_watch: '14:30', idea_expiry: '15:00'}};
    body.backtest_gate = {mode: 'enforce_negative', allow_override: true};   // T-1578: risk.yaml as on the live machine
    await route.fulfill({response: resp, json: body});
  });
  await page.route('**/api/orchestrator/risk-day', async route => {
    const resp = await route.fetch(); const body = await resp.json();
    body.pattern = {enabled: true, status: 'WARN', facts: {losses_in_a_row: 3, realised_net: -2400}, checks: [], warnings: []};
    await route.fulfill({response: resp, json: body});
  });
}
async function open(width, height, storage) {
  const ctx = await browser.newContext({viewport: {width, height}, timezoneId: 'Asia/Kolkata'});
  await ctx.clock.setFixedTime(new Date(T0));
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', e => errors.push(String(e)));
  if (storage) await page.addInitScript(s => { for (const [k, v] of Object.entries(s)) localStorage.setItem(k, v); }, storage);
  await withCards(page);
  await page.goto(`${base}?desk=v2`);
  await page.waitForSelector('.dv-lane[data-lane="decide"] .dv-row', {state: 'attached', timeout: 30000});
  await page.waitForSelector('.dv-lane[data-lane="care"] .dv-row', {state: 'attached', timeout: 15000});
  page.errors = errors;
  return {ctx, page};
}
const rowText = (page, key) => page.locator(`.dv-row[data-key="${key}"]`).innerText();
// a long section renders only its visible window: scroll the list to that card's place (no card is ever lost); the
// Waiting for entry rows open from its head first (at 1366 the head is the whole section)
async function scrollToIdea(page, key) {
  const lane = await page.evaluate(k => window.MIA_DESK_V2.model().lanes.find(l => l.rows.some(r => r.key === k))?.id, key);
  if (lane === 'entry' && await page.locator('.dv-lanenear[aria-expanded="false"]').count()) await page.locator('.dv-lanenear').click();
  await page.evaluate(([k, id]) => { const lane = document.querySelector(`.dv-lane[data-lane="${id}"] .dv-lanerows`), list = document.querySelector('.dv-list');
    const keys = window.MIA_DESK_V2.model().lanes.find(l => l.id === id).rows.map(r => r.key);
    const pitch = parseFloat(getComputedStyle(document.getElementById('desk-v2')).getPropertyValue('--dv-row'));
    list.scrollTop = lane.getBoundingClientRect().top - list.getBoundingClientRect().top + list.scrollTop + keys.indexOf(k) * pitch - 60; list.dispatchEvent(new Event('scroll')); }, [key, lane]);
  await page.locator(`.dv-row[data-key="${key}"]`).waitFor({timeout: 5000});
}

(async () => {
  const f = createServer();
  await new Promise(r => f.server.listen(0, '127.0.0.1', r));
  base = `http://127.0.0.1:${f.server.address().port}/`;
  browser = await chromium.launch({headless: true});
  try {
    await check('sections: My trades, Ready to take, Take with care (never folded), Waiting for entry price, Watch only, a folded Finished; no stage / segment / tier chips, Watchlist or date tabs', async () => {
      const {ctx, page} = await open(1366, 768);
      const order = await page.locator('.dv-lane').evaluateAll(ns => ns.filter(n => !n.hidden).map(n => n.dataset.lane));
      assert.deepEqual(order, ['active', 'decide', 'care', 'entry', 'watch', 'done']);
      assert.equal(await page.locator('.dv-lane[data-lane="done"]').getAttribute('data-folded'), '1', 'Finished folded by default');
      assert.equal(await page.locator('.dv-lane[data-lane="care"] .dv-lanefold').count(), 0, 'Take with care has no fold');
      assert.deepEqual(await page.locator('.dv-lane .dv-lanetitle').evaluateAll(ns => ns.map(n => n.textContent)),
        ['My trades', 'Ready to take', 'Take with care', 'Waiting for entry price', 'Watch only', 'Finished']);
      assert.equal(await page.locator('.dv-stagestrip, .dv-desktabs, .dv-filtermenu, .dv-listhead, #dv-watchpanel, #dv-wcards-toggle, .dv-endday, .dw-otw, .dv-lane[data-lane="watching"], .dv-lane[data-lane="approve"]').count(), 0,
        'old Desk: stage chips, desk tabs, the tier filter, the Watchlist and Options to watch, the Ended date picker, separate lanes');
      assert.equal((await page.locator('.dv-lane[data-lane="care"] .dv-lanehead .num').textContent()).trim(),
        String(await page.evaluate(() => window.MIA_DESK_V2.model().lanes.find(l => l.id === 'care').total)));
      assert.equal(await page.locator('.dv-lane[data-lane="care"] :is(.dv-row[data-key="q:thin1348"], .dv-row[data-key="q:held1348"])').count(), 2, 'thin and held cards: Take with care, visible');
      assert.equal(await page.locator(':is(.dv-lane[data-lane="decide"], .dv-lane[data-lane="entry"]) :is(.dv-row[data-key="q:thin1348"], .dv-row[data-key="q:held1348"])').count(), 0, 'thin and held cards are not Ready to take');
      assert.deepEqual(page.errors, []);
      await ctx.close();
    });
    await check('Decide now: every card says its phase; a card already past its own stop says PAST SL in red and sorts after the cards to decide', async () => {
      const {ctx, page} = await open(1366, 768);
      // the section order as the Desk draws it (a long list renders only its visible window, so read the drawn model)
      const keys = await page.evaluate(() => window.MIA_DESK_V2.model().lanes.find(l => l.id === 'decide').rows.map(r => r.key));
      await scrollToIdea(page, 'q:pastsl1348');
      const past = keys.indexOf('q:pastsl1348'), decide = keys.indexOf('q:25100');
      assert.ok(past > decide && decide >= 0, `past-SL after the cards to decide: ${keys.join(' ')}`);
      const t = await rowText(page, 'q:pastsl1348');
      assert.match(t, /PAST SL before entry/);
      const tone = await page.locator('.dv-row[data-key="q:pastsl1348"] .dv-tag', {hasText: 'PAST SL before entry'}).getAttribute('class');
      assert.match(tone, /t-crit/);
      assert.match(await rowText(page, 'q:25100'), /(WAITING [\d.]+% away|ENTRY REACHED|CHASE [\d.]+% past)/, 'a phase chip on a card to decide');
      await ctx.close();
    });
    await check('waiting for entry: the live premium with no ticking age, the event spot with its time and age (never as live), the entry window in the case', async () => {
      const {ctx, page} = await open(1366, 768);
      await scrollToIdea(page, 'watch:wc1348');
      const card = page.locator('.dv-row[data-key="watch:wc1348"]');
      const t = await card.innerText();
      assert.match(t, /premium 41\.50 · ask/, t);
      assert.match(t, /NIFTY 25,184\.30 at 10:00 \(event spot, 1 h 30 min old\)/, t);
      assert.match(t, /% to trigger \(from the 10:00 spot\)/, t);
      assert.doesNotMatch(t, /NIFTY 25,184\.30 · watching since/, 'old card: the event spot read like a live price');
      await card.click();
      await page.waitForFunction(() => document.querySelector('.dv-case')?.dataset.case === 'watch:wc1348');
      await page.waitForFunction(() => /Entry window\s*09:45–15:00 IST/.test(document.querySelector('.dv-case').textContent));
      assert.match(await page.locator('.dv-case').textContent(), /Premium now\s*41\.50/);
      assert.deepEqual(page.errors, []);
      await ctx.close();
    });
    for (const [w, h] of [[1366, 768], [1920, 1080]]) {
      await check(`${w}x${h}: every list card is the same height (the CSS card size), none overlaps, the contract is never cut, the type is legible`, async () => {
        const {ctx, page} = await open(w, h);
        const v = await page.evaluate(() => {
          const root = document.getElementById('desk-v2');
          const css = name => getComputedStyle(root).getPropertyValue(name).trim();
          const probe = document.createElement('div'); probe.style.width = 'var(--dv-listw, var(--list-w))'; root.appendChild(probe);
          const listW = probe.getBoundingClientRect().width; probe.remove();
          const els = [...document.querySelectorAll('.dv-list .dv-row')].filter(n => n.offsetHeight);
          const rows = els.map(n => n.getBoundingClientRect()).sort((a, b) => a.top - b.top);   // a long list is absolutely placed
          return {pitch: parseFloat(css('--dv-row')), heights: [...new Set(rows.map(r => Math.round(r.height)))],
            overlap: rows.some((r, i) => i && rows[i - 1].bottom > r.top + 0.5 && rows[i - 1].left === r.left),
            cut: els.flatMap(n => [...n.querySelectorAll('.dv-rname, .dv-rlvl')]).filter(n => n.scrollWidth > n.clientWidth + 1).map(n => n.textContent),
            list: document.querySelector('.dv-listcol').getBoundingClientRect().width, listW,
            sizes: [...new Set(els.flatMap(n => [...n.querySelectorAll('.dv-rname, .dv-rsub, .dv-rlvl, .dv-rdist')].map(x => parseFloat(getComputedStyle(x).fontSize))))]};
        });
        measures[`${w} card`] = v;
        assert.deepEqual(v.heights, [Math.round(v.pitch)], `one card size, the CSS one: ${JSON.stringify(v)}`);
        assert.equal(v.overlap, false, 'cards never overlap');
        assert.deepEqual(v.cut, [], `contract or levels cut at ${w}: ${v.cut.join(', ')}`);
        assert.ok(Math.abs(v.list - v.listW) <= 2, `the left column follows its CSS width (${v.list} vs ${v.listW})`);
        assert.ok(v.sizes.every(s => [12, 14, 16, 20].includes(s)), `type scale 12/14/16/20: ${v.sizes}`);
        await page.locator('.dv-row[data-key="q:25100"]').click();
        await page.waitForFunction(() => document.querySelector('.dv-case')?.dataset.case === 'q:25100' && document.querySelector('.dv-casebody')?.dataset.cols);
        await page.screenshot({path: path.join(SHOTS, `desk-left-column-${w}.png`)});
        await ctx.close();
      });
    }
    for (const [w, h] of [[1366, 768], [1920, 1080]]) {
      await check(`${w}x${h}: header rows, the case card and the case cards fit without overlap; key facts and the decision on screen; cards one height, the four questions and money first, the rest behind More`, async () => {
        const {ctx, page} = await open(w, h);
        await page.locator('.dv-row[data-key="q:25100"]').click();
        await page.waitForFunction(() => document.querySelector('.dv-case')?.dataset.case === 'q:25100' && document.querySelector('.dv-casebody')?.dataset.cols);
        await page.waitForTimeout(300);
        const v = await page.evaluate(() => {
          const box = n => { const r = n.getBoundingClientRect(); return {l: r.left, t: r.top, r: r.right, b: r.bottom, h: r.height}; };
          const over = (a, b) => a.l < b.r - 0.5 && b.l < a.r - 0.5 && a.t < b.b - 0.5 && b.t < a.b - 0.5;
          const inView = r => r.t >= 0 && r.b <= innerHeight + 0.5 && r.l >= 0 && r.r <= innerWidth + 0.5;
          const blocks = ['.dv-kpis', '.dv-casetop', '.dv-ticket', '.dv-casebody'].map(s => document.querySelector(s)).filter(n => n && n.offsetHeight).map(box);
          const body = document.querySelector('.dv-casebody'), bb = box(body);
          const cards = [...body.children].flatMap(n => (getComputedStyle(n).display === 'contents' ? [...n.children].flatMap(c => (getComputedStyle(c).display === 'contents' ? [...c.children] : [c])) : [n]))
            .filter(n => n.offsetHeight && !n.classList.contains('dv-boxstore'));
          const cb = cards.map(box);
          const facts = [...document.querySelectorAll('.dv-ticket [data-field="entry"], .dv-ticket [data-field="stop"], .dv-ticket [data-field="target"], .dv-ticket [data-field="now"], .dv-ticket [data-field="age"], .dv-ticket .dv-hdec button')]
            .filter(n => n.offsetWidth);
          const chips = [...document.querySelectorAll('.dv-casetop .dv-banner, .dv-tools > *')].filter(n => !n.hidden && n.offsetWidth).map(box);
          return {blocksOverlap: blocks.some((a, i) => blocks.some((b, j) => j > i && over(a, b))),
            hdrChipsOverlap: chips.some((a, i) => chips.some((b, j) => j > i && over(a, b))),
            facts: facts.map(n => n.dataset.field || n.textContent.trim()), factsInView: facts.every(n => inView(box(n))),
            cardH: [...new Set(cb.map(r => Math.round(r.h)))], cardsOverlap: cb.some((a, i) => cb.some((b, j) => j > i && over(a, b))),
            cardsFit: cb.every(r => r.t >= bb.t - 0.5 && r.b <= bb.b + 0.5), n: cards.length,
            first: [...cards].sort((x, y) => Number(x.style.order || 0) - Number(y.style.order || 0)).slice(0, 1).map(c => c.dataset.testid || c.dataset.step), names: cards.map(c => c.dataset.testid || c.dataset.step), more: Boolean(document.querySelector('[data-testid="more-cards"]'))};
        });
        measures[`${w} header/case`] = v;
        console.log(`[measure ${w}] ${JSON.stringify(v)}`);
        assert.equal(v.blocksOverlap, false, 'the KPI strip, the top line (states, tools), the case card and the case cards never overlap');
        assert.equal(v.hdrChipsOverlap, false, 'the state lines and the tools never overlap');
        // T-1445: a fresh card has no age chip (desk-no-timers-ui.cjs); the age shows only when stale
        for (const f of ['entry', 'stop', 'target', 'now', 'Track this trade']) assert.ok(v.facts.includes(f), `case card shows ${f}: ${v.facts}`);
        assert.ok(v.factsInView, 'the key facts and the decision are inside the viewport');
        assert.equal(v.cardH.length, 1, `one case-card height: ${v.cardH}`);
        assert.equal(v.cardsOverlap, false, 'case cards never overlap');
        assert.ok(v.cardsFit, 'the shown case cards fit the pane without scrolling');
        assert.ok(v.n <= 10, `at most 10 cards (owner): ${v.n}`);
        // owner 23 Oct: the Levels card (entry, stop, every target) is first; the four questions and the money stay in the grid (by priority)
        assert.deepEqual(v.first, ['levels-card'], 'the Levels card comes first');
        assert.ok(v.names.includes('plain-card') && v.names.includes('money-card') || v.more, `the four questions and the money are in the grid or behind More: ${v.names}`);
        // at most LAYOUT.maxCards in the grid's rows; the rest behind More (n) (1920 holds every card of this case)
        if (w === 1366) assert.ok(v.more, 'the rest behind More (n)');
        if (v.more) {
          await page.locator('[data-testid="more-cards"]').click();
          await page.waitForFunction(() => document.querySelector('.dv-casebody')?.dataset.more === '1');
        }
        assert.ok(await page.locator('.dv-factcard[data-step="evidence"]').isVisible(), 'More opens the rest in place');
        await page.screenshot({path: path.join(SHOTS, `desk-case-cards-${w}.png`)});
        await ctx.close();
      });
    }
    await check('KPI strip: Decide now (its drawer has the counts of today and Review › Watching), NIFTY side and the loss warning as Losses in a row (advisory); no header row or loss banner', async () => {
      const {ctx, page} = await open(1366, 768);
      await page.waitForSelector('.ui-kpis[data-kpi-ready="true"]', {timeout: 15000});
      assert.equal(await page.locator('.dv-hdrrow, .dv-dayline, .dv-losschip').count(), 0, 'old Desk: the header chip row');
      await page.locator('.ui-kpi[data-kpi="decide"]').click();
      const d = page.locator('.ui-drawer[data-open="true"]');
      await d.waitFor({timeout: 5000});
      assert.match(await d.innerText(), /\d+ open · \d+ to decide · (\d+ alerts today|alerts —)[\s\S]*Review › Watching/);
      await page.keyboard.press('Escape');
      const loss = page.locator('.ui-kpi[data-kpi="losses"]');
      assert.equal(await loss.getAttribute('data-state'), 'act', 'amber: your losing-streak preference');
      assert.equal((await loss.locator('.ui-kpi-value').textContent()).trim(), '3');
      await loss.click();
      await d.waitFor({timeout: 5000});
      assert.match(await d.innerText(), /3 losing trades in a row today[\s\S]*(advisory|nothing is blocked)/i);
      assert.equal(await page.locator('.dv-banners .dv-lossban, .dv-noticeline').count(), 0, 'old Desk: the loss banner line and the F&O notice line');
      await ctx.close();
    });
    await check('plain words: four coloured answers (green / amber / red / grey) on the card dots and the first case card; money in rupees', async () => {
      const {ctx, page} = await open(1366, 768);
      assert.deepEqual(await page.locator('.dv-row[data-key="q:25100"] .dv-pdot').evaluateAll(ns => ns.map(n => n.dataset.tone)), ['good', 'care', 'bad', 'unk']);
      await page.locator('.dv-row[data-key="q:25100"]').click();
      const card = page.locator('[data-testid="plain-card"]');
      await card.waitFor({timeout: 10000});
      assert.deepEqual(await card.locator('.dv-plainq').evaluateAll(ns => ns.map(n => n.dataset.tone)), ['good', 'care', 'bad', 'unk']);
      assert.match(await card.innerText(), /Waiting for the option to reach Rs 112\.00/);
      assert.match(await page.locator('[data-testid="money-card"]').innerText(), /Lose at the stop\s+−₹1,433 per lot[\s\S]*your cash allows 3 lots/);
      assert.ok(await page.locator('.dv-ticket .dv-qmark').count() >= 2, 'a "?" with the glossary line on the levels');
      // T-1377 (owner 22 Oct): a card opens its lower detail area in place; the other cards keep their size
      const money = page.locator('[data-testid="money-card"]');
      const [h0, m0] = [(await card.boundingBox()).height, (await money.boundingBox()).height];
      await card.locator('[data-testid="card-open"]').click();
      await page.waitForFunction(() => document.querySelector('[data-testid="plain-card"]')?.dataset.open === '1');
      const [h1, m1] = [(await card.boundingBox()).height, (await money.boundingBox()).height];
      assert.ok(h1 > h0 + 20, `the opened card grows (${h0} -> ${h1})`);
      assert.ok(Math.abs(m1 - m0) <= 1, `the other cards keep their size (${m0} -> ${m1})`);
      assert.equal(await card.locator('[data-testid="card-open"]').getAttribute('aria-expanded'), 'true');
      await ctx.close();
    });
    await check('Take with care: the hard-to-exit and held cards show their chip; approving either needs the written reason, said in plain words', async () => {
      const {ctx, page} = await open(1366, 768);
      for (const [key, chip, why] of [['q:thin1348', /HARD TO EXIT/, /Approve needs a reason: hard to exit/], ['q:held1348', /BACKTEST SAYS THIS LOSES/, /Approve needs a reason: the backtest says this setup loses money after costs/]]) {
        const row = page.locator(`.dv-lane[data-lane="care"] .dv-row[data-key="${key}"]`);
        await row.waitFor({state: 'visible', timeout: 5000});
        assert.match(await row.innerText(), chip);
        // the held card's figures: its tooltip and the case file (the card line shows its levels like every card to take)
        if (key === 'q:held1348') assert.match(await row.locator('.dv-rlvl').getAttribute('title'), /STAGED_BREAKOUT · n 406 · T1 41% vs break-even 49% · expectancy −₹211\/lot after costs \(stressed −₹298\)/);
        await row.click();
        await page.waitForFunction(k => document.querySelector('.dv-case')?.dataset.case === k, key);
        assert.ok(await page.locator('.dv-case button', {hasText: /write a reason/}).count() > 0, `${key}: approve asks for the written reason`);
        const text = await page.locator('.dv-case').textContent();
        assert.match(text, why);
        assert.doesNotMatch(text, /allow_override is off|HELD: not approvable|not approvable/i, 'old Desk: a held card always said not approvable');
      }
      await ctx.close();
    });
    await check('the left column can be widened by dragging its edge, remembered on this browser', async () => {
      const {ctx, page} = await open(1366, 768);
      const before = (await page.locator('.dv-listcol').boundingBox()).width;
      const g = await page.locator('.dv-listgrip').boundingBox();
      await page.mouse.move(g.x + g.width / 2, g.y + 200); await page.mouse.down();
      await page.mouse.move(g.x + 80, g.y + 200, {steps: 4}); await page.mouse.up();
      const after = (await page.locator('.dv-listcol').boundingBox()).width;
      assert.ok(after >= before + 60, `${before} -> ${after}`);
      await page.reload(); await page.waitForSelector('.dv-lane[data-lane="decide"] .dv-row');
      assert.ok(Math.abs((await page.locator('.dv-listcol').boundingBox()).width - after) <= 2, 'remembered');
      await ctx.close();
    });
    await check('phone: two tabs (Trades, Ideas); Finished folds there too, Take with care never', async () => {
      const {ctx, page} = await open(390, 844);
      assert.deepEqual(await page.locator('.dv-tabs button').evaluateAll(ns => ns.map(n => n.textContent.replace(/\s*\d+$/, ''))), ['Trades', 'Ideas']);
      await page.locator('.dv-tabs button', {hasText: /^Ideas/}).click();
      assert.equal(await page.locator('.dv-lane[data-lane="done"]').getAttribute('data-folded'), '1');
      assert.equal(await page.locator('.dv-lane[data-lane="care"] .dv-lanefold').count(), 0);
      assert.ok(await page.evaluate(() => document.scrollingElement.scrollWidth <= innerWidth + 1), 'no sideways scroll');
      await ctx.close();
    });
  } finally { await browser.close(); f.server.close(); }
  console.log(`[measures] ${JSON.stringify(measures)}`);
  if (failures.length) { console.error(`FAILED ${failures.length}: ${failures.join('; ')}`); process.exit(1); }
  console.log('desk-left-column-ui: all passed');
})().catch(e => { console.error(e); process.exit(1); });
