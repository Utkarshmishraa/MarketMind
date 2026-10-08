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
  assert.equal(fx.CONFIG.loud.default_volume, 1);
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
  const plan = fx.soundTestPlan();
  assert.deepEqual(plan.map(p => [p.name, p.times]), [['siren', 2], ['coins', 1], ['chime', 1]]);
  assert.ok(plan[1].at_ms > fx.toneLength('siren') * 2 * 1000 && plan[2].at_ms > plan[1].at_ms, 'the test never overlaps');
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
  assert.match(fs.readFileSync(path.join(root, 'orchestrator/api.py'), 'utf8'), /'desk-ai', 'desk-watch'\}/);
  assert.match(fs.readFileSync(path.join(root, 'orchestrator/api.py'), 'utf8'), /desk-watch\.css/);
  assert.match(fs.readFileSync(path.join(root, 'athena/app/client/lib/orchestrator-routes.cjs'), 'utf8'), /'desk-watch\.js', 'desk-watch\.css'/);
  assert.match(fs.readFileSync(path.join(dashboard, 'index.html'), 'utf8'), /<script src="\/desk-watch\.js"><\/script>/);
  const v2 = fs.readFileSync(path.join(dashboard, 'desk-v2.js'), 'utf8');
  assert.match(v2, /watchSlot\.id = 'dv-watchslot'/);
  assert.match(v2, /watchPanel\.id = 'dv-watchpanel'/);
  const src = fs.readFileSync(path.join(dashboard, 'desk-watch.js'), 'utf8');
  assert.doesNotMatch(src, /innerHTML|place_order|modify_order|cancel_order/);
});
