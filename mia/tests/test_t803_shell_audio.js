// T-803 RECURRING (16 Oct): a framed Desk believes the shell's audio state only from its same-origin parent window.
const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');
const FX = require(path.join(__dirname, '../orchestrator/dashboard/alerts-fx.js'));

test('shell-audio from the same-origin parent is believed; anything else is ignored', () => {
  const parent = {};
  const win = {parent, location: {origin: 'http://127.0.0.1:3300'}};
  const msg = (over = {}) => ({source: parent, origin: 'http://127.0.0.1:3300', data: {mm: 'shell-audio', v: 1, running: true}, ...over});
  assert.deepEqual(FX.shellAudioState(msg(), win), {running: true, muted: null});   // an older shell: on / off unknown
  assert.deepEqual(FX.shellAudioState(msg({data: {mm: 'shell-audio', v: 1, running: false}}), win), {running: false, muted: null});
  // T-909: the shell's one sound on / off button travels with its audio state
  assert.deepEqual(FX.shellAudioState(msg({data: {mm: 'shell-audio', v: 1, running: true, muted: true}}), win), {running: true, muted: true});
  assert.deepEqual(FX.shellAudioState(msg({data: {mm: 'shell-audio', v: 1, running: true, muted: false}}), win), {running: true, muted: false});
  assert.deepEqual(FX.shellAudioState(msg({data: {mm: 'shell-audio', v: 1, running: true, muted: 'yes'}}), win), {running: true, muted: null});
  assert.equal(FX.shellAudioState(msg({origin: 'http://evil.test'}), win), null);
  assert.equal(FX.shellAudioState(msg({source: {}}), win), null);
  assert.equal(FX.shellAudioState(msg({data: {mm: 'shell-gesture', v: 1}}), win), null);
  assert.equal(FX.shellAudioState(msg(), {parent: null, location: win.location}), null);   // not framed
});
