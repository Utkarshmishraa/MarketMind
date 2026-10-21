// 9 Oct 2026 (user): desk watch view model + the louder sound chain + APPROACHING chime rules. SIMULATED inputs only.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const dashboard = path.join(__dirname, '../orchestrator/dashboard');
const dw = require(path.join(dashboard, 'desk-watch.js'));
const fx = require(path.join(dashboard, 'alerts-fx.js'));

// ── desk-watch view ──────────────────────────────────────────────────────────────────────────────────────────────────
const verifiedRc = {available: true, label: 'Rule-based (UNPROVEN), not advice: the staged ideas engine still decides alerts; check the setup before acting',
  text: "Rule's contract: NIFTY 13 OCT 25200 CE (weekly)", lot_size: 75,
  premium: {ltp: 118, age_seconds: 3}, truth: {verified: true, checks: [{name: 'CONTRACT_LISTED', status: 'PASS', detail: 'listed'}, {name: 'QUOTE_FRESH', status: 'PASS', detail: '3 s'}]},
  risk: {available: true, lot_size: 75, risk_per_lot: 2100, stop: 90, r: 0.35},
  insight: {label: 'Kite-derived (not independent)', items: [{name: 'PCR', status: 'DISAGREES', value: 'PCR 0.67 call-heavy', why: 'disagrees with calls side'}, {name: 'WALL', status: 'AGREES', value: 'call wall 25,300 (+0.60%)', why: 'room to the call wall'}]}};

test('bias chip text, tone and the why line', () => {
  const v = dw.view({bias: {state: 'OK', side: 'CALLS', text: 'NIFTY bias: calls side since 10:05', why: 'Context, not a signal: the staged ideas are the alert source',
    constants: {confirm_bars: 3, bar_minutes: 5, band_atr: 1, status: 'UNCALIBRATED'}, pending_text: 'watching for no clear side: 1/3 bars'}});
  assert.equal(v.bias.text, 'NIFTY bias: calls side since 10:05');
  assert.equal(v.bias.tone, 'up');
  assert.match(v.bias.why, /staged ideas are the alert source/);
  assert.match(v.bias.why, /3 closed 5-minute bars .* 1 × ATR\(5m\).*UNCALIBRATED/);
  assert.equal(dw.view({bias: {state: 'UNAVAILABLE', text: 'NIFTY bias unavailable', reason: 'no NIFTY context recorded today yet'}}).bias.text,
    'NIFTY bias unavailable (no NIFTY context recorded today yet)');
  assert.equal(dw.view({bias: {state: 'STALE', side: 'PUTS', text: 'NIFTY bias: last puts side since 10:05 (not current)'}}).bias.tone, 'warn');
});

test("verified rule's contract: premium, age, 1-lot risk in R, checks line, label", () => {
  const v = dw.view({bias: {state: 'OK', side: 'CALLS', text: 'x'}, rule_contract: verifiedRc});
  assert.equal(v.contract.line, "Rule's contract: NIFTY 13 OCT 25200 CE (weekly) · premium ₹118.00 · age 3 s");
  assert.equal(v.contract.risk, "1 lot (75) risks ₹2,100.00 at the rule's stop ₹90.00 = 0.35 R");
  assert.match(v.contract.label, /UNPROVEN.*not advice.*check the setup before acting/);
  assert.equal(v.checks, 'Checks: 2/2 pass · Market Insight: 1 agrees · 1 disagrees');
  assert.deepEqual(v.contract.insight.items.map(i => i.tone), ['down', 'up']);
});

test('an unverified contract is greyed, says why and shows no R figure', () => {
  const rc = {...verifiedRc, truth: {verified: false, reason: 'QUOTE_FRESH: live quote 400 s old (limit 120 s)', checks: [{name: 'QUOTE_FRESH', status: 'FAIL', detail: '400 s'}]},
    risk: {available: false, reason: 'contract not verified: no R figure'}};
  const v = dw.view({rule_contract: rc});
  assert.equal(v.contract.verified, false);
  assert.equal(v.contract.tone, 'mute');
  assert.match(v.contract.line, /not verified: QUOTE_FRESH: live quote 400 s old/);
  assert.doesNotMatch(v.contract.line, /premium ₹/);
  assert.equal(v.contract.risk, 'no R figure (not verified)');
  assert.match(v.checks, /^Checks: 1 failed \(QUOTE_FRESH\)/);
  assert.equal(dw.view({rule_contract: {available: false, reason: "no contract while the bias is 'no clear side'"}}).contract.line, "no contract while the bias is 'no clear side'");
});

test('watchlist rows: trigger, distance, price + age, window and the Check instruction', () => {
  const w = {available: true, shown: true, title: 'Morning watchlist', window: {earliest: '09:45', latest_watch: '14:30', idea_expiry: '15:00'},
    rows: [{key: 'wl:i-1', idea_id: 'i-1', stage: 'APPROACHING', contract: 'NIFTY 13 OCT 25100 CE', symbol: 'NIFTY', trigger_text: 'NIFTY above ₹25,200.00',
      distance: {rupees: 151, pct: 0.6, reached: false}, price: {value: 25049, age_seconds: 3, basis: 'underlying (live)'},
      window: {state: 'BEFORE', earliest: '09:45', closes: '14:30'}, instruction: 'Check: price is 0.60% (₹151.00) from the level and the entry window opens at 09:45.'}]};
  const v = dw.view({watchlist: w}).watch;
  assert.equal(v.shown, true);
  const r = v.rows[0];
  assert.equal(r.dist, '0.60% (₹151.00) to go');
  assert.equal(r.price, '₹25,049.00 · 3 s old · underlying (live)');
  assert.equal(r.win, 'window opens 09:45');
  assert.equal(r.instruction, 'Check: price is 0.60% (₹151.00) from the level and the entry window opens at 09:45.');
  assert.equal(r.idea, 'i-1');
  assert.match(v.note, /09:45–14:30 \(ideas expire 15:00\)/);
  assert.equal(dw.view({watchlist: {available: true, shown: false}}).watch.shown, false);
  const none = dw.rowView({key: 'k', stage: 'PENDING', distance: {}, price: {value: null, reason: 'no live quote'}, window: {state: 'OPEN', closes: '15:00'}});
  assert.equal(none.price, 'price UNAVAILABLE (no live quote)');
});

// ── louder sound chain with a limiter ────────────────────────────────────────────────────────────────────────────────
function fakeAudio(withCompressor = true) {
  const log = {gains: [], connects: [], oscStops: [], compressor: null, master: null};
  const param = () => ({value: 0, setValueAtTime(v) { log.gains.push(v); }, linearRampToValueAtTime(v) { log.gains.push(v); }});
  const node = kind => ({kind, connect(to) { log.connects.push([kind, to && to.kind]); }});
  const ac = {state: 'running', currentTime: 0, destination: {kind: 'destination'},
    createGain() { const n = node('gain'); n.gain = param(); return n; },
    createOscillator() { const n = node('osc'); n.frequency = {value: 0, setValueAtTime() {}, linearRampToValueAtTime() {}}; n.start = () => {}; n.stop = t => log.oscStops.push(t); return n; }};
  if (withCompressor) ac.createDynamicsCompressor = () => { const n = node('compressor'); for (const p of ['threshold', 'knee', 'ratio', 'attack', 'release']) n[p] = {value: 0}; log.compressor = n; return n; };
  return {ac, log};
}

test('louder: voices go through master gain -> limiter -> speakers, never straight to the destination; peaks never above 1', () => {
  const {ac, log} = fakeAudio();
  assert.equal(fx.synth(ac, 'siren', 1), true);
  assert.ok(log.compressor, 'a DynamicsCompressor limiter is created');
  assert.equal(log.compressor.ratio.value, 20);
  assert.equal(log.compressor.threshold.value, -6);
  assert.ok(log.connects.some(([a, b]) => a === 'compressor' && b === 'destination'));
  assert.ok(!log.connects.some(([a, b]) => a === 'gain' && b === 'destination'), 'no voice bypasses the limiter');
  const peak = Math.max(...log.gains);
  assert.ok(peak > 0.7 * 0.22 * 3, `louder than the old 0.7 x 0.22 voice (${peak})`);
  assert.ok(peak <= 1, `voice peak never above full scale (${peak})`);
  assert.equal(fx.CONFIG.loud.default_volume, undefined);   // T-909: no volume setting; full level, the system volume decides
  // the bus is made once per context
  const before = log.connects.filter(([a]) => a === 'compressor').length;
  fx.synth(ac, 'chime', 1);
  assert.equal(log.connects.filter(([a]) => a === 'compressor').length, before);
  // no compressor (old browser): master gain halved, still connected
  const old = fakeAudio(false);
  assert.equal(fx.synth(old.ac, 'coins', 1), true);
  assert.equal(old.ac.__mmBus.master.gain.value, 0.5);
});

test('the CRITICAL siren is longer and plays twice; a warn siren and other sounds play once', () => {
  assert.ok(fx.toneLength('siren') >= 2.0 && fx.toneLength('siren') <= 2.6);
  assert.equal(fx.soundTimes({sound: 'siren', severity: 'critical'}), 2);
  assert.equal(fx.soundTimes({sound: 'siren', severity: 'warn'}), 1);
  assert.equal(fx.soundTimes({sound: 'coins', severity: 'critical'}), 1);
  const {ac, log} = fakeAudio();
  fx.synth(ac, 'siren', 1, 2);
  assert.equal(log.oscStops.length, fx.TONES.siren.length * 2);
  assert.ok(Math.max(...log.oscStops) > fx.toneLength('siren') * 2, 'the second siren follows the first');
});

// ── APPROACHING: flash + chime once, coalesced, never the siren ──────────────────────────────────────────────────────
const appr = (id, over = {}) => ({event_id: id, status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', payload: {event_type: 'APPROACHING', symbol: 'NIFTY', idea_id: `i-${id}`, contract: {underlying: 'NIFTY', option_type: 'CE'}}, ...over});

test('approaching ids: the first payload primes, each notice counts once, lapsed / TEST / other types never count', () => {
  const st = {};
  assert.deepEqual(fx.approachingIds([appr('a')], st), []);
  assert.deepEqual(fx.approachingIds([appr('a'), appr('b')], st), ['b']);
  assert.deepEqual(fx.approachingIds([appr('a'), appr('b')], st), []);
  assert.deepEqual(fx.approachingIds([appr('c', {status: 'LAPSED'}), appr('d', {test: true}), appr('e', {payload: {event_type: 'IDEA'}})], st), []);
  assert.equal(fx.CONFIG.events.APPROACHING.sound, 'chime');
  assert.equal(fx.CONFIG.events.APPROACHING.banner, false);
});

test('approaching chime: coalesced (one chime for two notices in 5 s), 14:45 rule and mute keep it silent', () => {
  const coal = {};
  assert.equal(fx.coalesce(coal, 0, 'chime'), true);
  assert.equal(fx.coalesce(coal, 2000, 'chime'), false);                     // a second notice inside the window: no second chime
  const policy = {new_idea_sound: {valid: true, mode: 'top_ranked', until_ist: '14:45'}, ranking: {available: true, index_underlyings: ['NIFTY'], buy: [], sell: [], top_n: 6}};
  assert.equal(fx.newIdeaSound(appr('x'), policy, Date.parse('2026-10-09T10:00:00+05:30')).sound, true);
  assert.equal(fx.newIdeaSound(appr('x'), policy, Date.parse('2026-10-09T14:50:00+05:30')).sound, false);
  assert.equal(fx.chimeAllowed({muted: true}), false);
  const src = fs.readFileSync(path.join(dashboard, 'alerts-fx.js'), 'utf8');
  const body = src.slice(src.indexOf('function approachFx('), src.indexOf('function approachFx(') + 2200);
  assert.match(body, /newIdeaSound\(byId\.get\(id\), dayPolicy, now\)\.sound/);
  assert.match(body, /chimeAllowed\(context\(\)\)/);
  assert.match(body, /soundOwner\(\) !== true/);
  assert.match(body, /coalesce\(coalesceState, now, 'chime'/);
  assert.match(body, /return play\('chime'\)/);
  assert.doesNotMatch(body, /siren/);
});

test('wiring: desk-watch is served, allow-listed, proxied and mounted by desk-v2', () => {
  const root = path.join(__dirname, '..');
  assert.match(fs.readFileSync(path.join(root, 'orchestrator/api.py'), 'utf8'), /'desk-ai', 'desk-watch'(, '[a-z-]+')*\}/);   // T-886: later desk scripts (desk-view) may follow
  assert.match(fs.readFileSync(path.join(root, 'orchestrator/api.py'), 'utf8'), /desk-watch\.css/);
  assert.match(fs.readFileSync(path.join(root, 'web/lib/orchestrator-routes.cjs'), 'utf8'), /'desk-watch\.js', 'desk-watch\.css'/);
  assert.match(fs.readFileSync(path.join(dashboard, 'index.html'), 'utf8'), /<script src="\/desk-watch\.js"><\/script>/);
  const v2 = fs.readFileSync(path.join(dashboard, 'desk-v2.js'), 'utf8');
  assert.match(v2, /watchSlot\.id = 'dv-watchslot'/);
  assert.match(v2, /watchPanel\.id = 'dv-watchpanel'/);
  const src = fs.readFileSync(path.join(dashboard, 'desk-watch.js'), 'utf8');
  assert.doesNotMatch(src, /innerHTML|place_order|modify_order|cancel_order/);
});

// ── T-525 (user 9 Oct 10:30 / 11:00): cards open a case file, keep a stable order, show Current / Stop / Target 1 ─────
const M = require(path.join(dashboard, 'desk-model.js'));
const card = (i, over = {}) => ({key: `wl:i-${i}`, idea_id: `i-${i}`, symbol: 'NIFTY', contract: `NIFTY 13 OCT 25${i}00 CE`, stage: 'PENDING', trigger: 120,
  trigger_text: `BUY NIFTY 13 OCT 25${i}00 CE above ₹120.00`, distance: {rupees: 3, pct: 2.5, reached: false}, price: {value: 117, age_seconds: 3, basis: 'option premium (live quote)'},
  window: {state: 'OPEN', earliest: '09:45', closes: '15:00'}, instruction: 'Check: price is 2.50% (₹3.00) from the trigger.', levels: {stop: 96.5, target1: 150, unit: 'premium', reason: null}, ...over});

test('T-525 card values: labelled underlying + premium, Stop / Target 1 with their unit; points for an index, ₹ for premiums', () => {
  const v = dw.rowView(card(1, {underlying: {symbol: 'NIFTY', kind: 'index', value: 25184.3, age_seconds: 1}, premium: {label: 'NIFTY 13 OCT 25100 CE', value: 117, age_seconds: 3}})).values;
  assert.deepEqual([v.und, v.prem, v.stop, v.t1, v.stopLabel, v.t1Label], ['NIFTY (index) 25,184.3 pts · 1 s', '13 OCT 25100 CE premium ₹117.00 · 3 s', '₹96.50', '₹150.00', 'SL prem', 'T1 prem']);
  const w = dw.rowView(card(2, {stage: 'APPROACHING', price: {value: 25049.5, age_seconds: 120, basis: 'underlying (live)'}, levels: {stop: null, target1: null, unit: 'premium', reason: 'set when the engine posts the entry'}})).values;
  assert.equal(w.und, 'NIFTY (index) 25,049.5 pts · 2 min', 'older answer: the underlying basis is labelled as the index');
  assert.equal(w.prem, '13 OCT 25200 CE premium: no live quote yet', 'older answer: the premium is never taken from the underlying price');
  assert.deepEqual([w.stop, w.t1, w.note], ['—', '—', 'set when the engine posts the entry']);
  const p = dw.rowView(card(3, {key: 'plan:CE', idea_id: null, stage: 'PLAN', contract: null, price: {value: 25100, age_seconds: 1, basis: 'NIFTY spot'}, underlying: {symbol: 'NIFTY', kind: 'index', value: 25100, age_seconds: 1}, premium: null, levels: {stop: null, target1: 25270, unit: 'points', reason: 'the index plan sets no stop'}})).values;
  assert.deepEqual([p.und, p.prem, p.stop, p.t1, p.t1Label], ['NIFTY (index) 25,100 pts · 1 s', null, '—', '25,270 pts', 'T1 index']);
  const u = dw.rowView(card(4, {underlying: {symbol: 'NIFTY', kind: 'index', value: null, reason: 'NIFTY spot unavailable'}, premium: {label: 'NIFTY 13 OCT 25400 CE', value: null, reason: 'no live quote'}})).values;
  assert.equal(u.und, 'NIFTY (index): no live price (NIFTY spot unavailable)');
  assert.equal(u.prem, '13 OCT 25400 CE premium: no live quote yet (no live quote)');
  assert.equal(u.undTone, 'mute');
});

test('T-525 MAZDOCK (user 11:20): the stock price and the 1980 PE premium render with their labels; the stock number never sits next to the contract name unlabelled', () => {
  const mz = card(9, {symbol: 'MAZDOCK', contract: 'MAZDOCK OCT 1980 PE', stage: 'APPROACHING', trigger: 1990, trigger_text: 'MAZDOCK below ₹1,990.00 (previous-day low)',
    distance: {rupees: 5.6, pct: 0.28, reached: false}, price: {value: 1995.6, age_seconds: 0, basis: 'underlying (live)'},
    underlying: {symbol: 'MAZDOCK', kind: 'stock', value: 1995.6, age_seconds: 0, reason: null}, premium: {label: 'MAZDOCK OCT 1980 PE', value: 53.1, age_seconds: 4, reason: null},
    levels: {stop: null, target1: null, unit: 'premium', reason: 'set when the engine posts the entry'}});
  const v = dw.rowView(mz).values;
  assert.equal(v.und, 'MAZDOCK (stock) ₹1,995.60 · 0 s');
  assert.equal(v.prem, 'OCT 1980 PE premium ₹53.10 · 4 s');
  const noQuote = dw.rowView({...mz, premium: {label: 'MAZDOCK OCT 1980 PE', value: null, reason: null}}).values;
  assert.equal(noQuote.prem, 'OCT 1980 PE premium: no live quote yet');
  for (const x of [v, noQuote]) {
    for (const line of [x.und, x.prem, x.current]) {
      if (/1,995\.60/.test(line)) assert.match(line, /^MAZDOCK \(stock\) ₹1,995\.60/, `the stock price is always labelled (stock): ${line}`);
    }
    assert.doesNotMatch(x.prem, /1,995/, 'the premium line never carries the stock price');
  }
  const src = fs.readFileSync(path.join(dashboard, 'desk-watch.js'), 'utf8');
  assert.match(src, /\['Underlying', v\.und, v\.undTone\], \['Premium', v\.prem, v\.premTone\]/, 'the card renders both labelled prices');
});

test('T-525 stable order: identical across 5 polls whose distances (and server order) change; tracked first; new cards append', () => {
  const st = {seen: new Map(), tick: 0}, tracked = new Set();
  const keys = [];
  for (let poll = 0; poll < 5; poll += 1) {
    const rows = [0, 1, 2, 3, 4].map(i => dw.rowView(card(i, {distance: {rupees: 1, pct: ((i * 7 + poll * 3) % 5) + 0.1, reached: false}})));
    rows.sort((a, b) => parseFloat(a.dist) - parseFloat(b.dist));   // the server sorts by distance: it changes every poll
    keys.push(dw.orderRows(rows, st, tracked).map(r => r.key).join(','));
  }
  assert.equal(new Set(keys).size, 1, `order changed across polls: ${keys.join(' | ')}`);
  tracked.add('wl:i-3');
  const rows = [0, 1, 2, 3, 4, 9].map(i => dw.rowView(card(i)));
  const out = dw.orderRows(rows, st, tracked).map(r => r.key);
  assert.equal(out[0], 'wl:i-3', 'a tracked card is pinned first');
  assert.equal(out.at(-1), 'wl:i-9', 'a new card appears at the end, the others keep their places');
});

test('T-525 a card maps to its desk row: approvable idea first, then trade / waiting / paper idea; plan -> index watch; pick by symbol', () => {
  const rows = [{key: 'appr:i-1', kind: 'approaching', ideaId: 'i-1', lane: 'watching'}, {key: 'q:77', kind: 'idea', ideaId: 'i-1', approvable: true, lane: 'approve'},
    {key: 'q:78', kind: 'idea', ideaId: 'i-2', approvable: false, lane: 'watching'}, {key: 'appr:i-2', kind: 'approaching', ideaId: 'i-2', lane: 'watching'},
    {key: 'watch:5', kind: 'watch', lane: 'watching'}, {key: 'pick:1', kind: 'pick', symbol: 'INOXWIND', lane: 'watching'}, {key: 'end:i-4', kind: 'ended', ideaId: 'i-4', lane: 'ended'}];
  assert.equal(dw.deskKeyFor(card(1), rows), 'q:77');
  assert.equal(dw.deskKeyFor(card(2, {stage: 'APPROACHING'}), rows), 'appr:i-2');
  assert.equal(dw.deskKeyFor({key: 'plan:CE', idea_id: null, stage: 'PLAN', symbol: 'NIFTY'}, rows), 'watch:5');
  assert.equal(dw.deskKeyFor({key: 'x', idea_id: null, stage: 'PICK', symbol: 'INOXWIND'}, rows), 'pick:1');
  assert.equal(dw.deskKeyFor(card(4), rows), null, 'a decided row of the idea is not a live case: build from the card');
  assert.equal(dw.deskKeyFor(card(5), rows), null);
});

test('T-525 no desk row: the case file is built from the card (title, why, Current/Stop/Target 1 lines, no Approve)', () => {
  const row = dw.caseRow(card(5, {stage: 'WATCHLIST', levels: {stop: null, target1: null, unit: 'premium', reason: 'set when the engine posts the entry'}}));
  assert.equal(row.key, 'dw:wl:i-5');
  assert.equal(row.name, 'NIFTY 13 OCT 25500 CE');
  assert.equal(row.approvable, false);
  const steps = M.caseSteps(row, {}, {now: Date.parse('2026-10-09T10:30:00+05:30')});
  const idea = steps.find(s => s.id === 'idea');
  const text = JSON.stringify(idea.lines);
  assert.match(text, /Premium/); assert.match(text, /premium ₹117\.00 · 3 s/); assert.match(text, /set when the engine posts the entry/); assert.match(text, /Target 1 \(premium\)/);
  assert.ok(!JSON.stringify(steps).includes('"approve"'), 'no Approve action on a card-built case');
  assert.match(M.whyLine(row).text, /On today's staged watchlist \(WATCHLIST\)/);
});

test('T-525 wiring: card click / Enter / Space open the case + the modal; Track is a browser preference; modal closes on Esc / backdrop', () => {
  const src = fs.readFileSync(path.join(dashboard, 'desk-watch.js'), 'utf8');
  assert.match(src, /hit\.addEventListener\('click', \(\) => openCard\(r\)\)/);
  assert.match(src, /ev\.key === 'Enter' \|\| ev\.key === ' '/);
  assert.match(src, /D\.openCardModal\(\{card: r\.raw, view: r, deskKey: selDeskKey\}\)/);
  assert.match(src, /localStorage\.setItem\(TRACK/);
  assert.match(src, /orderRows\(v\.watch\.rows, orderState, tracked\)/);
  const v2 = fs.readFileSync(path.join(dashboard, 'desk-v2.js'), 'utf8');
  assert.match(v2, /function openCardModal\(spec\)/);
  assert.match(v2, /aria-modal', 'true'/);
  assert.match(v2, /if \(ev\.target === n\) closeCardModal\(\)/);
  assert.match(v2, /chart UNAVAILABLE: \$\{e\.message\}/);
  assert.doesNotMatch(src + v2, /place_order|modify_order|cancel_order/);
});

// ── T-531 (user 9 Oct: "cards should be aligned ... all the required details on one side and targets on the other") ─────
const LEVEL_KEYS = ['stop', 'target1', 'target2', 'target3', 'invalidation'];
test('T-531 / T-842 every card has a right column with Stop, T1, T2, T3 and Void if, each with its unit or "—" + a reason', () => {
  const full = dw.rowView(card(1, {side: 'CE', underlying: {symbol: 'NIFTY', kind: 'index', value: 25184.3, age_seconds: 1},
    levels: {stop: 96.5, target1: 150, target2: 171, target3: 199.5, unit: 'premium', reason: null, invalidation: 25080, invalidation_unit: 'index', reasons: {}}})).values.levels;
  assert.equal(full.head, 'Levels · premium ₹');
  assert.deepEqual(full.rows.map(r => r.k), LEVEL_KEYS);
  assert.deepEqual(full.rows.map(r => [r.label, r.value]), [['Stop', '₹96.50'], ['T1', '₹150.00'], ['T2', '₹171.00'], ['T3', '₹199.50'], ['Void if ▼', '25,080 pts']]);   // T-842: never 'Invalid.' (read as a status)
  assert.match(full.rows[4].title, /NIFTY trades below 25,080 pts/);
  // a watch-stage idea (no premium levels yet) on an older answer: five rows anyway, each "—" with a reason
  const none = dw.rowView(card(2, {stage: 'WATCHLIST', levels: {stop: null, target1: null, unit: 'premium', reason: 'set when the engine posts the entry'}})).values.levels;
  assert.deepEqual(none.rows.map(r => r.k), LEVEL_KEYS);
  assert.ok(none.rows.every(r => r.value === '—' && r.reason), JSON.stringify(none.rows));
  assert.deepEqual(none.rows.slice(0, 4).map(r => r.reason), ['set at entry', 'set at entry', 'set at entry', 'set at entry']);
  assert.match(none.rows[0].title, /not set: set when the engine posts the entry/);
  // two targets only: T3 says the rule has 2; a PE breaks upward; a stock invalidation is in ₹
  const two = dw.rowView(card(3, {symbol: 'MAZDOCK', side: 'PE', underlying: {symbol: 'MAZDOCK', kind: 'stock', value: 1995.6, age_seconds: 0},
    levels: {stop: 40, target1: 60, target2: 70, target3: null, unit: 'premium', invalidation: 2010, invalidation_unit: 'stock', reasons: {target3: 'the rule sets 2 targets'}}})).values.levels;
  assert.deepEqual([two.rows[3].value, two.rows[3].reason, two.rows[4].value], ['—', 'rule has 2', '₹2,010.00']);
  // the index plan: points, no stop / invalidation in the plan
  const plan = dw.rowView(card(4, {key: 'plan:CE', stage: 'PLAN', contract: null, premium: null, levels: {stop: null, target1: 25270, target2: 25310, target3: 25400, unit: 'points',
    reason: 'the index plan sets no stop', invalidation: null, invalidation_unit: 'index', reasons: {stop: 'the index plan sets no stop', invalidation: 'the index plan sets no invalidation level'}}})).values.levels;
  assert.equal(plan.head, 'Levels · index pts');
  assert.deepEqual(plan.rows.map(r => r.value), ['—', '25,270 pts', '25,310 pts', '25,400 pts', '—']);
  assert.deepEqual([plan.rows[0].reason, plan.rows[4].reason], ['not in plan', 'not in plan']);
});

test('T-531 D3 trigger and Check: short labelled values built from the row (never a cut server sentence)', () => {
  assert.deepEqual(dw.rowView(card(1)).values.trig, {text: 'above ₹120.00', basis: 'premium'});
  const ap = dw.rowView(card(2, {stage: 'APPROACHING', trigger: 25200, trigger_text: "NIFTY above ₹25,200.00 (previous-day high); then the engine posts 'BUY … above ₹X' after a premium pullback",
    underlying: {symbol: 'NIFTY', kind: 'index', value: 25150, age_seconds: 1}}));
  assert.deepEqual(ap.values.trig, {text: 'above 25,200 pts', basis: 'index'});
  assert.equal(dw.rowView(card(3)).check, 'Check: 2.50% (₹3.00) to the trigger · window to 15:00.');
  assert.equal(dw.rowView(card(3, {distance: {rupees: -1, pct: -0.4, reached: true}, instruction: 'x (price 200 s old: stale, check it in Kite)'})).check,
    'Check now: 0.40% beyond the trigger · window to 15:00. Quote stale.');
  assert.equal(dw.rowView(card(3, {window: {state: 'CLOSED', closes: '14:30'}})).check, 'No check needed: the entry window closed at 14:30.');
  assert.equal(dw.rowView(card(3, {price: {value: null}})).check, 'Live price UNAVAILABLE: check it in Kite · window to 15:00.');
  // the longest card Check stays within two lines of the narrowest card's left column (about 38 characters a line)
  for (const c of [card(1), card(2, {stage: 'WATCHLIST'}), card(3, {distance: {rupees: -1234.5, pct: -12.34, reached: true}, window: {state: 'BEFORE', earliest: '09:45'}, instruction: 'stale'})]) {
    assert.ok(dw.rowView(c).check.length <= 76, dw.rowView(c).check);
  }
  assert.equal(dw.chipChecksText('Checks: 2 failed (QUOTE_FRESH, CONTRACT_LISTED) · Market Insight: 1 agrees'), 'Checks: 2 failed · Market Insight: 1 agrees');
});

test('T-531 card markup: details left, the levels column right with all five slots; no ellipsis on the trigger / Check', () => {
  const src = fs.readFileSync(path.join(dashboard, 'desk-watch.js'), 'utf8');
  assert.match(src, /el\('div', 'dw-levels num'\)/);
  assert.match(src, /\{stop: 'Stop', target1: 'Target 1', target2: 'Target 2', target3: 'Target 3', invalidation: 'Invalidation'\}\[c\.k\]/);
  assert.match(src, /body\.append\(left, right\)/, 'left = details, right = levels');
  assert.match(src, /el\('div', 'dw-check', r\.check\)/);
  assert.doesNotMatch(src, /el\('span', 'dw-trig', r\.trigger\)/, 'the run-on trigger sentence is no longer on the card');
  const css = fs.readFileSync(path.join(dashboard, 'desk-watch.css'), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');
  const rules = [...css.matchAll(/([^{}]+)\{([^}]*)\}/g)].map(m => [m[1].trim(), m[2]]);
  const hits = rules.filter(([sel, body]) => /dw-(trig|check|instr|trigrow|trigv)\b/.test(sel) && /text-overflow\s*:\s*ellipsis|line-clamp/.test(body));
  assert.deepEqual(hits, [], 'no ellipsis / line-clamp on the trigger or Check text');
  assert.match(css, /grid-auto-rows: 120px/, 'every card in a grid row has the same height');
  assert.match(css, /\.dw-card \{ display: grid; grid-template-columns: minmax\(0, 1fr\) 158px;/);
});

test('T-531 D4 the watchlist starts expanded on every desk screen (only the phone starts collapsed); D12 short AI placeholder', () => {
  const src = fs.readFileSync(path.join(dashboard, 'desk-watch.js'), 'utf8');
  assert.match(src, /collapsed = savedCollapsed === null \? phoneScreen\(\) : savedCollapsed/);
  assert.doesNotMatch(src, /innerHeight \|\| 0\) < 900/, 'a 768 px tall screen no longer collapses it');
  assert.match(fs.readFileSync(path.join(dashboard, 'desk-ai.js'), 'utf8'), /input\.placeholder = 'Ask about this row or today'/);
});

test('T-531 D6 lane rows carry a levels line: avg / SL / T1 for a trade, E / SL / T1 for an idea; three-line rows', () => {
  assert.equal(M.SETTINGS.ROW_HEIGHT_PX, 64);
  const now = Date.parse('2026-10-09T11:30:00+05:30');
  const q = {items: [], blocked: [], held: [], watch: []};
  const d = M.buildDesk({monitor: {active: [{key: 'p1', position_id: 'p1', name: 'SIM NIFTY 25000 CE', tradingsymbol: 'NIFTY26O1325000CE', exchange: 'NFO', lots: 1, quantity: 65, avg_price: 150.4,
    ltp: 152.6, pnl: 143, stop: 98, current_stop: 98, targets: [191, 230], opened_at: '2026-10-09T10:00:00+05:30', quote_age_seconds: 3},
    {key: 'p2', position_id: 'p2', name: 'SIM NO STOP', tradingsymbol: 'X', avg_price: 10, ltp: 11, targets: [], opened_at: '2026-10-09T10:00:00+05:30'}],
    waiting: [{key: 'w1', link_id: 'L1', idea_id: 'i-w1', tradingsymbol: 'Y', approved_at: '2026-10-09T11:10:00+05:30', lapse_at: '2026-10-09T12:00:00+05:30', idea: {name: 'SIM W', entry: 90, stop: 70, targets: [110]}}],
    queue: q}}, {now});
  assert.equal(d.byKey.get('pos:p1').lvl, 'avg 150.40 · SL 98.00 · T1 191.00');
  assert.equal(d.byKey.get('pos:p2').lvl, 'avg 10.00 · NO STOP · T1 —');
  assert.equal(d.byKey.get('wait:w1').lvl, 'E 90.00 · SL 70.00 · T1 110.00');
  const v2 = fs.readFileSync(path.join(dashboard, 'desk-v2.js'), 'utf8');
  assert.match(v2, /setText\(entry\.lvl, row\.lvl \|\| ''\)/);
});

// ── T-541 superseded by T-612 (user 9 Oct ~20:05, Q4: "closed trades removed from the desk") ───────────────────────────
test('T-612 (Q4, supersedes T-541): closed trades are never desk rows, folded or not; no P&L fold; Review still gets them', () => {
  const now = Date.parse('2026-10-09T11:30:00+05:30');
  const closed = [{key: 'x1', name: 'SIM A', tradingsymbol: 'A', closed_at: '2026-10-09T10:40:00+05:30', avg_price: 120, exit_price: 101.5, pnl: -1200},
    {key: 'x2', name: 'SIM B', tradingsymbol: 'B', closed_at: '2026-10-09T11:00:00+05:30', avg_price: 100, exit_price: 104, pnl: 260}];
  const q = {items: [], blocked: [], held: [], watch: []};
  const open = {key: 'p1', position_id: 'p1', name: 'SIM OPEN', tradingsymbol: 'O', avg_price: 10, ltp: 11, stop: 9, targets: [12], opened_at: '2026-10-09T10:00:00+05:30'};
  const lingering = {...open, key: 'p2', position_id: 'p2', name: 'SIM JUST CLOSED', tradingsymbol: 'J', closing: true};
  for (const o of [{}, {closedOpen: true}, {closedOpen: false}]) {
    const d = M.buildDesk({monitor: {active: [open, lingering], queue: q, closed_today: {items: closed}}}, {now, ...o});
    assert.deepEqual(d.lanes.find(l => l.id === 'active').rows.map(r => r.key), ['pos:p1'], 'only the open position; a closing (lingering) leg leaves too');
    assert.equal(d.rows.some(r => r.kind === 'closed' || r.kind === 'closedGroup'), false);
    assert.equal(d.lanes.some(l => l.closedGroup), false);
    assert.deepEqual(d.closedRows.map(r => r.name), ['SIM A', 'SIM B'], 'Review › Your closed trades still reads them');
  }
  const v2 = fs.readFileSync(path.join(dashboard, 'desk-v2.js'), 'utf8');
  assert.doesNotMatch(v2, /CLOSED_PREF|toggleClosed|grp:closed/, 'the closed fold code is gone');
});

// ── T-540 (T-538 D-A, user 9 Oct): the desk says why there is no index idea today ───────────────────────────────────
test('T-540 an inside day renders the "No index idea today" line with both levels; a breakout, an idea or unknown renders nothing', () => {
  const inside = {state: 'INSIDE', text: "No index idea today: NIFTY inside yesterday's range (high 22,531 vs trigger 22,599; low 22,302 vs 22,187)",
    trigger_high: 22599.05, trigger_low: 22187.05, session_high: 22531.3, session_low: 22302, prev_session: '2026-10-08', as_of: '2026-10-09T12:15:00+05:30', rule: 'staged previous-day breakout'};
  const wl = {available: true, shown: true, title: 'Watchlist', rows: [], window: {earliest: '09:45', latest_watch: '14:30', idea_expiry: '15:00'}};
  const v = dw.view({index_why_none: inside, watchlist: wl});
  assert.equal(v.watch.indexNone.text, inside.text);
  assert.match(v.watch.indexNone.text, /high 22,531 vs trigger 22,599; low 22,302 vs 22,187/);
  assert.match(v.watch.indexNone.title, /to 12:15 IST/);
  for (const state of ['BROKEN', 'IDEA', 'UNAVAILABLE']) assert.equal(dw.view({index_why_none: {...inside, state, text: state === 'BROKEN' ? null : inside.text}, watchlist: wl}).watch.indexNone, null, state);
  assert.equal(dw.view({watchlist: wl}).watch.indexNone, null, 'an older payload without the field renders nothing');
  const src = fs.readFileSync(path.join(dashboard, 'desk-watch.js'), 'utf8');
  assert.match(src, /if \(w\.indexNone\) \{ const n = el\('p', 'dw-indexnone', w\.indexNone\.text\)/);
});

test('T-1220 options to watch: state, level, since/age and source per row; the panel stays listed after the window', () => {
  const tracking = {available: true, counts: {waiting: 1, triggered: 1, ended: 1}, source: 'staged ideas engine', empty: null, rows: [
    {key: 'tr:a1', state: 'APPROACHING', group: 'waiting', contract: 'NIFTY 28 OCT 22700 CE', waits_for: 'NIFTY above 22,700 (previous-day high)', since: '12:20', age_seconds: 600, source: 'staged engine · APPROACHING · kite'},
    {key: 'tr:t1', state: 'TRIGGERED', group: 'triggered', contract: 'VBL 28 OCT 420 PE', waits_for: 'entry ₹12.00 traded · open', since: '10:24', age_seconds: 7560, source: 'staged engine · ACTIVATED · kite'},
    {key: 'tr:x1', state: 'ENTRY NOT TRIGGERED', group: 'ended', contract: 'BAJAJFINSV 28 OCT 1720 PE', waits_for: 'entry ₹20.00 did not trade before the cut-off', since: null, age_seconds: null, source: 'staged engine · IDEA_EXPIRED · data source not stamped'}]};
  const t = dw.trackingView(tracking);
  assert.equal(t.head, 'Options to watch · 1 waiting · 1 triggered · 1 ended');
  assert.deepEqual(t.rows.map(r => [r.state, r.tone, r.since]), [['APPROACHING', 'act', '12:20 · 10 min ago'], ['TRIGGERED', 'up', '10:24 · 2 h 6 min ago'], ['ENTRY NOT TRIGGERED', 'mute', 'time unknown']]);
  assert.equal(t.rows[0].waits, 'NIFTY above 22,700 (previous-day high)');
  // inside the window the cards panel carries the list; outside it the panel is still shown with the list only
  const wl = {available: true, shown: true, title: 'Watchlist', window: {earliest: '09:45', latest_watch: '14:30', idea_expiry: '15:00'}, rows: []};
  assert.equal(dw.view({watchlist: wl, tracking}).watch.tracking.rows.length, 3);
  const after = dw.view({watchlist: {available: true, shown: false, reason: 'shown 08:00–15:00 IST'}, tracking}).watch;
  assert.ok(after.shown && after.trackingOnly && after.rows.length === 0 && after.tracking.rows.length === 3);
  assert.equal(dw.view({watchlist: {available: true, shown: false}, tracking: {...tracking, rows: []}}).watch.shown, false, 'nothing tracked: no panel outside the window');
  assert.equal(dw.trackingView({available: false, rows: [], reason: "today's ideas could not be read"}).head, "Options to watch: unavailable (today's ideas could not be read)");
  assert.equal(dw.trackingView(undefined), null, 'an older payload without the field renders nothing');
});
