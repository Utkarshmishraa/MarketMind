// T-386 follow-up (CURRENT_STATE 7 Oct: "the Kite symbol copy can still paste garbled text"): the Orchestrator desks copy
// EXACTLY the plain Kite tradingsymbol, on the plain-HTTP LAN page too. SIMULATED symbols only; no broker call.
const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');
const F = require(path.join(__dirname, '../orchestrator/dashboard/desk-format.js'));

// A minimal document: records what the off-screen textarea held when execCommand('copy') ran.
function fakeDocument({execResult = true, throws = false} = {}) {
  const copied = [];
  const children = new Set();
  const doc = {
    activeElement: null,
    body: {appendChild: n => children.add(n), removeChild: n => children.delete(n)},
    createElement: () => ({value: '', style: {}, attrs: {}, selected: false,
      setAttribute(k, v) { this.attrs[k] = v; }, focus() { doc.activeElement = this; }, select() { this.selected = true; },
      setSelectionRange() { this.selected = true; }}),
    execCommand(command) {
      if (throws) throw new Error('blocked');
      const area = [...children][0];
      if (command === 'copy' && area && area.selected) copied.push(area.value);
      return execResult;
    },
  };
  return {doc, copied, children};
}
const run = (text, env) => new Promise(resolve => F.copyPlainText(text, resolve, env));

test('kiteSymbolText: prefix, NBSP, zero-width, BOM, bidi marks and soft hyphens are removed; junk gives ""', () => {
  assert.equal(F.kiteSymbolText('NFO:NIFTY26O1322550CE'), 'NIFTY26O1322550CE');
  assert.equal(F.kiteSymbolText(' NIFTY26O1322550CE '), 'NIFTY26O1322550CE');
  assert.equal(F.kiteSymbolText('﻿NIFTY26O13​22550CE'), 'NIFTY26O1322550CE');
  assert.equal(F.kiteSymbolText('‎NIFTY26OCT­25000CE⁩'), 'NIFTY26OCT25000CE');
  assert.equal(F.kiteSymbolText('ＮＩＦＴＹ26OCTFUT'), 'NIFTY26OCTFUT');
  assert.equal(F.kiteSymbolText('banknifty26oct52000pe'), 'BANKNIFTY26OCT52000PE');
  assert.equal(F.kiteSymbolText('M&M'), 'M&M');
  assert.equal(F.kiteSymbolText('NIFTY 13th w OCT 22550 CE'), '');
  assert.equal(F.kiteSymbolText(null), '');
  assert.equal(F.kiteSymbolText('<b>x</b>'), '');
});

test('plain-HTTP LAN page (no secure context): textarea + execCommand copies exactly the symbol', async () => {
  const {doc, copied, children} = fakeDocument();
  assert.equal(await run('NIFTY26O1322550CE', {win: {isSecureContext: false, navigator: {}}, doc}), true);
  assert.deepEqual(copied, ['NIFTY26O1322550CE']);
  assert.equal(children.size, 0);   // the helper textarea is removed again
});

test('an insecure page that still exposes navigator.clipboard uses the synchronous fallback (inside the click)', async () => {
  let called = false;
  const {doc, copied} = fakeDocument();
  const win = {isSecureContext: false, navigator: {clipboard: {writeText: async () => { called = true; }}}};
  assert.equal(await run('X1', {win, doc}), true);
  assert.equal(called, false);
  assert.deepEqual(copied, ['X1']);
});

test('secure page: navigator.clipboard.writeText; a refusal falls back to the textarea', async () => {
  const written = [];
  const {doc, copied} = fakeDocument();
  const win = {isSecureContext: true, navigator: {clipboard: {writeText: async t => { written.push(t); }}}};
  assert.equal(await run('NIFTY26OCTFUT', {win, doc}), true);
  assert.deepEqual(written, ['NIFTY26OCTFUT']);
  assert.deepEqual(copied, []);
  win.navigator.clipboard.writeText = async () => { throw new Error('denied'); };
  assert.equal(await run('NIFTY26OCTFUT', {win, doc}), true);
  assert.deepEqual(copied, ['NIFTY26OCTFUT']);
});

test('nothing could copy: done(false), so the desk selects the code and says "Copy failed - select and copy"', async () => {
  const insecure = {isSecureContext: false, navigator: {}};
  assert.equal(await run('X', {win: insecure, doc: fakeDocument({execResult: false}).doc}), false);
  assert.equal(await run('X', {win: insecure, doc: fakeDocument({throws: true}).doc}), false);
  assert.equal(await run('X', {win: insecure, doc: null}), false);
  assert.equal(await run('', {win: insecure, doc: fakeDocument().doc}), false);
  assert.equal(F.COPY_LABEL.failed, 'Copy failed - select and copy');
  for (const label of Object.values(F.COPY_LABEL)) assert.match(label, /^[\x20-\x7e]+$/);   // plain ASCII, no mojibake
});
