// T-389.1 shared desk poller: fake timers, a fake document and a fake fetch (SIMULATED payloads, never market evidence).
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const dashboard = path.join(__dirname, '../orchestrator/dashboard');
const {create} = require(path.join(dashboard, 'desk-poll.js'));

const flush = async () => { for (let i = 0; i < 20; i++) await Promise.resolve(); };
function harness({fail = () => false, hold = false} = {}) {
  let now = 0, seq = 0;
  const timers = new Map();
  const listeners = {};
  const document = {hidden: false, addEventListener: (name, fn) => { listeners[name] = fn; }};
  const calls = [];
  const pending = [];
  const fetch = url => {
    calls.push(url);
    const n = calls.length;
    const answer = () => (fail(n) ? {ok: false, status: 503, json: async () => ({})} : {ok: true, status: 200, json: async () => ({n, url})});
    if (!hold) return Promise.resolve(answer());
    return new Promise(resolve => pending.push(() => resolve(answer())));
  };
  const env = {
    document, fetch,
    setTimeout: (fn, ms) => { const id = ++seq; timers.set(id, {fn, at: now + Math.max(0, ms)}); return id; },
    clearTimeout: id => { timers.delete(id); },
  };
  async function advance(ms) {
    const end = now + ms;
    for (;;) {
      await flush();
      const due = [...timers.entries()].filter(([, t]) => t.at <= end).sort((a, b) => a[1].at - b[1].at)[0];
      if (!due) break;
      now = due[1].at; timers.delete(due[0]); due[1].fn();
    }
    now = end; await flush();
  }
  const setHidden = async h => { document.hidden = h; listeners.visibilitychange && listeners.visibilitychange(); await flush(); };
  const release = async () => { while (pending.length) pending.shift()(); await flush(); };
  return {poll: create(env), calls, timers, advance, setHidden, release, document};
}

test('three subscribers to one URL share one request and one timer', async () => {
  const h = harness();
  const got = [[], [], []];
  got.forEach((list, i) => h.poll.subscribe('/api/orchestrator/monitor?mode=live', 15000, d => list.push(d.n)));
  await h.advance(0);
  assert.equal(h.calls.length, 1);
  assert.equal(h.timers.size, 1);
  assert.deepEqual(got.map(l => l.length), [1, 1, 1]);   // the first load, or the cached payload for later joiners
  await h.advance(60000);
  assert.equal(h.calls.length, 5);                       // 1 + 4 periods in a minute: 4 per minute, not 12
  assert.equal(h.timers.size, 1);
  assert.deepEqual(got.map(l => l.at(-1)), [5, 5, 5]);
});

test('no overlapping requests: refreshNow during a load runs ONE follow-up after it', async () => {
  const h = harness({hold: true});
  h.poll.subscribe('/a', 15000, () => {});
  await h.advance(0);
  assert.equal(h.calls.length, 1);
  const p1 = h.poll.refreshNow('/a'), p2 = h.poll.refreshNow('/a');
  await h.advance(0);
  assert.equal(h.calls.length, 1);                       // still one in flight
  await h.release();
  assert.equal(h.calls.length, 2);                       // exactly one follow-up
  await h.release();
  await Promise.all([p1, p2]);
  assert.equal(h.calls.length, 2);
  assert.equal(h.timers.size, 1);
});

test('polling stops while hidden and resumes with exactly one refresh', async () => {
  const h = harness();
  h.poll.subscribe('/acks', 15000, () => {});
  await h.advance(0);
  assert.equal(h.calls.length, 1);
  await h.setHidden(true);
  assert.equal(h.timers.size, 0);
  await h.advance(5 * 60000);
  assert.equal(h.calls.length, 1);                       // zero requests while hidden
  assert.equal(h.poll.stats()['/acks'].paused, true);
  await h.setHidden(false);
  assert.equal(h.calls.length, 2);                       // one immediate refresh on return
  await h.advance(14999);
  assert.equal(h.calls.length, 2);
  await h.advance(1);
  assert.equal(h.calls.length, 3);                       // then the normal period
});

test('a timer that fires while hidden does not load; a source subscribed while hidden waits for the return', async () => {
  const h = harness();
  h.document.hidden = true;
  h.poll.subscribe('/mode', 30000, () => {});
  await h.advance(60000);
  assert.equal(h.calls.length, 0);
  await h.setHidden(false);
  assert.equal(h.calls.length, 1);
});

test('whileHidden keeps a source polling in a hidden tab (alerts-fx CRITICAL alerts)', async () => {
  const h = harness();
  h.poll.subscribe('/monitor', 15000, () => {}, null, {whileHidden: true});
  await h.advance(0);
  await h.setHidden(true);
  await h.advance(30000);
  assert.equal(h.calls.length, 3);
  await h.setHidden(false);
  assert.equal(h.calls.length, 3);                       // it was never paused: no extra refresh
});

test('errors back off (x2, x4, ... capped at 5 min) and the first success resets the period', async () => {
  let failing = true;
  const h = harness({fail: () => failing});
  const errors = [];
  h.poll.subscribe('/engine', 30000, () => {}, e => errors.push(e.message));
  await h.advance(0);
  assert.equal(h.calls.length, 1);
  assert.deepEqual(errors, ['HTTP 503']);
  await h.advance(59999); assert.equal(h.calls.length, 1);
  await h.advance(1);     assert.equal(h.calls.length, 2);   // 60 s after the first error
  await h.advance(120000); assert.equal(h.calls.length, 3);  // 120 s
  await h.advance(240000); assert.equal(h.calls.length, 4);  // 240 s
  await h.advance(300000); assert.equal(h.calls.length, 5);  // capped at 300 s (not 480 s)
  failing = false;
  await h.advance(300000); assert.equal(h.calls.length, 6);  // success
  await h.advance(30000);  assert.equal(h.calls.length, 7);  // back to the normal 30 s
  assert.equal(errors.length, 5);
});

test('unsubscribe stops the timer; the last subscriber out stops all requests', async () => {
  const h = harness();
  const a = h.poll.subscribe('/hist', 60000, () => {});
  const b = h.poll.subscribe('/hist', 60000, () => {});
  await h.advance(0);
  a();
  assert.equal(h.timers.size, 1);                        // b still polls
  b(); b();                                              // twice is harmless
  assert.equal(h.timers.size, 0);
  await h.advance(10 * 60000);
  assert.equal(h.calls.length, 1);
  assert.equal(await h.poll.refreshNow('/hist'), undefined);   // no subscriber: no request
  assert.equal(h.calls.length, 1);
});

test('custom loader, delayMs, shortest period wins, and a throwing subscriber does not stop the others', async () => {
  const h = harness();
  let loads = 0;
  const seen = [];
  const quiet = console.error; console.error = () => {};
  try {
    h.poll.subscribe('/history', 60000, () => { throw new Error('SIMULATED subscriber bug'); }, null, {load: async () => ({loads: ++loads}), delayMs: 1500});
    h.poll.subscribe('/history', 20000, d => seen.push(d.loads), null, {delayMs: 1500});   // T-966: a joiner WITHOUT a delay would start it now
    await h.advance(1499); assert.equal(loads, 0);
    await h.advance(1);    assert.equal(loads, 1);
    await h.advance(20000); assert.equal(loads, 2);      // the 20 s subscriber sets the period
    assert.deepEqual(seen, [1, 2]);
    assert.equal(h.calls.length, 0);                     // the custom loader replaced fetch
  } finally { console.error = quiet; }
});

test('T-966: a subscriber without a delay that joins a source waiting for its delayed first load starts it at once', async () => {
  // live 17 Oct: alerts-fx.js (inserted by trade-alarm.js, so it can run before desk-v2.js) subscribes the desk's /monitor
  // with delayMs 1500; the desk joining it then waited those 1.5 s for its rows
  const h = harness();
  const fx = [], desk = [];
  h.poll.subscribe('/monitor', 15000, d => fx.push(d.n), null, {delayMs: 1500});
  await h.advance(300);
  assert.equal(h.calls.length, 0);
  h.poll.subscribe('/monitor', 15000, d => desk.push(d.n));
  await h.advance(0);
  assert.equal(h.calls.length, 1, 'the desk join loads at once');
  assert.deepEqual([fx, desk], [[1], [1]], 'both subscribers get that one answer');
  await h.advance(1500);
  assert.equal(h.calls.length, 1, 'the delayed timer did not fire a second request');
  await h.advance(15000);
  assert.equal(h.calls.length, 2, 'the period is unchanged');
  // a second delayed subscriber never starts it early, and a failing source keeps its backoff when someone joins
  const g = harness({fail: () => true});
  g.poll.subscribe('/b', 15000, () => {}, null, {delayMs: 1500});
  g.poll.subscribe('/b', 15000, () => {}, null, {delayMs: 500});
  await g.advance(1499); assert.equal(g.calls.length, 0);
  await g.advance(1); assert.equal(g.calls.length, 1);
  g.poll.subscribe('/b', 15000, () => {});
  await g.advance(0); assert.equal(g.calls.length, 1, 'error backoff kept');
});

test('wiring: index.html loads desk-poll.js before the pollers; the consumers subscribe instead of their own timers', () => {
  const html = fs.readFileSync(path.join(dashboard, 'index.html'), 'utf8');
  const at = name => html.indexOf(`<script src="/${name}"></script>`);
  assert.ok(at('desk-poll.js') > 0);
  for (const name of ['trade-alarm.js', 'option-alerts.js', 'alert-acks.js']) assert.ok(at('desk-poll.js') < at(name), name);
  const fx = fs.readFileSync(path.join(dashboard, 'alerts-fx.js'), 'utf8');
  assert.match(fx, /DESK_POLL\.subscribe\(MONITOR_URL, MONITOR_MS,[\s\S]*whileHidden: true/);
  for (const name of ['alert-acks.js']) {   // 21 Oct: option-alerts.js / engine-strip.js polled only for the old layout
    const src = fs.readFileSync(path.join(dashboard, name), 'utf8');
    assert.match(src, /DESK_POLL\.subscribe\(/, name);
    assert.doesNotMatch(src, /whileHidden/, name);       // these pause while the tab is hidden
    // T-586 follow-up: no second poll loop or GET of its own (in the web shell's frame every read is the browser's one)
    assert.doesNotMatch(src, /setInterval\((refresh|loadMode|loadHistory|loadCap)|fetch\([^)]*cache: 'no-store'/, name);
  }
  for (const name of ['desk-review.js', 'desk-v2.js']) {   // T-1607: release readiness is desk-review.js releaseView on the shared poller
    assert.doesNotMatch(fs.readFileSync(path.join(dashboard, name), 'utf8'), /await fetch\([^)]*(\/release|\/inbox\/)/, name);
  }
  const routes = fs.readFileSync(path.join(__dirname, '../web/lib/front-door-routes.json'), 'utf8');
  assert.match(routes, /"desk-poll\.js"/);
  const src = fs.readFileSync(path.join(dashboard, 'desk-poll.js'), 'utf8');
  assert.doesNotMatch(src, /method:\s*['"](POST|PUT|DELETE)|place_order|modify_order|cancel_order|innerHTML|localStorage/);
});
