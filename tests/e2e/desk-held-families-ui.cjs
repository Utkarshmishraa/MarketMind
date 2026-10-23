// T-1563 (data-architecture review 24 Oct 2026: /monitor?view=desk 719 KB, ~440 KB of it the held cards' repeated
// backtest records): the server now sends each family's shared backtest values once (body.backtest_families) and each held
// card only its own values plus payload.backtest_family; desk-model.js joinBacktestFamilies puts the cards back together.
// This loads the Desk twice in a real browser on the SIMULATED fixture with a fixed clock (11:30 IST): once with the old
// full records on every held card, once with the family map form, and checks the Take with care section (T-1580; was Held by backtest) and each
// held card's case file read exactly the same. Fails on the old Desk: without the join the family-map cards lose their
// family name and figures ("family not stated · backtest numbers not in this answer").
// Run (WSL): node tests/e2e/desk-held-families-ui.cjs   env: PLAYWRIGHT_MODULE. Exit 0 = passed.
const assert = require('node:assert/strict');
const {createServer, T0} = require('./desk-fixture.cjs');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || '/opt/marketmind/mia/web/node_modules/@playwright/test');
const iso = minAgo => new Date(T0 - minAgo * 60000).toISOString();
let browser, base;
const failures = [];
async function check(label, fn) {
  try { await fn(); console.log(`[PASS] ${label}`); } catch (e) { console.log(`[FAIL] ${label}: ${e.message}`); failures.push(label); }
}

// six SIMULATED held cards in two families, shaped like the live 23 Oct records
const FAMS = [['STAGED_BREAKDOWN', 'PE'], ['STAGED_BREAKOUT', 'CE']];
function fullCard(base, i) {
  const [family, side] = FAMS[i % 2];
  const sym = `SIM${i}`;
  const gate = {verdict: 'HOLD', code: 'UNPROVEN_FAMILY', reason: `${family} is UNPROVEN (class UNPROVEN)`, mode: 'enforce_negative',
    routing: 'HELD_BACKTEST', family, cell: {own: null, peer: null, source: null}, symbol: sym, side, event_id: `g${i}`,
    evaluated_at: iso(10 + i), reasons: [{code: 'UNPROVEN_FAMILY', detail: `${family} is UNPROVEN`}],
    regime: {regime_key: 'RANGE|NORMAL_VOL|ALIGNED', intraday: {as_of: iso(11 + i), stale: true}}};
  const hold = {family, code: 'NEGATIVE_EXPECTANCY_AFTER_COSTS', status: 'HELD_BACKTEST', gate: 'BACKTEST', mode: 'enforce_negative',
    reason: `SIMULATED ${sym}: expectancy after costs is negative`, n: 400 + i, t1_rate: 0.41, break_even_rate: 0.49,
    expectancy_after_costs: -200 - i, stressed: -298, as_of: '2026-10-22', held_by_event_id: `h${i}`,
    figures: {n: 400 + i, symbol: sym, peer_source: `PEER:sector=SIMULATED-${i}`}};
  return {...base, event_id: `heldfam${i}`, title: `SIMULATED HELD ${i}`, event_at: iso(6 + i), status: 'HELD_BACKTEST',
    approval: {state: 'BLOCKED', never: []},
    payload: {...base.payload, idea_id: `i-heldfam${i}`, event_type: 'ACTIVATED', backtest_gate: gate, backtest_hold: hold,
      contract: {...base.payload.contract, tradingsymbol: `NIFTY26OCT${24000 + i * 100}${side}`, display_name: `NIFTY OCT ${24000 + i * 100} ${side}`, option_type: side}}};
}
// the server's view=desk form (mia/orchestrator/ideas/router.py DESK_HELD_BACKTEST_KEYS / backtest_families, pinned by
// test_t1563_desk_backtest_families.py): cut to the fields a Desk reader uses, the family's shared values in one map entry
const KEPT = {backtest_gate: ['verdict', 'code', 'reason', 'mode', 'routing', 'family', 'cell', 'view'],
  backtest_hold: ['family', 'code', 'reason', 'status', 'gate', 'mode', 'figures', 'n', 't1_rate', 'break_even_rate', 'expectancy_after_costs', 'stressed', 'as_of']};
function familyForm(cards) {
  const cut = cards.map(c => {
    const payload = {...c.payload};
    for (const [part, keys] of Object.entries(KEPT)) payload[part] = Object.fromEntries(keys.filter(k => k in c.payload[part]).map(k => [k, c.payload[part][k]]));
    return {...c, payload};
  });
  const families = {};
  for (const [family] of FAMS) {
    const members = cut.filter(c => c.payload.backtest_hold.family === family);
    families[family] = {};
    for (const part of Object.keys(KEPT)) {
      const first = members[0].payload[part], same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
      const isMap = v => v && typeof v === 'object' && !Array.isArray(v);
      const shared = {};
      for (const [k, v] of Object.entries(first)) {
        if (!members.every(m => k in m.payload[part])) continue;
        if (members.every(m => same(m.payload[part][k], v))) shared[k] = v;
        else if (members.every(m => isMap(m.payload[part][k]))) {
          const sub = Object.fromEntries(Object.entries(v).filter(([sk, sv]) => members.every(m => sk in m.payload[part][k] && same(m.payload[part][k][sk], sv))));
          if (Object.keys(sub).length) shared[k] = sub;
        }
      }
      families[family][part] = shared;
      for (const m of members) {
        const own = {};
        for (const [k, v] of Object.entries(m.payload[part])) {
          if (!(k in shared)) own[k] = v;
          else if (!same(shared[k], v) && isMap(v) && isMap(shared[k])) own[k] = Object.fromEntries(Object.entries(v).filter(([sk]) => !(sk in shared[k])));
        }
        m.payload[part] = own;
      }
    }
    for (const m of members) m.payload.backtest_family = family;
  }
  return {cut, families};
}

async function open(form) {
  const ctx = await browser.newContext({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});
  await ctx.clock.setFixedTime(new Date(T0));
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', e => errors.push(String(e)));
  let full = null;
  await page.route('**/api/orchestrator/monitor?**', async route => {
    const resp = await route.fetch(); const body = await resp.json();
    full = [0, 1, 2, 3, 4, 5].map(i => fullCard(body.queue.items[1], i));
    if (form === 'map') { const {cut, families} = familyForm(full); body.queue.held = cut; body.backtest_families = families; }
    else body.queue.held = full;
    await route.fulfill({response: resp, json: body});
  });
  // the case-file read: the full stored row (as GET /inbox/{event_id} answers it), whichever list form the page polls
  await page.route(/\/api\/orchestrator\/inbox\/heldfam\d/, async route => {
    const id = /heldfam\d/.exec(route.request().url())[0];
    await route.fulfill({json: {mode: 'LIVE', view: 'full', item: full.find(c => c.event_id === id)}});
  });
  await page.goto(`${base}?desk=v2`);
  // T-1580: held cards are listed under Take with care (lane id care), never folded
  await page.waitForSelector('.dv-lane[data-lane="care"]', {state: 'attached', timeout: 30000});
  await page.waitForFunction(() => window.MIA_DESK_V2?.model().lanes.find(l => l.id === 'care')?.rows.length === 6, null, {timeout: 15000});
  // T-1607 root cause of the gate's flake: the first-run tour's "Tour" chip lands in the tools strip (part of the case
  // column's text) a few polls after the first paint, so one load read it and the other did not; read once it settled
  await page.waitForFunction(() => window.MIA_DESK_TOUR && window.MIA_DESK_TOUR.offer !== 'pending', null, {timeout: 15000});
  const rows = [], cases = [];
  for (let i = 0; i < 6; i++) {
    const row = page.locator(`.dv-row[data-key="q:heldfam${i}"]`);
    await row.waitFor({state: 'visible', timeout: 5000});
    rows.push(await row.innerText());
    await row.click();
    await page.waitForFunction(k => document.querySelector('.dv-case')?.dataset.case === k && document.querySelector('.dv-case')?.dataset.pending === '', `q:heldfam${i}`, {timeout: 10000});
    cases.push(await page.locator('.dv-case').innerText());
  }
  const lines = await page.evaluate(() => window.MIA_DESK_V2.model().lanes.find(l => l.id === 'care').rows.map(r => window.MIA_DESK_MODEL.backtestHoldLine(r.src)));
  await ctx.close();
  return {rows, cases, lines, errors};
}

(async () => {
  const f = createServer();
  await new Promise(r => f.server.listen(0, '127.0.0.1', r));
  base = `http://127.0.0.1:${f.server.address().port}/`;
  browser = await chromium.launch({headless: true});
  try {
    const old = await open('full'), now = await open('map');
    await check('the family-map body shows the same held cards as the full records', async () => {
      assert.equal(old.rows.length, 6);
      assert.deepEqual(now.lines, old.lines);
      assert.match(old.lines[0], /^STAGED_BREAKDOWN · n 400 · T1 41% vs break-even 49% · expectancy −₹200\/lot after costs \(stressed −₹298\)/);
      assert.match(old.lines[1], /^STAGED_BREAKOUT · n 401/);
      assert.deepEqual(now.rows, old.rows);
    });
    await check('every held case file reads the same (its full records come from the case-file read)', async () => {
      assert.deepEqual(now.cases, old.cases);
      assert.ok(old.cases.every(t => /BACKTEST SAYS THIS LOSES/i.test(t) && /Held back/.test(t)), 'each case file says the backtest holds it (T-1580 chip)');
    });
    await check('no page error on either form', async () => { assert.deepEqual([...old.errors, ...now.errors], []); });
  } finally { await browser.close(); f.server.close(); }
  if (failures.length) { console.error(`FAILED ${failures.length}: ${failures.join('; ')}`); process.exit(1); }
  console.log('desk-held-families-ui: all passed');
})().catch(e => { console.error(e); process.exit(1); });
