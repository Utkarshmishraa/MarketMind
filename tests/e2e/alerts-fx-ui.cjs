// T-341 browser test of the urgent-event effects (alerts-fx.js / .css) against SIMULATED fixtures (no Kite, no engine, no orders).
// Serves the real dashboard files plus a tiny fixture API; AudioContext is stubbed so every tone is recorded. Headless Chromium.
// Run (WSL): node tests/e2e/alerts-fx-ui.cjs     env: PLAYWRIGHT_MODULE, SHOTS=dir. Exit 0 when every assertion passes.
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const DASH = path.resolve(__dirname, '../../mia/orchestrator/dashboard');
const LIB = path.resolve(__dirname, '../../mia/orchestrator/dashboard/vendor/lightweight-charts.js');
const PW = process.env.PLAYWRIGHT_MODULE || '/opt/marketmind/mia/athena/app/client/node_modules/@playwright/test';
const SHOTS = process.env.SHOTS || path.resolve(__dirname, '../../evidence/private/ui-review/fx');
const sleep = ms => new Promise(r => setTimeout(r, ms));
const NOW = () => new Date().toISOString();
const S = {version: 0, ltp: 110, alerts: [], policy: null, stats: null, picks: [], pickMode: 'observe', queue: []};
const acks = new Map(), posts = [];
const STATS = flood => ({day: '2026-10-06', total: 3, by_tier: {critical: 0, action: 3, info: 0}, groups_by_tier: {critical: 0, action: 3, info: 0}, window_minutes: 10, count_tiers: ['critical', 'action'], peak_window: 3, current_window: flood ? 12 : 1, level: flood ? 'red' : 'green', flood, flood_threshold: 10, green_max: 3, amber_max: 10});
const position = () => ({key: 'p1', position_id: 'p1', name: 'NIFTY 24500 CE', tradingsymbol: 'NIFTY26OCT24500CE', exchange: 'NFO', kind: 'OPTION', side: 'BUY', quantity: 65, lots: 1, lot_size: 65,
  avg_price: 100, ltp: S.ltp, pnl: 100, pnl_pct: 1, stop: 80, initial_stop: 80, current_stop: 80, levels_valid: true, targets: [130, 150], verdict: {action: 'HOLD', headline: 'SIMULATED'},
  opened_at: NOW(), instrument_token: 4242, quote_age_seconds: 3, source: 'PERSONAL'});
const qItem = (id, sym, status) => ({event_id: id, status, category: 'OPTION_IDEA', segment: 'FNO', title: sym, symbol: sym, event_at: NOW(), message: 'SIMULATED idea ' + sym,
  payload: {symbol: 'NIFTY', event_type: 'NEW_IDEA', price: 100, idea_id: 'i-' + id, contract: {tradingsymbol: sym, option_type: 'CE', lot_size: 65, underlying: 'NIFTY', strike: 24500, expiry: '2026-10-27', instrument_token: 9000}, detail: {stop: 80, targets: [130, 150], reasons: ['SIMULATED']}},
  risk_gate: {verdict: 'PASS', checks: [], reasons: []}});
const al = (id, type, tier = 'action') => ({event_id: id, event_at: NOW(), event_type: type, tier, category: 'PERSONAL_TRADE', position_id: 'p1', title: type, name: 'NIFTY 24500 CE'});
const monitor = () => ({version: 'v' + S.version, as_of: NOW(), config: {quote_stale_seconds: 30, dedupe_seconds: 300, closed_linger_seconds: 0, poll_seconds: 15}, active: [position()], waiting: [], closed_today: [],
  queue: {items: S.queue, blocked: [], held: [], watch: [], backlog: []}, alerts: S.alerts, alerts_policy: S.policy, alert_stats: S.stats});
function pick(sym, status, i) {
  const entry = 1000 + i * 100, trig = status === 'TRIGGERED';
  return {rank: i + 1, slot: i + 1, symbol: sym, name: sym + ' Ltd', side: 'BUY', instrument_token: 7000 + i, status, locked: trig, score: 70, score_parts: {}, trigger: {kind: 'PDH', level: entry},
    levels: {entry, stop: entry * 0.98, targets: [entry * 1.02, entry * 1.04, entry * 1.06], rr_t1: 1.6}, ltp: entry, change_pct: 0.5, distance_pct: 0.3, distance_atr: 0.2, rel_volume: 1.2, tags: [],
    added_at: NOW(), triggered_at: trig ? NOW() : null, triggered_price: trig ? entry : null, outcome: null, why: ['SIMULATED'], blocked_by: [], idea_id: null, contract_to_watch: null, tick_age_s: 2, backtest: null, ack: {state: 'NONE'}};
}
const picksBody = () => ({as_of: NOW(), session_open: true, mode: S.pickMode, rules: {max_picks: 5, max_triggered_per_day: 5, rescore_times_ist: ['09:30'], near_atr: 0.5, min_rr: 1.5, confirm_on_close: true},
  counts: {watching: 1, near: 1, triggered_today: 0, cap: 5, candidates: 2}, engine: 'OK', picks: S.picks.map((p, i) => pick(p[0], p[1], i)), more: [], events: [], notes: []});
const json = (res, body, status = 200) => { res.writeHead(status, {'content-type': 'application/json'}); res.end(JSON.stringify(body)); };
const server = http.createServer((req, res) => {
  const u = new URL(req.url, 'http://x'), p = u.pathname;
  if (p === '/') { res.writeHead(200, {'content-type': 'text/html'}); return res.end(fs.readFileSync(path.join(DASH, 'index.html'))); }
  if (p === '/chart-library.js') { res.writeHead(200, {'content-type': 'text/javascript'}); return res.end(fs.readFileSync(LIB)); }
  const m = /^\/([a-z-]+\.(js|css))$/.exec(p);
  if (m && fs.existsSync(path.join(DASH, m[1]))) { res.writeHead(200, {'content-type': m[2] === 'js' ? 'text/javascript' : 'text/css'}); return res.end(fs.readFileSync(path.join(DASH, m[1]))); }
  if (p === '/api/orchestrator/monitor') return json(res, monitor());
  if (p === '/api/orchestrator/picks') return json(res, picksBody());
  if (p === '/api/orchestrator/ideas') return json(res, {items: []});
  if (p === '/api/orchestrator/test-mode') return json(res, {enabled: false});
  if (p === '/api/orchestrator/session/mode') return json(res, {mode: 'LIVE', session: 'ACTIVE', calendar_verified: true});
  if (p === '/api/orchestrator/alerts/acks') return json(res, {as_of: NOW(), snooze_minutes: [5, 15], acks: [...acks.values()]});
  if (p === '/api/orchestrator/alerts/ack') {
    let body = '';
    req.on('data', c => { body += c; });
    req.on('end', () => { const b = JSON.parse(body); posts.push(b); acks.set(b.key, {key: b.key, symbol: b.symbol, kind: b.kind, acked: true, snoozed: false}); json(res, {ok: true}); });
    return;
  }
  json(res, {detail: 'fixture: not found', items: [], acks: []}, 404);
});
const AUDIO_STUB = () => {   // records every oscillator; starts 'suspended' and becomes 'running' only after a user gesture + resume()
  window.__osc = []; window.__ctxs = 0;
  class FakeCtx {
    constructor() { this.state = 'suspended'; this.currentTime = 0; this.destination = {}; window.__ctxs += 1; }
    resume() { if (window.__gesture) this.state = 'running'; return Promise.resolve(); }
    createGain() { return {gain: {setValueAtTime() {}, linearRampToValueAtTime() {}}, connect() {}}; }
    createOscillator() { const o = {type: 'sine', frequency: {value: 0}, connect() {}, start() { window.__osc.push({t: Date.now(), f: o.frequency.value, type: o.type}); }, stop() {}}; return o; }
  }
  window.AudioContext = FakeCtx; window.webkitAudioContext = FakeCtx;
  addEventListener('pointerdown', () => { window.__gesture = true; }, true); addEventListener('keydown', () => { window.__gesture = true; }, true);
};
const FAST = {sound: {noncritical_min_gap_s: 1, same_key_s: 1, coalesce_ms: 1000}, events: {STOP_HIT: {repeat: {every_s: 1, times: 3}}}};
const SIREN = [620, 960, 620, 960, 620, 960], COINS = [2093, 2637, 2349, 3136, 2637];   // alerts-fx.js TONES (user 8 Oct 2026)
(async () => {
  const {chromium} = require(PW);
  fs.mkdirSync(SHOTS, {recursive: true});
  await new Promise(r => server.listen(0, '127.0.0.1', r));
  const URL0 = `http://127.0.0.1:${server.address().port}/`;
  const browser = await chromium.launch({headless: true});
  const errors = [], external = [];
  const wire = page => {
    page.on('pageerror', e => errors.push(String(e.stack || e).split('\n').join(' | ').slice(0, 500)));
    page.on('console', m => { if (m.type() === 'error' && !/Failed to load resource/.test(m.text())) errors.push(m.text()); });
    page.on('request', r => { if (new URL(r.url()).origin !== new URL(URL0).origin) external.push(r.url()); });
  };
  const refresh = async page => { S.version += 1; await page.evaluate(async () => { window.dispatchEvent(new CustomEvent('workspace-visible', {detail: 'Triggered'})); await window.MIA_ALERT_FX.poll(); }); await sleep(900); };
  const osc = page => page.evaluate(() => window.__osc.slice());
  const rowCls = (page, sel) => page.evaluate(s => { const n = document.querySelector(s); return n ? n.className : null; }, sel);
  const openFresh = async (opts = {}) => {
    const ctx = await browser.newContext({viewport: opts.viewport || {width: 1366, height: 900}, reducedMotion: opts.reduced ? 'reduce' : 'no-preference'});
    const page = await ctx.newPage(); wire(page);
    await page.addInitScript(AUDIO_STUB);
    await page.addInitScript(cfg => { window.MIA_FX_CONFIG = cfg; }, opts.config || {});
    await page.goto(URL0 + '?desk=v1', {waitUntil: 'domcontentloaded'});
    await page.waitForSelector('#fx-ctl'); await page.waitForSelector('tr.mon-row[data-key="p1"]');
    return page;
  };
  try {
    // 1 ── CRITICAL stop hit before the browser has audio: row + banner + the one sound button saying "Enable sound"; one click then plays the stop siren once ──
    S.alerts = []; S.policy = null; S.stats = null; S.picks = [['ITC', 'WATCHING'], ['SBIN', 'WATCHING']];
    const page = await openFresh({config: FAST});
    await page.waitForSelector('.pk-row.pk-data');
    // T-909: the stand-alone desk's ONE sound button (no chip, mute, volume or Sound test); it says Enable sound until the first click
    assert.deepEqual(await page.evaluate(() => [...document.querySelectorAll('#fx-ctl > *')].map(n => n.className)), ['fx-sound']);
    assert.equal(await page.locator('#fx-ctl .fx-sound').textContent(), 'Enable sound');
    assert.equal(await page.locator('#fx-ctl').getAttribute('data-sound'), 'blocked');
    assert.equal(await page.locator('[aria-label="Alert volume"], .fx-volume, .fx-mute, .fx-test, .fx-enable, button.sound-btn').count(), 0, 'T-909: no other sound control');
    assert.equal(await page.locator('#fx-banner').isHidden(), true);
    S.alerts = [al('a-stop', 'STOP_HIT', 'critical')];
    await refresh(page);
    let cls = await rowCls(page, 'tr.mon-row[data-key="p1"]');
    assert.match(cls, /fx-on fx-critical fx-flash/, 'position row flashes red: ' + cls);
    assert.match(await rowCls(page, '.alert-row[data-group-id="a-stop"]'), /fx-critical/);
    assert.equal(await page.locator('#fx-banner').isVisible(), true);
    assert.match(await page.locator('#fx-banner').textContent(), /NIFTY 24500 CE: Stop level reached: your plan says exit/);
    assert.equal((await osc(page)).length, 0, 'no sound before a user gesture');
    assert.match(await page.locator('#fx-banner').textContent(), /click Enable sound/);
    await page.screenshot({path: path.join(SHOTS, 'a-stop-before-enable.png')});
    await page.locator('#fx-ctl .fx-sound').click();
    await sleep(1300);
    let tones = await osc(page);
    assert.ok(tones.length >= 4 && tones[0].f === 620 && tones[0].type === 'sawtooth', 'stop siren played after enabling: ' + JSON.stringify(tones.slice(0, 2)));
    assert.equal(await page.locator('#fx-ctl .fx-sound').textContent(), 'Sound on', 'T-909: the Enable sound click only unlocked (sound stays on)');
    // repeat every 1 s (test config) up to 3 plays in total, then silence
    await sleep(3500);
    tones = await osc(page);
    assert.equal(tones.length, 36, 'three plays of the 9 Oct louder 6-note siren played twice for critical: ' + tones.length);   // 9 Oct: longer siren (user: audible from the next room)
    await sleep(2000);
    assert.equal((await osc(page)).length, 36, 'no 4th play');
    // a repeat poll of the same event id: still one set of effects, no new sound
    await refresh(page);
    assert.equal((await osc(page)).length, 36);
    // flash is capped: after ~5 s the pulse stops and a STATIC highlight remains until acknowledged
    cls = await rowCls(page, 'tr.mon-row[data-key="p1"]');
    assert.match(cls, /fx-on fx-critical/);
    assert.doesNotMatch(cls, /fx-flash/, 'flash sequence ended after 5 s: ' + cls);
    const anim = await page.evaluate(() => { const td = document.querySelector('tr.mon-row[data-key="p1"] > td'); const cs = getComputedStyle(td); return {name: cs.animationName, outline: getComputedStyle(td.parentElement).outlineWidth}; });
    assert.equal(anim.name, 'none'); assert.equal(anim.outline, '3px');
    await page.screenshot({path: path.join(SHOTS, 'b-stop-static-until-ack.png')});
    // 2 ── title flashes for CRITICAL while the tab is hidden ──
    await page.evaluate(() => { Object.defineProperty(document, 'hidden', {configurable: true, get: () => true}); document.dispatchEvent(new Event('visibilitychange')); });
    await sleep(200);
    const t1 = await page.title(); assert.match(t1, /^\(!\) Stop level reached/, t1);
    const seen = new Set(); for (let i = 0; i < 12; i += 1) { seen.add((await page.title()).startsWith('(!)')); await sleep(250); }
    assert.equal(seen.size, 2, 'title alternates between the alert text and the normal title');
    await page.evaluate(() => { Object.defineProperty(document, 'hidden', {configurable: true, get: () => false}); document.dispatchEvent(new Event('visibilitychange')); });
    await sleep(200);
    assert.doesNotMatch(await page.title(), /^\(!\)/);
    // 3 ── per-event acknowledge stops the row's effects and posts the server ack through alert-acks.js ──
    await page.locator('#fx-banner .fx-ack').first().click(); await sleep(400);
    assert.doesNotMatch(await rowCls(page, 'tr.mon-row[data-key="p1"]') || '', /fx-on/);
    assert.equal(await page.locator('#fx-banner').isHidden(), true);
    assert.ok(posts.some(p => p.key === 'a-stop'), 'server ack posted');
    // 4 ── target hit: green, banner "T1 hit", coins (time to book, user 8 Oct) ──
    const before = (await osc(page)).length;
    S.alerts = [al('a-t1', 'TARGET_1_HIT')];
    await refresh(page);
    assert.match(await rowCls(page, 'tr.mon-row[data-key="p1"]'), /fx-good/);
    assert.match(await page.locator('#fx-banner').textContent(), /T1 reached: time for the exit you planned/);
    tones = (await osc(page)).slice(before);
    assert.deepEqual(tones.map(t => Math.round(t.f)), COINS, 'coins');
    await page.screenshot({path: path.join(SHOTS, 'c-target-hit.png')});
    await page.locator('#fx-banner .fx-ack-all').click(); await sleep(400);
    assert.equal(await page.locator('#fx-banner').isHidden(), true);
    // 5 ── derived stop-approaching (amber, siren) and target-approaching (green, rising) from the live row ──
    await sleep(1200);
    let b = (await osc(page)).length; S.ltp = 83; await refresh(page);
    assert.match(await rowCls(page, 'tr.mon-row[data-key="p1"]'), /fx-warn/);
    tones = (await osc(page)).slice(b); assert.deepEqual(tones.map(t => Math.round(t.f)), SIREN);
    await page.screenshot({path: path.join(SHOTS, 'd-stop-approaching.png')});
    await sleep(1200);
    b = (await osc(page)).length; S.ltp = 128; await refresh(page);
    assert.match(await rowCls(page, 'tr.mon-row[data-key="p1"]'), /fx-good/);
    tones = (await osc(page)).slice(b); assert.deepEqual(tones.map(t => Math.round(t.f)), [523, 659, 784]);
    S.ltp = 110; await refresh(page);
    assert.doesNotMatch(await rowCls(page, 'tr.mon-row[data-key="p1"]') || '', /fx-on/, 'a derived effect clears when the condition clears');
    // 6 ── picks get NO effect; a pending approval-queue idea gets a tint + marker until it leaves PENDING_APPROVAL, and (user
    //      8 Oct 2026) ONE soft new-idea chime when it first appears ──
    await sleep(1200);
    b = (await osc(page)).length; S.picks = [['ITC', 'NEAR'], ['SBIN', 'TRIGGERED']]; await refresh(page); await sleep(500);
    assert.equal((await osc(page)).length, b, 'picks: no sound');
    assert.equal(await page.locator('.pk-row.fx-on').count(), 0, 'picks: no effect classes');
    S.queue = [qItem('q1', 'NIFTY26OCT24500CE', 'PENDING_APPROVAL')]; await refresh(page);
    await page.locator('.queue-row[data-key="q1"]').waitFor({state: 'attached'});
    const dq = await page.evaluate(() => { const r = document.querySelector('.queue-row[data-key="q1"]'); return {cls: r.className, marker: getComputedStyle(r.querySelector('summary'), '::after').content, anim: getComputedStyle(r).animationDuration}; });
    assert.match(dq.cls, /fx-decide/); assert.match(dq.marker, /Needs your decision/); assert.equal(dq.anim, '3s', 'slow pulse only (3 s period)');
    assert.deepEqual((await osc(page)).slice(b).map(t => Math.round(t.f)), [659, 880], 'a new idea waiting for approval chimes once');
    await refresh(page); await sleep(300);
    assert.equal((await osc(page)).length, b + 2, 'the same idea never chimes twice');
    b = (await osc(page)).length;
    await page.screenshot({path: path.join(SHOTS, 'e-needs-decision.png')});
    S.queue = [qItem('q1', 'NIFTY26OCT24500CE', 'APPROVED')]; await refresh(page);
    assert.doesNotMatch(await rowCls(page, '.queue-row[data-key="q1"]') || '', /fx-decide/, 'highlight clears when the item leaves pending');
    // 7 ── T-909: the one button turns sound off; off persists across reload and silences sound while the visuals stay ──
    await page.locator('#fx-ctl .fx-sound').click();
    await sleep(200);
    assert.equal(await page.locator('#fx-ctl .fx-sound').textContent(), 'Sound off');
    const stored = await page.evaluate(() => JSON.parse(localStorage.getItem('mia-fx-prefs')));
    assert.deepEqual(stored, {muted: true, v: 3}, 'on / off only, no volume');
    S.alerts = [al('a-m1', 'EARLY_EXIT_WARNING')];
    b = (await osc(page)).length; await refresh(page);
    assert.match(await rowCls(page, 'tr.mon-row[data-key="p1"]'), /fx-warn/);
    assert.equal((await osc(page)).length, b, 'muted: no sound');
    await page.reload({waitUntil: 'domcontentloaded'}); await page.waitForSelector('#fx-ctl');
    assert.equal(await page.locator('#fx-ctl').getAttribute('data-sound'), 'off');
    assert.equal(await page.locator('#fx-ctl .fx-sound').getAttribute('aria-pressed'), 'false');
    await page.screenshot({path: path.join(SHOTS, 'f-header-control-muted.png')});
    // one click turns it back on and is the browser's audio gesture too (no second "Enable sound" click)
    await page.locator('#fx-ctl .fx-sound').click(); await sleep(300);
    assert.equal(await page.locator('#fx-ctl .fx-sound').textContent(), 'Sound on');
    assert.deepEqual(await page.evaluate(() => JSON.parse(localStorage.getItem('mia-fx-prefs'))), {muted: false, v: 3});
    // an old saved volume is ignored (full level), an old mute is honoured
    await page.evaluate(() => localStorage.setItem('mia-fx-prefs', JSON.stringify({muted: true, volume: 0.35, v: 2})));
    await page.reload({waitUntil: 'domcontentloaded'}); await page.waitForSelector('#fx-ctl');
    assert.deepEqual(await page.evaluate(() => window.MIA_ALERT_FX.prefs()), {muted: true});
    await page.context().close();

    // 8 ── de-dup survives a page reload (sessionStorage) and the CRITICAL banner is restored without a second siren ──
    S.alerts = [al('a-r1', 'STOP_HIT', 'critical')]; S.policy = null; S.stats = null;
    const p2 = await openFresh({config: FAST});
    await p2.locator('body').click({position: {x: 2, y: 2}}); await p2.waitForTimeout(300);
    await refresh(p2); await sleep(500);
    const n1 = (await osc(p2)).length; assert.ok(n1 >= 4, 'first sight plays: ' + n1);
    await p2.reload({waitUntil: 'domcontentloaded'}); await p2.waitForSelector('#fx-ctl'); await p2.locator('body').click({position: {x: 2, y: 2}});
    await p2.waitForSelector('tr.mon-row[data-key="p1"]'); await refresh(p2); await sleep(1500);
    assert.equal(await p2.locator('#fx-banner').isVisible(), true, 'banner restored after reload');
    assert.equal((await osc(p2)).length, 0, 'no second siren after a reload');
    assert.doesNotMatch(await rowCls(p2, 'tr.mon-row[data-key="p1"]'), /fx-flash/);
    assert.match(await rowCls(p2, 'tr.mon-row[data-key="p1"]'), /fx-critical/);
    await p2.context().close();

    // 9 ── flood mode: a target hit is silent and slower, a stop still sounds; no continuous beeping from a burst of alerts ──
    S.alerts = []; S.policy = {enabled: true, sound_min_gap_seconds: 60, group_window_seconds: 300}; S.stats = STATS(true);
    const p3 = await openFresh({config: FAST});
    await p3.locator('body').click({position: {x: 2, y: 2}}); await sleep(300);
    S.alerts = Array.from({length: 12}, (_, i) => al('f' + i, i % 2 ? 'TARGET_2_HIT' : 'EARLY_EXIT_WARNING'));
    await refresh(p3);
    assert.equal((await osc(p3)).length, 0, 'flood: only CRITICAL makes sound');
    assert.equal(await p3.evaluate(() => document.querySelector('tr.mon-row[data-key="p1"]').style.getPropertyValue('--fx-period')), '1600ms');
    S.alerts.push(al('f-stop', 'STOP_HIT', 'critical')); await refresh(p3);
    assert.ok((await osc(p3)).length >= 4, 'flood: CRITICAL still sounds');
    await p3.screenshot({path: path.join(SHOTS, 'g-flood.png')});
    await p3.context().close();

    // 10 ── opening quiet window: target hit silent and not flashing, stop-near still sounds ──
    const t = Date.now();
    S.alerts = []; S.stats = STATS(false); S.policy = {enabled: true, quiet_from: new Date(t - 60000).toISOString(), quiet_until: new Date(t + 600000).toISOString()};
    const p4 = await openFresh({config: FAST});
    await p4.locator('body').click({position: {x: 2, y: 2}}); await sleep(300);
    S.alerts = [al('q1', 'TARGET_1_HIT')]; await refresh(p4);
    assert.equal((await osc(p4)).length, 0);
    assert.doesNotMatch(await rowCls(p4, 'tr.mon-row[data-key="p1"]'), /fx-flash/);
    assert.match(await rowCls(p4, 'tr.mon-row[data-key="p1"]'), /fx-good/, 'static highlight stays visible');
    S.alerts.push(al('q2', 'STOP_NEAR')); await refresh(p4);
    assert.deepEqual((await osc(p4)).map(o => Math.round(o.f)), SIREN, 'stop-related event is exempt from the quiet window');
    await p4.context().close();

    // 11 ── reduced motion: never an animation, a strong static outline + banner; sound still works ──
    S.alerts = []; S.policy = null; S.stats = null;
    const p5 = await openFresh({reduced: true, config: FAST});
    await p5.locator('body').click({position: {x: 2, y: 2}}); await sleep(300);
    S.alerts = [al('r1', 'STOP_HIT', 'critical')]; await refresh(p5);
    const rm = await p5.evaluate(() => { const tr = document.querySelector('tr.mon-row[data-key="p1"]'), td = tr.querySelector('td'); return {cls: tr.className, anim: getComputedStyle(td).animationName, banner: getComputedStyle(document.getElementById('fx-banner')).animationName, outline: getComputedStyle(tr).outlineWidth}; });
    assert.doesNotMatch(rm.cls, /fx-flash/); assert.equal(rm.anim, 'none'); assert.equal(rm.banner, 'none'); assert.equal(rm.outline, '4px');
    assert.equal(await p5.locator('#fx-banner').isVisible(), true);
    assert.ok((await osc(p5)).length >= 4);
    S.queue = [qItem('q2', 'NIFTY26OCT24600CE', 'PENDING_APPROVAL')]; await refresh(p5);
    assert.equal(await p5.evaluate(() => getComputedStyle(document.querySelector('.queue-row[data-key="q2"]')).animationName), 'none', 'reduced motion: no pulse on the decision highlight');
    S.queue = [];
    await p5.screenshot({path: path.join(SHOTS, 'h-reduced-motion.png')});
    await p5.context().close();

    // 12 ── phone width ──
    S.alerts = [al('m1', 'STOP_HIT', 'critical')];
    const p6 = await openFresh({viewport: {width: 390, height: 844}, config: FAST});
    await p6.locator('body').click({position: {x: 2, y: 2}}); await refresh(p6);
    assert.equal(await p6.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1), true, 'no horizontal page scroll at 390 px');
    await p6.screenshot({path: path.join(SHOTS, 'i-phone.png')});
    await p6.context().close();

    assert.deepEqual(errors, [], 'no page errors: ' + errors.join(' | '));
    assert.deepEqual(external, [], 'no external requests');
    console.log('alerts-fx e2e: all assertions passed; screenshots in', SHOTS);
  } finally { await browser.close(); server.close(); }
})().catch(e => { console.error(e); process.exit(1); });
