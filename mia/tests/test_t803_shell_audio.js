// T-803 RECURRING (16 Oct): a framed Desk believes the shell's audio state only from its same-origin parent window.
const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');
const FX = require(path.join(__dirname, '../orchestrator/dashboard/alerts-fx.js'));

test('shell-audio from the same-origin parent is believed; anything else is ignored', () => {
  const parent = {};
  const win = {parent, location: {origin: 'http://127.0.0.1:3300'}};
  const msg = (over = {}) => ({source: parent, origin: 'http://127.0.0.1:3300', data: {mm: 'shell-audio', v: 1, running: true}, ...over});
  assert.equal(FX.shellAudioState(msg(), win), true);
  assert.equal(FX.shellAudioState(msg({data: {mm: 'shell-audio', v: 1, running: false}}), win), false);
  assert.equal(FX.shellAudioState(msg({origin: 'http://evil.test'}), win), null);
  assert.equal(FX.shellAudioState(msg({source: {}}), win), null);
  assert.equal(FX.shellAudioState(msg({data: {mm: 'shell-gesture', v: 1}}), win), null);
  assert.equal(FX.shellAudioState(msg(), {parent: null, location: win.location}), null);   // not framed
});
