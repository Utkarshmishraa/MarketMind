// T-1512 (owner, 23 Oct 22:20: "data in the card details seems like a dump with no proper display format and plain text
// all across"). SIMULATED fixture (desk-fixture.cjs) inside the shell stand-in, page clock fixed (11:30 IST), 1366x768,
// real clicks. The idea q:25100 carries the live shapes the owner saw: a family backtest "family STAGED_BREAKDOWN PE ·
// n 29279 · T1 55% · -₹355/lot", a backtest-gate hold "HOLD · STAGED_BREAKDOWN is UNPROVEN · mode enforce_negative",
// the server's plain block (Four questions, Money) and an AI note in markdown ("**Why it fired:**", a list).
// Checks the trader's needs on every case card of that idea:
//  - FUNCTIONAL: no internal code (SCREAMING_CASE / snake_case, the shared plain-words rule), no markdown symbol, no
//    '·'-joined dump and no shouting status word (UNAVAILABLE, UNPROVEN, MODELLED, HOLD, PASS ...) in a fact value;
//    numbers grouped (29,279; ₹ amounts; "per lot"); the AI note renders bold and a list as text, never raw markdown;
//    the KPI drawer lists its basis as label | value rows.
//  - UX: fact values in the normal proportional font (not monospace) with labels and values in aligned columns; a
//    collapsed card shows at most 4 facts and keeps the rest hidden; "Show details" shows them under small headings.
//  - Inner scroll of collapsed cards at 1366 is measured and printed. The card height is the grid's (T-1513 RECURRING,
//    owner of the no-inner-scroll rule for web and Desk), so an overflow is reported as T-1513, not failed here.
// Fails on the old code: the Evidence card printed every line in monospace as "family STAGED_BREAKOUT · n 0 ·
// UNPROVEN", "PASS · 1 of 2 evaluated · edge NONE SHOWN", "below chance (... MODELLED)"; the AI note printed
// "**Why it fired:**"; the KPI drawer printed "Source: … · updated …" as one line; there was no details group.
// Run (WSL): node tests/e2e/desk-card-format-ui.cjs   env: PLAYWRIGHT_MODULE. Exit 0 = passed.
const assert = require('node:assert/strict');
const {createServer, T0} = require('./desk-fixture.cjs');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || '/opt/marketmind/mia/web/node_modules/@playwright/test');

const failures = [];
async function check(label, fn) {
  try { await fn(); console.log(`[PASS] ${label}`); } catch (e) { console.log(`[FAIL] ${label}: ${e.message}`); failures.push(label); }
}
const AI_MD = '**Why it fired:** the SIMULATED price broke the opening range.\n\n- **What to check:** the stop at 80\n- Data quality: *SIMULATED fixture*\n\n1. first point\n2. second point';
const STATUS_CAPS = /\b(UNAVAILABLE|UNPROVEN|MODELLED|HOLD|HELD|PASS|FAIL|BLOCKED|INCOMPLETE|NONE SHOWN|LOSES MONEY|UNKNOWN|NOT ENTERED)\b/;
const plainBlock = {questions: [
  {id: 'made_money', question: 'Has this kind of setup made money before?', answer_text: 'No: STAGED_BREAKDOWN loses ₹355 per lot (MODELLED)', colour: 'RED', basis: 'backtest'},
  {id: 'gain_vs_loss', question: 'Is the possible gain bigger than the possible loss?', answer_text: 'Yes: 1.5 times', colour: 'GREEN'},
  {id: 'exit_easily', question: 'Can you get out easily?', answer_text: 'Yes: spread 0.5%', colour: 'GREEN'},
  {id: 'on_time', question: 'Is it still on time?', answer_text: 'UNAVAILABLE (no live quote)', colour: 'GREY'}],
  next_text: 'If you take it: buy above 100.00, stop 80.00', rupees: {at_stop: -1300, at_t1: 1950, at_t2: 3250, lots_cash_allows: 43}, label: 'Facts in plain words - not advice'};
const live = it => ({...it, plain: plainBlock,
  payload: {...it.payload, backtest_gate: {verdict: 'HOLD', reason: 'STAGED_BREAKDOWN is UNPROVEN', mode: 'enforce_negative', family: 'STAGED_BREAKOUT'}},
  backtest: {primary: 'MODELLED|5minute', family: 'STAGED_BREAKDOWN', side: 'PE', layers: {'MODELLED|5minute': {universe: {development: {n: 29279, t1_rate: 0.55, expectancy_rupees: -355}}}}}});

(async () => {
  const f = createServer();
  await new Promise(r => f.server.listen(0, '127.0.0.1', r));
  const base = `http://127.0.0.1:${f.server.address().port}`;
  const browser = await chromium.launch();
  try {
    const ctx = await browser.newContext({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});
    await ctx.clock.setFixedTime(new Date(T0));
    const page = await ctx.newPage();
    const errors = [];
    page.on('pageerror', e => errors.push(String(e)));
    await page.route('**/api/orchestrator/monitor?**', async route => {
      const resp = await route.fetch(); const body = await resp.json();
      body.queue.items = (body.queue.items || []).map(it => (it.event_id === '25100' ? live(it) : it));
      await route.fulfill({response: resp, json: body});
    });
    await page.route('**/api/orchestrator/inbox/25100', async route => {
      const resp = await route.fetch(); const body = await resp.json();
      await route.fulfill({response: resp, json: live(body)});
    });
    await page.route('**/api/orchestrator/desk/ai/explain**', route => route.fulfill({json: {available: true, ai: true, provider: 'SIMULATED model via AIAD (local model)', label: 'AI-written - please verify.', text: AI_MD}}));
    await page.goto(`${base}/__shell`);
    const frame = await (await page.waitForSelector('#f')).contentFrame();
    await frame.waitForSelector('.dv-row', {timeout: 30000});
    await frame.waitForFunction(() => typeof globalThis.MIA_FACTS?.factValue === 'function', null, {timeout: 10000});
    await frame.evaluate(() => window.MIA_DESK_V2.select('q:25100'));
    await frame.waitForFunction(() => document.querySelector('.dv-case')?.dataset.case === 'q:25100' && document.querySelector('.dv-casebody')?.dataset.cols
      && /29,279/.test(document.querySelector('.dv-factcard[data-step="evidence"]')?.textContent || ''), null, {timeout: 15000});
    const cards = () => frame.evaluate(() => {
      const body = document.querySelector('.dv-casebody');
      return [...body.querySelectorAll(':scope > .dv-flow > .dv-factcard, :scope > .dv-flow > .dv-fcols > .dv-factcard, :scope > .dv-side > *')]
        .filter(n => !n.hidden && !n.classList.contains('is-more') && n.offsetParent).map(n => ({
          key: n.dataset.step || n.className.split(' ')[0], open: n.dataset.open === '1', text: n.innerText,
          face: [...n.querySelectorAll(':scope > dl.dv-frows > .dv-frow')].map(r => ({label: r.querySelector('dt').textContent, value: r.querySelector('dd').textContent,
            font: getComputedStyle(r.querySelector('dd')).fontFamily, dtX: Math.round(r.querySelector('dt').getBoundingClientRect().left), ddX: Math.round(r.querySelector('dd').getBoundingClientRect().left)})),
          moreShown: [...n.querySelectorAll(':scope > .dv-fmore')].some(m => m.getClientRects().length > 0),
          scroll: n.scrollHeight - n.clientHeight}));
    });

    await check('every case card: no internal code, no markdown symbol, no "·" dump or shouting status word in a fact value', async () => {
      const list = await cards();
      assert.ok(list.length >= 5, `case cards on screen (${list.length})`);
      const rx = new RegExp(await frame.evaluate(() => globalThis.MIA_PLAIN.FORBIDDEN_SOURCE), 'g');
      for (const c of list) {
        assert.deepEqual(c.text.match(rx) || [], [], `${c.key}: internal codes in "${c.text.slice(0, 200)}"`);
        assert.doesNotMatch(c.text, /\*\*|__|^#+ /m, `${c.key}: markdown symbols`);
        for (const r of c.face) {
          assert.doesNotMatch(r.value, /·/, `${c.key} ${r.label}: a '·' dump "${r.value}"`);
          assert.doesNotMatch(r.value, STATUS_CAPS, `${c.key} ${r.label}: a status word in capitals "${r.value}"`);
          assert.doesNotMatch(r.label, /_/, `${c.key}: label "${r.label}"`);
        }
      }
    });
    await check('Evidence says the live dumps as sentences with grouped numbers', async () => {
      const ev = (await cards()).find(c => c.key === 'evidence');
      const by = Object.fromEntries(ev.face.map(r => [r.label, r.value]));
      assert.match(by.Backtest || '', /^Staged breakdown PE: 29,279 trades, T1 first 55%, −₹355 per lot/, JSON.stringify(by));
      assert.match(by.Checks || '', /^Passed: 1 of 2 checks ran/, JSON.stringify(by));
    });
    await check('fact values use the normal proportional font, labels and values in aligned columns', async () => {
      for (const c of (await cards()).filter(x => x.face.length > 1)) {
        for (const r of c.face) assert.doesNotMatch(r.font, /Mono|monospace|Consolas/i, `${c.key} ${r.label}: ${r.font}`);
        assert.equal(new Set(c.face.map(r => r.dtX)).size, 1, `${c.key}: labels start in one column ${JSON.stringify(c.face.map(r => r.dtX))}`);
        assert.equal(new Set(c.face.map(r => r.ddX)).size, 1, `${c.key}: values start in one column ${JSON.stringify(c.face.map(r => r.ddX))}`);
      }
    });
    await check('a collapsed card shows at most 4 facts; "Show details" opens the rest under small headings', async () => {
      const list = await cards();
      for (const c of list) { assert.ok(c.face.length <= 4, `${c.key}: ${c.face.length} facts on the face`); assert.equal(c.moreShown, false, `${c.key}: details hidden while collapsed`); }
      const ev = frame.locator('.dv-factcard[data-step="evidence"]');
      await ev.locator(':scope > .dv-cardopen').click();
      await frame.waitForFunction(() => document.querySelector('.dv-factcard[data-step="evidence"]')?.dataset.open === '1');
      const open = await ev.evaluate(n => ({heads: [...n.querySelectorAll('.dv-fmore h4')].map(h => h.textContent), shown: n.querySelector('.dv-fmore')?.getClientRects().length > 0,
        text: n.querySelector('.dv-fmore')?.innerText || ''}));
      assert.ok(open.shown, 'the details are shown');
      assert.ok(open.heads.includes('Checks') && open.heads.includes('Price and liquidity'), `headings ${open.heads}`);
      assert.match(open.text, /Held back: staged breakdown is not proven/, open.text);
      assert.doesNotMatch(open.text, /·|enforce_negative|STAGED_|UNPROVEN|MODELLED|UNAVAILABLE/, open.text);
      await ev.locator(':scope > .dv-cardopen').click();
    });
    await check('Four questions and Money read in words and rupees', async () => {
      const t = await frame.evaluate(() => [...document.querySelectorAll('.dv-plaincard, .dv-moneycard')].map(n => n.innerText).join('\n'));
      assert.match(t, /Staged breakdown|staged breakdown/); assert.match(t, /Not available: no live quote/);
      assert.doesNotMatch(t, /STAGED_|MODELLED|UNAVAILABLE/, t);
      assert.match(t, /−₹1,300 per lot/);
    });
    await check('the AI note renders bold and lists as text, never raw markdown', async () => {
      // the frozen clock keeps the fixture's CRITICAL flash on and the assistant waits during it: move past the flash first
      await page.clock.setFixedTime(new Date(T0 + 120000));
      // the AI card may wait behind "More (n)" at 1366: open it there first, as a trader would
      if (await frame.locator('#desk-ai.is-more').count()) await frame.locator('[data-testid="more-cards"]').click();
      if (await frame.locator('#desk-ai.is-min').count()) await frame.locator('#desk-ai .dai-top button', {hasText: 'Show'}).click();
      await frame.waitForSelector('#desk-ai .dai-text strong', {state: 'attached', timeout: 40000})
        .catch(async e => { throw new Error(`${e.message.split('\n')[0]}; AI panel: ${await frame.evaluate(() => document.querySelector('#desk-ai .dai-out')?.innerHTML)}`); });
      const ai = await frame.evaluate(() => {
        const n = document.querySelector('#desk-ai .dai-text');
        return {text: n.innerText, strong: [...n.querySelectorAll('strong')].map(s => s.textContent), ul: n.querySelectorAll('ul > li').length, ol: n.querySelectorAll('ol > li').length};
      });
      assert.ok(ai.strong.includes('Why it fired:') && ai.strong.includes('What to check:'), JSON.stringify(ai.strong));
      assert.equal(ai.ul, 2); assert.equal(ai.ol, 2);
      assert.doesNotMatch(ai.text, /\*|__|^- /m, ai.text);
    });
    await check('the KPI drawer lists its basis as label | value rows (no "Source: … · …" line)', async () => {
      await frame.locator('.ui-kpi[data-kpi="open"]').click();
      const d = await frame.waitForSelector('.ui-drawer[data-open="true"] .ui-facts', {timeout: 5000});
      const rows = await d.evaluate(n => [...n.querySelectorAll('.ui-fact')].map(r => [r.querySelector('dt').textContent, r.querySelector('dd').textContent]));
      const by = Object.fromEntries(rows);
      assert.ok(by.Source && by['As of'], JSON.stringify(rows));
      assert.ok(rows.every(([, v]) => !/·/.test(v) && !/_/.test(v)), JSON.stringify(rows));
      await page.keyboard.press('Escape');
    });
    await check('collapsed cards at 1366: inner scroll measured (the card height is T-1513\'s grid rule)', async () => {
      const over = (await cards()).filter(c => !c.open && c.scroll > 1).map(c => `${c.key} +${c.scroll}px`);
      console.log(over.length ? `[T-1513] collapsed cards that still scroll inside at 1366: ${over.join(', ')}` : '[T-1513] no collapsed card scrolls inside at 1366');
    });
    assert.deepEqual(errors, [], 'page errors');
    await ctx.close();
  } finally { await browser.close(); f.server.close(); }
  if (failures.length) { console.error(`desk-card-format-ui: ${failures.length} failed: ${failures.join(' | ')}`); process.exit(1); }
  console.log('desk-card-format-ui: all assertions passed');
})().catch(e => { console.error(e.message || e); process.exit(1); });
