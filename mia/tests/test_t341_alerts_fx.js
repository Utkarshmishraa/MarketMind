// T-341 urgent-event effects: decision logic with SIMULATED events (never market evidence) plus static checks.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const dashboard = path.join(__dirname, '../orchestrator/dashboard');
const fx = require(path.join(dashboard, 'alerts-fx.js'));
const NOW = Date.parse('2026-10-06T10:30:00+05:30');
const iso = secAgo => new Date(NOW - secAgo * 1000).toISOString();
const alert = (type, extra = {}) => ({event_id: `E-${type}-${extra.n || 1}`, event_type: type, position_id: 'P1', tradingsymbol: 'NIFTY26OCT24500CE', name: 'NIFTY 24500 CE',
  category: 'PERSONAL_TRADE', event_at: iso(5), ...extra});
const ctx = (over = {}) => ({fired: new Set(), acked: () => false, quiet: false, flood: false, reduced: false, muted: false, soundReady: true, ...over});
const effects = (alerts, c = ctx(), more = {}) => fx.plan(fx.classify({now: NOW, alerts, active: [], ...more}), c);
const one = (alerts, c, more) => effects(alerts, c, more)[0];

test('each event maps to its severity, tone and banner', () => {
  const table = [['STOP_HIT', 'critical', 'siren', true, 'flash'], ['TRAILING_STOP_HIT', 'critical', 'siren', true, 'flash'],
    ['STOP_NEAR', 'warn', 'siren', false, 'flash'], ['EARLY_EXIT_WARNING', 'warn', 'siren', false, 'flash'],
    ['TARGET_1_HIT', 'good', 'coins', true, 'flash'], ['TARGET_2_HIT', 'good', 'coins', true, 'flash']];   // T-890: no daily limit types
  for (const [type, sev, sound, banner, visual] of table) {
    const e = one([alert(type, type.startsWith('DAILY') ? {position_id: null, category: 'RISK'} : {})]);
    assert.ok(e, type);
    assert.deepEqual([e.severity, e.sound, e.banner, e.visual], [sev, sound, banner, visual], type);
  }
  assert.deepEqual(fx.TONES.stop.map(t => t[3]), ['sawtooth', 'sawtooth', 'sawtooth', 'sawtooth']);
  assert.notDeepEqual(fx.TONES.siren, fx.TONES.coins);   // stop and target sound different
  assert.equal(one([alert('STOP_HIT')]).repeat.every_s, 20);
  assert.equal(one([alert('STOP_HIT')]).repeat.times, 3);
  assert.equal(one([alert('TARGET_1_HIT')]).text, 'NIFTY 24500 CE: T1 reached: time for the exit you planned (take profit or trail)');
});
test('unknown, info and non-held alerts make no effect; expired ideas are ignored', () => {
  assert.equal(effects([alert('PERSONAL_OPENED'), alert('IDEA_EXPIRED'), alert('SCANNER_NOTE')]).length, 0);
  assert.equal(effects([alert('STOP_HIT', {position_id: null, category: 'WATCHLIST'})]).length, 0);
});
test('de-dup: a fired event id gives a static highlight only, never a second sound or flash', () => {
  const a = alert('STOP_HIT');
  const first = one([a]);
  assert.equal(first.visual, 'flash');
  const again = one([a], ctx({fired: new Set([a.event_id])}));
  assert.equal(again.sound, null);
  assert.equal(again.visual, 'static');
  assert.equal(again.banner, true);   // a CRITICAL banner survives a reload until acknowledged
});
test('an acknowledged event has no effect at all', () => {
  const a = alert('STOP_HIT'), e = one([a], ctx({acked: id => id === a.event_id}));
  assert.deepEqual([e.visual, e.sound, e.banner], ['none', null, false]);
});
test('stale events never flash or sound; old non-critical ones fade, CRITICAL stays until acknowledged', () => {
  // T-366 (Q-009): a late CRITICAL stop STILL alerts (sound + banner) and is labelled LATE with the delay
  const old = one([alert('STOP_HIT', {event_at: iso(3600)})]);
  assert.deepEqual([old.visual, old.sound, old.banner], ['flash', 'siren', true]);
  assert.match(old.text, /LATE: the event is 60 min old/);
  const late11 = one([alert('STOP_HIT', {event_at: iso(660)})]);
  assert.equal(late11.sound, 'siren'); assert.match(late11.text, /LATE: the event is 11 min old/);
  assert.doesNotMatch(one([alert('STOP_HIT', {event_at: iso(30)})]).text, /LATE/);
  assert.equal(one([alert('TARGET_1_HIT', {event_at: iso(3600)})]).sound, null);   // only critical events override the age gate
  assert.equal(one([alert('STOP_NEAR', {event_at: iso(7200)})]).visual, 'none');
  assert.equal(one([alert('TARGET_1_HIT', {event_at: iso(7200)})]).banner, true);
  assert.equal(one([alert('STOP_HIT', {event_at: 'not a time'})]).sound, null);   // an unreadable time is never treated as fresh
});
test('opening quiet window silences everything except stop-related events', () => {
  const c = ctx({quiet: true});
  const t = one([alert('TARGET_1_HIT')], c);
  assert.deepEqual([t.sound, t.visual], [null, 'static']);
  assert.ok(t.why.some(w => /quiet/.test(w)));
  for (const type of ['STOP_HIT', 'STOP_NEAR', 'EARLY_EXIT_WARNING']) {   // T-890: DAILY_LIMIT_REACHED retired
    const e = one([alert(type, type.startsWith('DAILY') ? {position_id: null} : {})], c);
    assert.ok(e.sound && e.visual === 'flash', type);
  }
});
test('flood mode: only CRITICAL makes sound, visuals stay but slow down', () => {
  const c = ctx({flood: true});
  const target = one([alert('TARGET_1_HIT')], c), stop = one([alert('STOP_HIT')], c);
  assert.equal(target.sound, null);
  assert.equal(target.visual, 'flash');
  assert.equal(stop.sound, 'siren');
  const calm = fx.flashTiming(fx.CONFIG, false), slow = fx.flashTiming(fx.CONFIG, true);
  assert.ok(slow.period_ms > calm.period_ms);
  assert.equal(target.period_ms, slow.period_ms);
});
test('reduced motion: no flash, static outline + banner, sound unchanged', () => {
  const e = one([alert('STOP_HIT')], ctx({reduced: true}));
  assert.deepEqual([e.visual, e.banner, e.sound], ['static', true, 'siren']);
});
test('mute: visual stays, no sound; audio not unlocked yet: sound is requested but flagged', () => {
  const m = one([alert('STOP_HIT')], ctx({muted: true}));
  assert.deepEqual([m.sound, m.visual], [null, 'flash']);
  const locked = one([alert('STOP_HIT')], ctx({soundReady: false}));
  assert.ok(locked.why.some(w => /audio/.test(w)));
});
test('WCAG 2.3.1: never more than 3 flashes a second and a sequence never exceeds 5 seconds', () => {
  for (const cfg of [fx.CONFIG, {...fx.CONFIG, flash: {...fx.CONFIG.flash, period_ms: 50, flood_period_ms: 10}}]) {
    for (const flood of [false, true]) {
      const t = fx.flashTiming(cfg, flood);
      assert.ok(1000 / t.period_ms <= 3, `${t.period_ms} ms`);
      assert.ok(t.count * t.period_ms <= cfg.flash.max_seconds * 1000);
      assert.ok(t.count >= 1);
    }
  }
  for (const [, def] of Object.entries(fx.CONFIG.events)) if (def.repeat) assert.ok(def.repeat.times <= 3);
});
test('derived: stop approaching and target approaching from a live row; stale or closing rows are ignored', () => {
  const row = {position_id: 'P9', key: 'P9', name: 'X CE', tradingsymbol: 'X', side: 'BUY', avg_price: 100, ltp: 91.5, stop: 90, current_stop: 90, targets: [112, 120, 130]};
  const got = fx.classify({now: NOW, active: [row]});
  assert.deepEqual(got.map(e => e.event), ['STOP_APPROACHING']);   // 1.5 left of a 10 risk
  const near = fx.classify({now: NOW, active: [{...row, ltp: 111}]});
  assert.deepEqual(near.map(e => e.event), ['TARGET_APPROACHING']);
  assert.equal(near[0].level, 1);
  assert.equal(fx.classify({now: NOW, active: [{...row, ltp: 100}]}).length, 0);
  // T-366 (Q-009): a stale quote on a held trade is a visible warning, never silence and never a price-based approach event
  const blind = fx.plan(fx.classify({now: NOW, active: [{...row, quote_stale: true, quote_age_seconds: 900}]}), ctx());
  assert.deepEqual(blind.map(e => e.event), ['QUOTE_STALE']);
  assert.equal(blind[0].banner, true); assert.match(blind[0].text, /STALE PRICE \(15 min old\).*NOT being watched/);
  assert.equal(fx.classify({now: NOW, active: [{...row, quote_stale: true, ltp: 91.5}]}).some(e => e.event === 'STOP_APPROACHING'), false);
  assert.equal(fx.classify({now: NOW, active: [{...row, closing: true}]}).length, 0);
  assert.equal(fx.classify({now: NOW, active: [{...row, ltp: 89}]}).length, 0);   // through the stop: the server STOP_HIT alert owns that
  const short = {...row, side: 'SELL', avg_price: 100, ltp: 108.5, stop: 110, current_stop: 110, targets: [88]};
  assert.deepEqual(fx.classify({now: NOW, active: [short]}).map(e => e.event), ['STOP_APPROACHING']);
  const effs = fx.plan(fx.classify({now: NOW, active: [row]}), ctx());
  assert.deepEqual([effs[0].sound, effs[0].severity], ['siren', 'warn']);
});
test('picks and ideas never make an effect (user 6 Oct: only trades the user has taken)', () => {
  const picks = {mode: 'observe', picks: [{symbol: 'ITC', status: 'NEAR'}, {symbol: 'SBIN', status: 'TRIGGERED'}]};
  assert.equal(fx.classify({now: NOW, picks, prevPicks: new Map([['ITC', 'WATCHING']])}).length, 0);
  assert.equal(fx.classify({now: NOW, alerts: [alert('NEW_IDEA', {position_id: null, category: 'OPTION_IDEA'}), alert('IDEA', {position_id: null})]}).length, 0);
  assert.ok(!Object.keys(fx.CONFIG.events).some(k => /^PICK_/.test(k)));
});
test('sound budget: non-CRITICAL sounds are rate limited, CRITICAL never gap-limited', () => {
  const s = {};
  assert.equal(fx.soundBudget(s, 0, 'good', 'a|x'), true);
  assert.equal(fx.soundBudget(s, 2000, 'good', 'b|x'), false);     // inside the minimum gap
  assert.equal(fx.soundBudget(s, 9000, 'good', 'a|x'), false);     // same position + kind inside the window
  assert.equal(fx.soundBudget(s, 9000, 'critical', 'a|x'), true);
  assert.equal(fx.soundBudget(s, 9500, 'critical', 'c|x'), true);
  const f = {};
  let played = 0;
  for (let i = 0; i < 100; i++) if (fx.soundBudget(f, i * 10000, 'warn', 'k' + i)) played += 1;   // a 1000 s flood of warnings
  assert.ok(played <= Math.ceil(1000 / 300) * fx.CONFIG.sound.noncritical_per_5min);
});
test('static checks: no HTML string building, no Notification API, no order calls, no audio files', () => {
  for (const f of ['alerts-fx.js', 'alerts-fx.css', 'trade-alarm.js']) {
    const src = fs.readFileSync(path.join(dashboard, f), 'utf8');
    assert.ok(!/innerHTML|outerHTML|insertAdjacentHTML|document\.write/.test(f === 'trade-alarm.js' ? src.replace(/enable\.innerHTML=[^;]*;/g, '') : src), f);
    assert.ok(!/place_order|modify_order|cancel_order/.test(src), f);
    assert.ok(!/new Notification|Notification\.requestPermission/.test(src), f);
  }
  const js = fs.readFileSync(path.join(dashboard, 'alerts-fx.js'), 'utf8');
  assert.ok(!/\.(mp3|wav|ogg)\b|new Audio\(/.test(js));
  assert.ok(/UNCALIBRATED/.test(js));
  assert.ok(/prefers-reduced-motion/.test(fs.readFileSync(path.join(dashboard, 'alerts-fx.css'), 'utf8')));
  assert.ok(!/fetch\([^)]*method:\s*['"](POST|PUT|DELETE)/.test(js));   // read-only GETs; the acknowledge goes through alert-acks.js
});
test('wiring: routes and allowlists carry both new files', () => {
  const routes = fs.readFileSync(path.join(__dirname, '../web/lib/orchestrator-routes.cjs'), 'utf8');
  assert.match(routes, /'alerts-fx\.js'/);
  assert.match(routes, /'alerts-fx\.css'/);
  const api = fs.readFileSync(path.join(__dirname, '../orchestrator/api.py'), 'utf8');
  assert.match(api, /'alerts-fx'/);
  assert.match(api, /"\/alerts-fx\.css"/);
  assert.match(fs.readFileSync(path.join(dashboard, 'trade-alarm.js'), 'utf8'), /alerts-fx\.js/);
});
test('stop-related alert types use plan-framed wording, not an instruction', () => {
  assert.equal(one([alert('STOP_HIT')]).text, 'NIFTY 24500 CE: Stop level reached: your plan says exit');
  assert.match(one([alert('TRAILING_STOP_HIT')]).text, /Trailing stop reached: your plan says exit/);
});

test('T-1115: a STOP_HIT after an explicit trail names the trailing stop and carries its history', () => {
  const stop = alert('STOP_HIT', {event_at: '2026-10-06T10:29:55+05:30'});
  const active = [{position_id: 'P1', name: 'NIFTY 24500 CE', alerts: [
    {type: 'STOP_TRAILED', at: '2026-10-06T10:29:00+05:30', detail: {previous_stop: 18.35, new_stop: 47.15}},
  ]}];
  const e = one([stop], ctx(), {active});
  assert.match(e.text, /Trailing stop reached: your plan says exit/);
  assert.match(e.text, /Trail history: 18\.35 → 47\.15 at 10:29/);
});

test('code review 23 Oct #3: a TRAILING_STOP_HIT keeps its trail history (old code: only the raw type STOP_HIT had one)', () => {
  const stop = alert('TRAILING_STOP_HIT', {event_at: '2026-10-06T10:29:55+05:30'});
  const active = [{position_id: 'P1', name: 'NIFTY 24500 CE', alerts: [
    {type: 'TRAIL_MOVED', at: '2026-10-06T09:34:00+05:30', detail: {previous_stop: 108.40, new_stop: 147.45}},
  ]}];
  const e = one([stop], ctx(), {active});
  assert.match(e.text, /Trailing stop reached: your plan says exit/);
  assert.match(e.text, /Trail history: 108\.40 → 147\.45 at 09:34/);
  const [c] = fx.classify({now: Date.parse('2026-10-06T10:30:00+05:30'), alerts: [stop], active});
  assert.match(c.detail, /^Trailing stop reached: your plan says exit · Trail history: 108\.40 → 147\.45 at 09:34$/);
});

test('T-366: events from an earlier IST day or older than the cap never reach the effects layer (X4a Friday stop on Monday)', () => {
  const monday = Date.parse('2026-10-12T09:20:00+05:30');
  const fri = alert('STOP_HIT', {event_id: 'TRK-STOP-P77', position_id: 'P77', event_at: '2026-10-09T10:00:00+05:30'});
  assert.equal(fx.classify({now: monday, alerts: [fri], active: []}).length, 0);
  const today = alert('STOP_HIT', {event_id: 'TRK-STOP-P78', event_at: '2026-10-12T09:19:50+05:30'});
  assert.equal(fx.classify({now: monday, alerts: [today], active: []}).length, 1);
  const lastNight = alert('STOP_HIT', {event_id: 'N', event_at: '2026-10-11T23:50:00+05:30'});   // yesterday, 9.5 h old
  assert.equal(fx.classify({now: monday, alerts: [lastNight], active: []}).length, 0);
  const capped = {...fx.CONFIG, max_event_age_seconds: 600};
  const sameDay = alert('STOP_HIT', {event_id: 'S', event_at: '2026-10-12T09:00:00+05:30'});
  assert.equal(fx.classify({now: monday, alerts: [sameDay], active: []}, capped).length, 0);
  assert.equal(fx.classify({now: monday, alerts: [sameDay], active: []}).length, 1);
});
test('T-366: an idea lifecycle stop sounds only when its idea is linked to an active position', () => {
  const ideaStop = {event_id: 'IDEA-STOP', event_type: 'STOP_HIT', category: 'OPTION_IDEA', idea_id: 'idea-1',
    event_at: iso(5), tradingsymbol: 'NIFTY26OCT24500CE'};
  const active = [{position_id: 'P77', key: 'P77', name: 'NIFTY 24500 CE', tradingsymbol: 'NIFTY26OCT24500CE',
    link: {idea_id: 'idea-1'}}];
  assert.equal(fx.classify({now: NOW, alerts: [ideaStop], active: []}).length, 0);
  const effects = fx.plan(fx.classify({now: NOW, alerts: [ideaStop], active}), ctx());
  assert.equal(effects.length, 1);
  assert.deepEqual([effects[0].positionId, effects[0].sound, effects[0].banner], ['P77', 'siren', true]);
});
test('T-909 (replaces T-366 X4c): no volume any more; the one button says Sound off when muted, never Sound on', () => {
  const src = fs.readFileSync(path.join(dashboard, 'alerts-fx.js'), 'utf8');
  assert.doesNotMatch(src, /prefs\.volume|type = 'range'|fx-volume/);
  assert.equal(fx.soundButton({muted: true, ready: true}).text, 'Sound off');
  assert.equal(fx.soundButton({muted: true, ready: false}).text, 'Sound off');
});
test('2026-10-07 desk review item 3: STALE PRICE banner is red danger, never a green NOTE, and only while the market is open', () => {
  const row = {position_id: 'P9', key: 'P9', name: 'X CE', tradingsymbol: 'X', side: 'BUY', avg_price: 100, ltp: 91.5, stop: 90, targets: [112], quote_stale: true, quote_age_seconds: 900};
  const blind = fx.plan(fx.classify({now: NOW, active: [row], marketOpen: true}), ctx());
  const tone = fx.bannerTone(blind.filter(e => e.banner));
  assert.equal(tone.sev, 'danger'); assert.deepEqual(tone.labels, ['STALE PRICE']);
  assert.equal(fx.classify({now: NOW, active: [row], marketOpen: false}).length, 0);   // market closed: no stale banner
  assert.equal(fx.classify({now: NOW, active: [], marketOpen: true}).length, 0);       // no open taken trade: nothing
  for (const mode of ['PRE_OPEN', 'CLOSED', 'HOLIDAY']) assert.equal(fx.marketOpenFor(mode), false, mode);
  for (const mode of ['LIVE', 'CLOSING', undefined]) assert.equal(fx.marketOpenFor(mode), true, String(mode));
  assert.equal(fx.bannerTone([{severity: 'good', event: 'TARGET_HIT'}]).sev, 'good');
  assert.equal(fx.bannerTone([{severity: 'critical', event: 'STOP_HIT'}, {severity: 'warn', event: 'QUOTE_STALE'}]).sev, 'critical');
  const css = fs.readFileSync(path.join(dashboard, 'alerts-fx.css'), 'utf8');
  assert.match(css, /\.fx-banner\[data-sev="danger"\] \{ border-color: rgb\(var\(--fx-critical\)\)/);
  assert.match(css, /\.fx-banner-item\.fx-warn \.fx-banner-label \{ background: rgb\(var\(--fx-critical\)\)/);
});
test('T-400.10: the new Tracker event types map to the alerts.yaml tiers (critical / action / info)', () => {
  const yaml = fs.readFileSync(path.join(__dirname, '../config/alerts.yaml'), 'utf8');
  const tier = name => {
    const block = yaml.slice(yaml.indexOf(`  ${name}:`));
    const list = block.slice(block.indexOf('events: [') + 9, block.indexOf(']'));
    return list.replace(/#[^\n]*/g, '').split(/[\s,]+/).filter(Boolean);
  };
  const critical = tier('critical'), action = tier('action');
  const account = {position_id: 'DAY-2026-10-06', tradingsymbol: 'ACCOUNT', name: undefined};
  for (const [type, sound] of [['PLAN_EXIT_REACHED', 'coins']]) {   // T-890: DAILY_BUDGET_USED retired
    assert.ok(critical.includes(type), type);
    const e = one([alert(type, type.startsWith('DAILY') ? account : {})]);
    assert.deepEqual([e.severity, e.sound, e.banner, e.visual], ['critical', sound, true, 'flash'], type);
    assert.ok(one([alert(type, type.startsWith('DAILY') ? account : {})], ctx({quiet: true})).sound, `${type} sounds in the quiet window`);
  }
  // user 8 Oct 2026: plan exit near = coins (time to book), watch lost = siren; the daily-budget-low note stays silent
  for (const [type, sound] of [['PLAN_EXIT_NEAR', 'coins'], ['WATCH_LOST', 'siren']]) {   // T-890: DAILY_BUDGET_LOW retired
    assert.ok(action.includes(type), type);
    const e = one([alert(type, type === 'PLAN_EXIT_NEAR' ? {} : account)]);
    assert.ok(e, type);
    assert.equal(e.severity, 'warn', type);
    assert.equal(e.sound, sound, type);
  }
  assert.equal(one([alert('WATCH_LOST', account)]).banner, true);   // money at risk with no watcher is visible
  for (const type of ['POSITION_ADDED', 'USER_STOP_MOVED']) {
    assert.ok(!critical.includes(type) && !action.includes(type), `${type} is INFO in alerts.yaml`);
    const e = one([alert(type)]);
    assert.deepEqual([e.severity, e.sound, e.banner, e.visual], ['info', null, false, 'static'], type);
  }
  const labels = Object.values(fx.CONFIG.events).map(d => d.label).join(' ');
  assert.doesNotMatch(labels, /1,?500|2,?500/);
});

// ── user 8 Oct 2026: relevant sounds on the Orchestrator desk (siren / coins / new-idea chime), SIMULATED events ──────
test('8 Oct: event -> sound mapping (siren for stop-side, coins for book-profit, chime for a new idea)', () => {
  const sound = (type, extra) => one([alert(type, extra)]).sound;
  for (const t of ['STOP_HIT', 'TRAILING_STOP_HIT', 'STOP_NEAR', 'EARLY_EXIT_WARNING']) assert.equal(sound(t), 'siren', t);
  for (const t of ['TARGET_1_HIT', 'TARGET_REACHED', 'TRAIL_MOVED', 'STOP_TRAILED', 'PLAN_EXIT_NEAR', 'PLAN_EXIT_REACHED']) assert.equal(sound(t), 'coins', t);
  for (const n of ['siren', 'coins', 'chime']) assert.ok(Array.isArray(fx.TONES[n]) && fx.TONES[n].length, n);
  const sirenLen = Math.max(...fx.TONES.siren.map(([, at, dur]) => at + dur));
  assert.ok(sirenLen >= 2.0 && sirenLen <= 2.6, `siren lasts about 2.2 s (9 Oct: a bit longer) (${sirenLen})`);
  assert.ok(fx.TONES.siren.every(t => Number.isFinite(t[4])), 'siren rises and falls (glide)');
  const q = (id, over = {}) => ({event_id: id, status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', payload: {event_type: 'IDEA'}, ...over});
  const st = {};
  assert.deepEqual(fx.newIdeaIds([q('a')], st), []);                       // the first payload only primes (a reload never chimes)
  assert.deepEqual(fx.newIdeaIds([q('a'), q('b'), q('s', {category: 'STOCK_IDEA', payload: {event_type: 'ACTIVATED'}})], st), ['b', 's']);
  assert.deepEqual(fx.newIdeaIds([q('a'), q('b'), q('s')], st), []);       // once per idea
  assert.deepEqual(fx.newIdeaIds([q('x', {risk_gate: {verdict: 'BLOCK'}}), q('w', {category: 'WATCHLIST'}), q('t', {payload: {event_type: 'TARGET_1_HIT'}})], st), []);
});
test('8 Oct: coalescing plays the highest-priority sound once inside 5 s (siren > coins > chime), never delays a siren', () => {
  const s = {};
  assert.equal(fx.coalesce(s, 0, 'chime'), true);
  assert.equal(fx.coalesce(s, 1000, 'chime'), false);   // same priority inside the window
  assert.equal(fx.coalesce(s, 1500, 'coins'), true);    // higher: plays at once
  assert.equal(fx.coalesce(s, 2000, 'chime'), false);
  assert.equal(fx.coalesce(s, 2500, 'siren'), true);    // a siren is never held back
  assert.equal(fx.coalesce(s, 3000, 'coins'), false);
  assert.equal(fx.coalesce(s, 3000 + fx.COALESCE_MS, 'chime'), true);   // window over
  assert.equal(fx.COALESCE_MS, 5000);
  assert.ok(fx.SOUND_PRIORITY.siren > fx.SOUND_PRIORITY.coins && fx.SOUND_PRIORITY.coins > fx.SOUND_PRIORITY.chime);
});
test('8 Oct: mute is respected (no siren / coins effect sound, no chime); quiet window and flood keep the chime silent', () => {
  assert.equal(one([alert('STOP_HIT')], ctx({muted: true})).sound, null);
  assert.equal(one([alert('TARGET_1_HIT')], ctx({muted: true})).sound, null);
  assert.equal(fx.chimeAllowed(ctx({muted: true})), false);
  assert.equal(fx.chimeAllowed(ctx({quiet: true})), false);
  assert.equal(fx.chimeAllowed(ctx({flood: true})), false);
  assert.equal(fx.chimeAllowed(ctx()), true);
});
test('8 Oct: three sound families (T-909: the Sound test button is gone with the other extra sound controls)', () => {
  assert.deepEqual(Object.keys(fx.TONES).filter(n => ['siren', 'coins', 'chime'].includes(n)), ['siren', 'coins', 'chime']);
  assert.equal(fx.SOUND_TEST, undefined); assert.equal(fx.soundTestPlan, undefined);
  const src = fs.readFileSync(path.join(dashboard, 'alerts-fx.js'), 'utf8');
  assert.doesNotMatch(src, /fx-test|Sound test'/);
  assert.match(src, /siren[\s\S]*\|[\s\S]*coins[\s\S]*\|[\s\S]*chime/);   // the mapping table in the code comment
});

// ── User decisions 8 Oct 2026 (market expert panel Q4): new-idea sound only for top-ranked ideas, none from 14:45 IST;
// exit and stop sounds always play. SIMULATED policy and queue items; expected values written out by hand.
const POLICY = {
  new_idea_sound: {mode: 'top_ranked', until_ist: '14:45', summary_from_ist: '15:45', valid: true, reason: null},
  ranking: {available: true, top_n: 6, index_underlyings: ['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY'], buy: [{symbol: 'RELIANCE', rank: 1}, {symbol: 'TCS', rank: 4}], sell: [{symbol: 'INFY', rank: 2}]},
};
const at = hm => Date.parse(`2026-10-08T${hm}:00+05:30`);
const qItem = (id, symbol, optionType, extra = {}) => ({event_id: id, status: 'PENDING_APPROVAL', category: 'FNO_IDEA', segment: 'FNO',
  payload: {event_type: 'IDEA', idea_id: `I-${id}`, symbol, contract: {underlying: symbol, option_type: optionType, tradingsymbol: `${symbol}26OCT100${optionType}`}}, ...extra});

test('8 Oct: a top-ranked new idea chimes before 14:45; a not-top-ranked one is silent with its note', () => {
  const top = fx.newIdeaSound(qItem('A', 'RELIANCE', 'CE'), POLICY, at('11:00'));
  assert.equal(top.sound, true); assert.equal(top.note, 'top-ranked #1');
  const rest = fx.newIdeaSound(qItem('B', 'SBIN', 'CE'), POLICY, at('11:00'));
  assert.equal(rest.sound, false); assert.equal(rest.note, "no sound: not in today's top-6 scan");
  // the direction matters: INFY is ranked on the SELL side only, so an INFY CE (bullish) is not top-ranked; INFY PE is
  assert.equal(fx.newIdeaSound(qItem('C', 'INFY', 'CE'), POLICY, at('11:00')).sound, false);
  assert.equal(fx.newIdeaSound(qItem('D', 'INFY', 'PE'), POLICY, at('11:00')).note, 'top-ranked #2');
  // a stock idea uses its side
  assert.equal(fx.newIdeaSound({event_id: 'S', payload: {symbol: 'TCS', side: 'BUY'}}, POLICY, at('11:00')).sound, true);
});

test('8 Oct: no new-idea sound from 14:45 IST, even for a top-ranked idea; 14:44 still chimes', () => {
  assert.equal(fx.newIdeaSound(qItem('A', 'RELIANCE', 'CE'), POLICY, at('14:44')).sound, true);
  const late = fx.newIdeaSound(qItem('A', 'RELIANCE', 'CE'), POLICY, at('14:45'));
  assert.equal(late.sound, false); assert.equal(late.note, 'no sound after 14:45');
  assert.equal(fx.newIdeaSound(qItem('A', 'RELIANCE', 'CE'), POLICY, at('15:10')).note, 'no sound after 14:45');
  // the cut-off is the configured value, not a constant in this file
  const p2 = {...POLICY, new_idea_sound: {...POLICY.new_idea_sound, until_ist: '13:00'}};
  assert.equal(fx.newIdeaSound(qItem('A', 'RELIANCE', 'CE'), p2, at('13:30')).note, 'no sound after 13:00');
  const src = fs.readFileSync(path.join(dashboard, 'alerts-fx.js'), 'utf8');
  assert.doesNotMatch(src, /['"`]14:45['"`]/);
});

test('8 Oct: modes all / off, rank unavailable, and a missing or invalid policy (earlier behaviour: may chime)', () => {
  const all = {...POLICY, new_idea_sound: {...POLICY.new_idea_sound, mode: 'all'}};
  assert.equal(fx.newIdeaSound(qItem('B', 'SBIN', 'CE'), all, at('11:00')).sound, true);
  assert.equal(fx.newIdeaSound(qItem('B', 'SBIN', 'CE'), all, at('15:00')).sound, false);
  const off = {...POLICY, new_idea_sound: {...POLICY.new_idea_sound, mode: 'off'}};
  assert.equal(fx.newIdeaSound(qItem('A', 'RELIANCE', 'CE'), off, at('10:00')).note, 'no sound: new-idea sound is off');
  const noRank = {...POLICY, ranking: {available: false, reason: 'no daily scan stored yet'}};
  assert.equal(fx.newIdeaSound(qItem('A', 'RELIANCE', 'CE'), noRank, at('10:00')).note, 'no sound: rank unavailable (no daily scan stored yet)');
  assert.equal(fx.newIdeaSound(qItem('B', 'SBIN', 'CE'), null, at('15:00')).sound, true);
  assert.equal(fx.newIdeaSound(qItem('B', 'SBIN', 'CE'), {new_idea_sound: {valid: false, reason: 'bad'}}, at('15:00')).sound, true);
  // the listed note is decided at the idea's own event time
  assert.equal(fx.ideaSoundNote({...qItem('A', 'RELIANCE', 'CE'), event_at: '2026-10-08T14:30:00+05:30'}, POLICY, at('15:30')), 'top-ranked #1');
});

test('8 Oct: exit and stop sounds always play, also after 14:45 and for any rank (plan() is unchanged)', () => {
  const late = Date.parse('2026-10-08T15:05:00+05:30');
  const stop = fx.plan(fx.classify({now: late, alerts: [{event_id: 'X1', event_type: 'STOP_HIT', position_id: 'P1', category: 'PERSONAL_TRADE', event_at: new Date(late - 5000).toISOString()}], active: []}), ctx());
  assert.equal(stop[0].sound, 'siren');
  const tgt = fx.plan(fx.classify({now: late, alerts: [{event_id: 'X2', event_type: 'TARGET_1_HIT', position_id: 'P1', category: 'PERSONAL_TRADE', event_at: new Date(late - 5000).toISOString()}], active: []}), ctx());
  assert.equal(tgt[0].sound, 'coins');
  const src = fs.readFileSync(path.join(dashboard, 'alerts-fx.js'), 'utf8');
  assert.match(src, /const loud = fresh\.filter\(id => newIdeaSound\(byId\.get\(id\), dayPolicy, now\)\.sound\)/);   // only the chime path reads the policy
});

test('8 Oct (user): index ideas always count as top-ranked, also with a missing scan; none after 14:45', () => {
  const nifty = qItem('N', 'NIFTY', 'PE');
  assert.deepEqual([fx.newIdeaSound(nifty, POLICY, at('10:00')).sound, fx.newIdeaSound(nifty, POLICY, at('10:00')).note], [true, 'index idea: always sounds']);
  const noScan = {...POLICY, ranking: {available: false, reason: 'no daily scan stored yet', index_underlyings: ['NIFTY', 'BANKNIFTY']}};
  assert.equal(fx.newIdeaSound(qItem('N2', 'BANKNIFTY', 'CE'), noScan, at('14:44')).sound, true);
  assert.equal(fx.newIdeaSound(qItem('S2', 'SBIN', 'CE'), noScan, at('11:00')).sound, false);   // a stock idea needs the scan
  assert.equal(fx.newIdeaSound(qItem('N3', 'NIFTY', 'CE'), POLICY, at('14:45')).note, 'no sound after 14:45');
  // the index list is served from config (instruments.yaml), never a list inside this file
  assert.doesNotMatch(fs.readFileSync(path.join(dashboard, 'alerts-fx.js'), 'utf8'), /['"]BANKNIFTY['"]/);
});

test('T-801: a target note on a position closed today leaves; a stop alert on it stays until acknowledged', () => {
  const at = new Date(NOW - 78 * 60000).toISOString();
  const target = {event_id: 't1', event_type: 'TARGET_1_HIT', event_at: at, category: 'PERSONAL_TRADE', position_id: 'p-22850', tradingsymbol: 'NIFTY26O1922850CE'};
  const stop = {event_id: 's1', event_type: 'STOP_HIT', event_at: at, category: 'PERSONAL_TRADE', position_id: 'p-22850', tradingsymbol: 'NIFTY26O1922850CE'};
  const still = fx.classify({now: NOW, alerts: [target, stop], active: []});
  assert.deepEqual(still.map(e => e.id).sort(), ['s1', 't1']);                           // closed list unknown: both kept
  const after = fx.classify({now: NOW, alerts: [target, stop], active: [], closed: ['p-22850']});
  assert.deepEqual(after.map(e => e.id), ['s1']);                                        // the exit is known: only the stop stays
  const reopened = fx.classify({now: NOW, alerts: [target], active: [{position_id: 'p-22850', key: 'p-22850', side: 'BUY'}], closed: ['p-22850']});
  assert.deepEqual(reopened.map(e => e.id), ['t1']);                                     // open again: the open row wins
});

test('T-803: only a same-origin parent shell gesture unlocks the embedded Desk audio', () => {
  const parent = {}, win = {parent, location: {origin: 'http://127.0.0.1:3300'}};
  const msg = (over = {}) => ({source: parent, origin: 'http://127.0.0.1:3300', data: {mm: 'shell-gesture', v: 1}, ...over});
  assert.equal(fx.isShellGesture(msg(), win), true);
  assert.equal(fx.isShellGesture(msg({origin: 'http://evil.example'}), win), false);       // another origin
  assert.equal(fx.isShellGesture(msg({source: {}}), win), false);                           // not our parent window
  assert.equal(fx.isShellGesture(msg({data: {mm: 'shell-gesture', v: 2}}), win), false);   // unknown version
  assert.equal(fx.isShellGesture(msg({data: 'shell-gesture'}), win), false);
  const top = {location: {origin: 'http://127.0.0.1:3300'}}; top.parent = top;              // the Desk opened standalone
  assert.equal(fx.isShellGesture({source: top, origin: 'http://127.0.0.1:3300', data: {mm: 'shell-gesture', v: 1}}, top), false);
});
