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
  // T-1348 (owner 22 Oct ~15:00): the watchlist panel and "Options to watch" are gone; desk-watch fills the bias chip only
  assert.doesNotMatch(v2, /dv-watchpanel|watchPanel/);
  const src = fs.readFileSync(path.join(dashboard, 'desk-watch.js'), 'utf8');
  assert.doesNotMatch(src, /innerHTML|place_order|modify_order|cancel_order/);
});

const M = require(path.join(dashboard, 'desk-model.js'));
test('T-531 D4 / D12 the AI box keeps its short placeholder; desk-watch keeps no watchlist panel code', () => {
  const src = fs.readFileSync(path.join(dashboard, 'desk-watch.js'), 'utf8');
  assert.doesNotMatch(src, /dw-row|paintPanel|trackingView|mia-dw-collapsed|mia-dw-tracked/);
  assert.match(fs.readFileSync(path.join(dashboard, 'desk-ai.js'), 'utf8'), /input\.placeholder = 'Ask about this row or today'/);
});

test('T-531 D6 / T-1348 cards carry a levels line: avg / SL / T1 for a trade, E / SL / T1 for an idea; the card pitch is one CSS variable', () => {
  // T-1348 (owner rule 22 Oct ~16:00): the card pitch is a desk-v2.css layout variable, read by desk-v2.js (one place)
  assert.equal(M.SETTINGS.ROW_HEIGHT_PX, undefined);
  assert.match(fs.readFileSync(path.join(dashboard, 'desk-v2.css'), 'utf8'), /--dv-row: \d+px;/);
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
  // T-1574: the card's line 3 is desk-model.js rowView (a held card's backtest numbers first, else the levels)
  assert.equal(M.rowView(d.byKey.get('pos:p1')).line3, 'avg 150.40 · SL 98.00 · T1 191.00');
  assert.equal(M.rowView({kind: 'idea', name: 'SIM', src: {}, holdLine: 'HELD figures', lvl: 'E 1'}).line3, 'E 1');   // T-1580: a held card shows its levels; its figures are the tooltip
  const v2 = fs.readFileSync(path.join(dashboard, 'desk-v2.js'), 'utf8');
  assert.match(v2, /setText\(entry\.lvl, v\.line3\)/);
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
