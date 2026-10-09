// T-394.3 sound ownership (alerts-fx.js): exactly ONE MarketMind tab or frame plays alert sounds. SIMULATED tabs only.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const dashboard = path.join(__dirname, '../orchestrator/dashboard');
const fx = require(path.join(dashboard, 'alerts-fx.js'));

// A localStorage stand-in shared by the tabs of one origin.
function origin() {
  const m = new Map();
  return {get length() { return m.size; }, key: i => [...m.keys()][i] ?? null, getItem: k => (m.has(k) ? m.get(k) : null),
    setItem: (k, v) => m.set(k, String(v)), removeItem: k => m.delete(k), map: m};
}
let clock = 1_000_000;
const now = () => clock;
const tab = (storage, id, extra = {}) => fx.createSoundOwner({storage, id, now, ...extra});
const owners = list => list.filter(t => t.elect()).map(t => t.id);

test('election: a desk record wins, else the most recently focused; stale records are ignored; ties are stable', () => {
  const t = 5000;
  assert.equal(fx.electSoundOwner([], t), null);
  assert.equal(fx.electSoundOwner([{id: 'a', focusedAt: 1, seen: t}, {id: 'b', focusedAt: 2, seen: t}], t), 'b');
  assert.equal(fx.electSoundOwner([{id: 'a', focusedAt: 9, seen: t}, {id: 'b', desk: true, focusedAt: 2, seen: t}], t), 'b');
  assert.equal(fx.electSoundOwner([{id: 'a', focusedAt: 9, seen: t - fx.OWNER_STALE_MS - 1}, {id: 'b', focusedAt: 2, seen: t}], t), 'b');
  assert.equal(fx.electSoundOwner([{id: 'b', focusedAt: 3, seen: t}, {id: 'a', focusedAt: 3, seen: t}], t), 'a');
  assert.ok(fx.OWNER_STALE_MS > 60000, 'longer than the 1-minute timer alignment of hidden tabs');
});

test('three Athena tabs on one origin: exactly one owner, and it follows focus', () => {
  const s = origin();
  const a = tab(s, 'A', {focusedAt: 10}), b = tab(s, 'B', {focusedAt: 20}), c = tab(s, 'C', {focusedAt: 5});
  [a, b, c].forEach(x => x.beat());
  assert.deepEqual(owners([a, b, c]), ['B']);
  clock += 1000; c.update({focusedAt: clock});            // the user focuses tab C
  assert.deepEqual(owners([a, b, c]), ['C']);
  b.update({desk: true});                                  // B opens the desk: the desk tab wins over focus
  assert.deepEqual(owners([a, b, c]), ['B']);
  b.leave();                                               // the desk tab closes (pagehide)
  assert.deepEqual(owners([a, c]), ['C']);
});

test('a crashed owner stops counting after the stale time; storage blocked = the tab owns itself (never silent by error)', () => {
  const s = origin();
  const a = tab(s, 'A', {focusedAt: 50}), b = tab(s, 'B', {focusedAt: 10});
  a.beat(); b.beat();
  assert.deepEqual(owners([a, b]), ['A']);
  clock += fx.OWNER_STALE_MS + 1; b.beat();               // A stopped beating (crashed)
  assert.equal(b.isOwner(), true);
  const blocked = {get length() { throw new Error('blocked'); }, key() { throw new Error('blocked'); }, getItem() { throw new Error('blocked'); }, setItem() { throw new Error('blocked'); }, removeItem() {}};
  assert.equal(tab(blocked, 'Z').beat(), true);
  assert.equal(tab(null, 'Y').beat(), true);
});

test('onChange reports ownership changes; stop() leaves the election for good', () => {
  const s = origin(), seen = [];
  const a = tab(s, 'A', {focusedAt: 1, onChange: (o, w) => seen.push([o, w])});
  a.beat();
  const b = tab(s, 'B', {focusedAt: 2}); b.beat();
  a.onStorage({key: fx.OWNER_PREFIX + 'B'});
  assert.deepEqual(seen, [[true, 'A'], [false, 'B']]);
  b.stop(); a.onStorage({key: fx.OWNER_PREFIX + 'B'});
  assert.equal(a.isOwner(), true);
  assert.equal(b.beat(), false);
});

test('deskMayPlay: framed = parent verdict AND own-origin election; not framed or no verdict = the election', () => {
  assert.equal(fx.deskMayPlay({embedded: false, parent: null, localOwner: true}), true);
  assert.equal(fx.deskMayPlay({embedded: true, parent: null, localOwner: true}), true);
  assert.equal(fx.deskMayPlay({embedded: true, parent: {owner: true}, localOwner: true}), true);
  assert.equal(fx.deskMayPlay({embedded: true, parent: {owner: false}, localOwner: true}), false);
  assert.equal(fx.deskMayPlay({embedded: true, parent: {owner: true}, localOwner: false}), false);
});

// Cross-origin: Athena :3000 tab A frames the desk from :8001; tab C is Athena on another page; tab B is a stand-alone
// :8001 desk. Shell election on :3000 (A desk-hosting, C), desk election on :8001 (A's frame under A's id, B).
function crossOrigin(focusA, focusB, focusC) {
  const athena = origin(), desk8001 = origin();
  const shellA = tab(athena, 'A', {desk: true, focusedAt: focusA}), shellC = tab(athena, 'C', {focusedAt: focusC});
  const frameA = tab(desk8001, 'tmp', {desk: true}), deskB = tab(desk8001, 'B', {desk: true, focusedAt: focusB});
  shellA.beat(); shellC.beat(); deskB.beat();
  frameA.update({id: 'A', adopt: true, focusedAt: focusA});      // the frame adopts its parent's id (postMessage verdict)
  [shellA, shellC, frameA, deskB].forEach(x => x.elect());
  const sounding = [];
  if (fx.deskMayPlay({embedded: true, parent: {owner: shellA.isOwner()}, localOwner: frameA.isOwner()})) sounding.push('frame A');
  if (fx.deskMayPlay({embedded: false, parent: null, localOwner: deskB.isOwner()})) sounding.push('desk B');
  if (shellC.isOwner()) sounding.push('shell C');                  // C hosts no desk: the shell itself plays
  // shell A never plays while its desk frame is connected (the frame plays for that tab)
  return sounding;
}

test('two tabs plus the :8001 frame: exactly one sounds whichever was focused last', () => {
  assert.deepEqual(crossOrigin(30, 10, 20), ['frame A']);
  assert.deepEqual(crossOrigin(10, 30, 20), ['desk B']);
  assert.deepEqual(crossOrigin(10, 20, 30), ['desk B']);            // desks beat the focused page C; B was focused after A
});

test('wiring: every desk sound path asks soundOwner(); the frame says hello to its parent; the test button still plays', () => {
  const src = fs.readFileSync(path.join(dashboard, 'alerts-fx.js'), 'utf8');
  const maybe = src.slice(src.indexOf('function maybePlay('), src.indexOf('function maybePlay(') + 400);
  assert.match(maybe, /if \(soundOwner\(\) !== true\) return false;/);
  const chime = src.slice(src.indexOf('function ideaChime('), src.indexOf('function ideaChime(') + 900);
  // T-459 moved the owner check into chimeSuppressionReason({owner: soundOwner()}); a non-owner still never chimes.
  assert.match(chime, /owner = soundOwner\(\)/);
  assert.match(chime, /chimeSuppressionReason\(\{[^}]*owner\}\)/);
  assert.match(chime, /if \(initialReason\) \{ rememberIdeaChime\(loud, initialReason\); return false; \}/);
  assert.match(src, /if \(owner !== true\) return 'no chime: another tab owns sound';/);
  assert.match(src, /mm: 'desk-hello'/);
  assert.match(src, /d\.mm !== 'sound-owner'/);
  assert.match(src, /ev\.source !== root\.parent/);
  assert.match(src, /SOUND_TEST\.forEach\(\(n, i\) => setTimeout\(\(\) => play\(n, 1, at\[i\]\.times\)/);
  assert.match(src, /DESK_POLL\.subscribe\(MONITOR_URL, MONITOR_MS,[\s\S]*whileHidden: true/);
});
