// T-438 (03 V12): release-ui.js polls every 60 s and skips while the tab is hidden; operations.js fetches only while
// its panel is on screen and the tab is visible.
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const dash = path.join(__dirname, '..', 'orchestrator', 'dashboard');

function el() {
  const node = { isConnected: true, offsetParent: null, disabled: false, textContent: '', className: '', innerHTML: '',
    style: {}, children: [], dataset: {},
    querySelector: () => el(), querySelectorAll: () => [], replaceChildren() {}, appendChild() {}, append() {}, after() {},
    remove() {}, prepend() {}, before() {}, insertBefore() {}, addEventListener() {}, setAttribute() {}, closest: () => null };
  return node;
}

function load(file, { hidden, panelShown, v2Copy = false }) {
  const fetches = [], timers = [];
  const doc = { hidden, querySelector: (q) => (q === '.dv-rcopy' ? (v2Copy ? el() : null) : el()), querySelectorAll: () => [], createElement: () => el(),
    getElementById: () => el(), addEventListener() {}, body: el() };
  const sandbox = { document: doc, window: { addEventListener() {}, dispatchEvent() {} }, Event: function () {},
    fetch: async (u) => { fetches.push(u); return { ok: false, json: async () => ({}) }; },
    setInterval: (fn, ms) => { timers.push({ fn, ms }); return 1; }, console };
  sandbox.window.document = doc;
  const src = fs.readFileSync(path.join(dash, file), 'utf8');
  const created = [];
  doc.createElement = () => { const n = el(); n.offsetParent = panelShown ? {} : null; created.push(n); return n; };
  vm.runInNewContext(src, sandbox);
  return { fetches, timers, doc };
}

test('release-ui.js: 60 s interval, no fetch on a tick while hidden', () => {
  const r = load('release-ui.js', { hidden: true, panelShown: true });
  assert.strictEqual(r.timers.length, 1);
  assert.strictEqual(r.timers[0].ms, 60000);
  const before = r.fetches.length;
  r.timers[0].fn();
  assert.strictEqual(r.fetches.length, before, 'no fetch while the tab is hidden');
});

test('operations.js: no fetch while its panel is closed, fetches once it is on screen', () => {
  const closed = load('operations.js', { hidden: false, panelShown: false });
  closed.timers[0].fn();
  assert.deepStrictEqual(closed.fetches, [], 'nothing fetched while Operations is closed');
  const open = load('operations.js', { hidden: false, panelShown: true });
  assert.ok(open.fetches.length > 0, 'fetches when the panel is on screen');
  const hidden = load('operations.js', { hidden: true, panelShown: true });
  hidden.timers[0].fn();
  assert.deepStrictEqual(hidden.fetches, [], 'nothing fetched while the tab is hidden');
});

test('operations.js under desk v2: polls while Review > Operations (the .dv-rcopy copy) is on screen', () => {
  const v2 = load('operations.js', { hidden: false, panelShown: false, v2Copy: true });
  assert.ok(v2.fetches.length > 0, 'the copied panel needs fresh data');
});
