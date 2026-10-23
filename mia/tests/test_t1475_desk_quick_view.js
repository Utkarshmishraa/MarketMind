// T-1475: the Desk opens the app shell's ONE Contract quick view through a postMessage (it draws no drawer of its own).
// desk-quick-view.js with a fake parent / frame window pair (SIMULATED rows, never market evidence). Fails on the old Desk:
// there was no desk-quick-view.js, so nothing was posted to the shell and focus had nothing to come back to.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const dashboard = path.join(__dirname, '../orchestrator/dashboard');
const {create, contractOf, OPEN, CLOSED} = require(path.join(dashboard, 'desk-quick-view.js'));

const ORIGIN = 'http://127.0.0.1:3000';
function frames({framed = true} = {}) {
  const posted = [];
  const listeners = [];
  const parent = {postMessage: (data, origin) => posted.push({data, origin})};
  const focused = [];
  const win = {location: {origin: ORIGIN}, document: {querySelector: () => null}, addEventListener: (type, fn) => { if (type === 'message') listeners.push(fn); }};
  win.parent = framed ? parent : win;
  const deliver = ev => listeners.forEach(fn => fn(ev));
  const node = name => ({name, isConnected: true, focus() { focused.push(name); }});
  return {win, parent, posted, deliver, focused, node};
}
const ROW = {key: 'pos:p3', kind: 'position', symbol: 'NIFTY26O2725000CE', exchange: 'NFO', positionId: 'p3', ideaId: 'I9', segment: 'FNO',
  src: {display_name: 'NIFTY 27th w OCT 25000 CE (SIMULATED)', underlying: 'NIFTY'}};

test('contractOf: only plain contract fields of a Desk row cross to the shell', () => {
  assert.deepEqual(contractOf(ROW), {symbol: 'NIFTY26O2725000CE', exchange: 'NFO', positionId: 'p3', ideaId: 'I9',
    label: 'NIFTY 27th w OCT 25000 CE (SIMULATED)', underlying: 'NIFTY', kind: 'OPTION'});
  assert.equal(contractOf({key: 'x', symbol: null}), null);
  assert.equal(contractOf({symbol: 'RELIANCE', segment: 'STOCK', src: {}}).kind, 'EQUITY');
});

test('request posts {mm: desk-quick-view, v: 1, contract} to the same-origin parent', () => {
  const f = frames();
  const qv = create({win: f.win});
  assert.equal(qv.framed(), true);
  assert.equal(qv.request(ROW, f.node('quick-view-button')), true);
  assert.equal(f.posted.length, 1);
  assert.deepEqual(f.posted[0], {data: {mm: OPEN, v: 1, contract: contractOf(ROW)}, origin: ORIGIN});
});

test('shell-quick-view-closed from the parent puts focus back on the button; other senders are ignored', () => {
  const f = frames();
  const qv = create({win: f.win});
  qv.request(ROW, f.node('quick-view-button'));
  f.deliver({source: {}, origin: ORIGIN, data: {mm: CLOSED, v: 1}});                     // not the parent
  f.deliver({source: f.parent, origin: 'http://evil.example', data: {mm: CLOSED, v: 1}});  // another origin
  f.deliver({source: f.parent, origin: ORIGIN, data: {mm: CLOSED, v: 2}});                 // unknown version
  assert.deepEqual(f.focused, []);
  f.deliver({source: f.parent, origin: ORIGIN, data: {mm: CLOSED, v: 1}});
  assert.deepEqual(f.focused, ['quick-view-button']);
  assert.equal(qv.opener, null);
  f.deliver({source: f.parent, origin: ORIGIN, data: {mm: CLOSED, v: 1}});                 // nothing pending: no second focus
  assert.deepEqual(f.focused, ['quick-view-button']);
});

test('a redrawn case card: focus goes to its new Quick view button', () => {
  const f = frames();
  const fresh = f.node('new-button');
  f.win.document.querySelector = sel => (sel === '[data-quick-view="desk"]' ? fresh : null);
  const qv = create({win: f.win});
  qv.request(ROW, {...f.node('old-button'), isConnected: false});
  f.deliver({source: f.parent, origin: ORIGIN, data: {mm: CLOSED, v: 1}});
  assert.deepEqual(f.focused, ['new-button']);
});

test('outside the shell (the Desk opened on its own) nothing is posted and no button is drawn', () => {
  const f = frames({framed: false});
  const qv = create({win: f.win});
  assert.equal(qv.framed(), false);
  assert.equal(qv.request(ROW, f.node('b')), false);
  assert.equal(f.posted.length, 0);
});

test('the Desk loads the module, draws the button only when framed, and the Orchestrator serves the file', () => {
  const html = fs.readFileSync(path.join(dashboard, 'index.html'), 'utf8');
  assert.ok(html.indexOf('/desk-quick-view.js') > 0 && html.indexOf('/desk-quick-view.js') < html.indexOf('/desk-v2.js'), 'loaded before desk-v2.js');
  const v2 = fs.readFileSync(path.join(dashboard, 'desk-v2.js'), 'utf8');
  assert.match(v2, /QV && QV\.framed\(\) && QV\.contractOf\(row\)/);
  assert.match(v2, /QV\.request\(row, ev\.currentTarget\)/);
  const api = fs.readFileSync(path.join(__dirname, '../orchestrator/api.py'), 'utf8');
  assert.match(api, /'desk-quick-view'\}/);
  const routes = require(path.join(__dirname, '../web/lib/orchestrator-routes.cjs'));
  assert.ok(routes.ROOT_FILES.includes('desk-quick-view.js'));
});
