// T-909 (owner 17 Oct: "sound button should be moved on top of the ui so it stays on all the pages, just the button so
// sound volume control is not needed"): ONE sound on / off button; no volume, no Sound test, no speaker button.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const dashboard = path.join(__dirname, '../orchestrator/dashboard');
const fx = require(path.join(dashboard, 'alerts-fx.js'));
const read = f => fs.readFileSync(path.join(dashboard, f), 'utf8');

test('the saved preference is on / off only: an old volume is ignored, an old mute is honoured', () => {
  assert.equal(fx.PREFS_KEY, 'mia-fx-prefs');
  assert.deepEqual(fx.readSoundPrefs(null), {muted: false});
  assert.deepEqual(fx.readSoundPrefs('{"muted":true,"volume":0.35,"v":2}'), {muted: true});
  assert.deepEqual(fx.readSoundPrefs({muted: false, volume: 0}), {muted: false});   // the old "volume 0 = silent" is gone
  assert.deepEqual(fx.readSoundPrefs('{"muted":"yes"}'), {muted: false});
  assert.deepEqual(fx.readSoundPrefs('{broken'), {muted: false});
  assert.deepEqual(JSON.parse(fx.soundPrefsValue(true)), {muted: true, v: 3});
});

test('one click: off -> on, on but blocked by the browser -> unlock only, on -> off', () => {
  assert.equal(fx.soundAction({muted: true, ready: true}), 'on');
  assert.equal(fx.soundAction({muted: true, ready: false}), 'on');
  assert.equal(fx.soundAction({muted: false, ready: false}), 'unlock');
  assert.equal(fx.soundAction({muted: false, ready: true}), 'off');
  assert.deepEqual(['on', 'off', 'blocked'].map(st => fx.soundButton({muted: st === 'off', ready: st !== 'blocked'}).text), ['Sound on', 'Sound off', 'Enable sound']);
  assert.match(fx.soundButton({muted: true, ready: true}).title, /CRITICAL banners and flashes still show/);
});

test('the desk keeps no volume, no Sound test, no mute chip; framed it shows no sound control at all', () => {
  const src = read('alerts-fx.js');
  assert.doesNotMatch(src, /fx-volume|fx-mute|fx-enable|fx-test|type = 'range'|prefs\.volume|default_volume/);
  assert.match(src, /const ctl = embedded \? null : el\('span', 'fx-ctl'\)/);
  assert.match(src, /synth\(audio, name, 1, times\)/);                       // full level: the system volume decides
  assert.doesNotMatch(src, /mm: 'shell-play', v: 1, name, volume/);
  assert.match(src, /if \(onToggle\(ev\)\) return;/);                         // the button's own click is not a page unlock
  assert.match(src, /if \(st\.muted !== null\) prefs\.muted = st\.muted;/);   // the shell's button drives the framed desk
  assert.doesNotMatch(src, /prefs: \{muted: prefs\.muted/);                   // the desk never sends its own on / off
});

test('the Desk has no sound group (the shell has the one button); the entry alarm has no speaker button and obeys the one button', () => {
  const v2 = read('desk-v2.js'), alarm = read('trade-alarm.js'), css = read('desk-v2.css') + read('alerts-fx.css');
  assert.doesNotMatch(v2, /soundBar|fxSlot/);   // T-1401: the Desk lives only in the web shell, whose header holds the one sound button
  assert.doesNotMatch(v2, /fx-test|Sound test/);
  assert.doesNotMatch(alarm, /sound-btn|createOscillator|new \(window\.AudioContext/);
  assert.match(alarm, /fx\.soundOn&&fx\.soundOn\(\)/);
  assert.match(alarm, /window\.MIA_ALERT_FX\.play\('chime'\)/);
  assert.doesNotMatch(css, /fx-volume|fx-mute|fx-enable|fx-test|sound-btn/);
});
