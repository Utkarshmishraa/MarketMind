// T-586 client half: the Desk re-reads at once on an Orchestrator 'change' event (desk-poll.js events,
// desk-poll.js changedUrls; T-3266: the old Desk poller, its coalescer and push-first cadence are gone). Fake timers and a fake EventSource; SIMULATED payloads only, never market evidence.
const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');
const dashboard = path.join(__dirname, '../web/lib/desk-logic');
const {createEvents, changedUrls, EVENTS_PATH} = require(path.join(dashboard, 'desk-poll.js'));

function clock() {
  let now = 0, seq = 0;
  const timers = new Map();
  return {
    setTimeout: (fn, ms) => { const id = ++seq; timers.set(id, {fn, at: now + Math.max(0, ms)}); return id; },
    clearTimeout: id => { timers.delete(id); },
    advance(ms) {
      const end = now + ms;
      for (;;) {
        const due = [...timers.entries()].filter(([, t]) => t.at <= end).sort((a, b) => a[1].at - b[1].at)[0];
        if (!due) break;
        now = due[1].at; timers.delete(due[0]); due[1].fn();
      }
      now = end;
    },
    pending: () => timers.size,
  };
}
function fakeEventSource() {
  const made = [];
  class FakeES {
    constructor(url) { this.url = url; this.readyState = 0; this.listeners = {}; this.closed = false; made.push(this); }
    addEventListener(type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); }
    close() { this.closed = true; this.readyState = 2; }
    emit(type, data) { for (const fn of this.listeners[type] || []) fn({type, data}); }
    openNow() { this.readyState = 1; if (this.onopen) this.onopen({type: 'open'}); }
    fail(giveUp) { this.readyState = giveUp ? 2 : 0; if (this.onerror) this.onerror({type: 'error'}); }
  }
  return {FakeES, made};
}
function fakeWindow() {
  const l = {};
  return {addEventListener: (n, fn) => { l[n] = fn; }, fire: n => l[n] && l[n]()};
}

test('changedUrls: the documented types name their reads by URL (desk and web forms); unknown or broken hints name nothing', () => {
  // T-1380: a raw hint never re-reads /monitor (the server rebuilds its snapshot once, then sends monitor_changed)
  const urls = ['/api/ideas/monitor?mode=live&view=desk', '/api/ideas/monitor?mode=live&view=alerts',
    '/api/ideas/list?mode=live&limit=400&notified_only=true', '/api/ideas/list/top?n=10', '/api/ideas/list/config',
    '/api/ideas/inbox?mode=live&limit=200', '/api/ideas/inbox?mode=replay&view=queue&limit=500', '/api/ideas/inbox/E1',
    '/api/ideas/alerts/history', '/api/ideas/alerts/acks?keys=a', '/api/trades/personal/positions?status=all',
    '/api/ideas/risk-day'];
  assert.deepEqual(changedUrls(JSON.stringify({type: 'new_idea', ids: ['I1'], seq: 4, epoch: 'aa', schema: 1}), urls),
    ['/api/ideas/list?mode=live&limit=400&notified_only=true', '/api/ideas/list/top?n=10']);
  assert.deepEqual(changedUrls({type: 'idea_state_changed'}, urls), changedUrls({type: 'new_idea'}, urls));
  assert.deepEqual(changedUrls({type: 'inbox_changed'}, urls), ['/api/ideas/inbox?mode=live&limit=200', '/api/ideas/inbox?mode=replay&view=queue&limit=500']);
  assert.deepEqual(changedUrls({type: 'alert_raised'}, urls), ['/api/ideas/alerts/history']);
  assert.deepEqual(changedUrls({type: 'alert_acked'}, urls), ['/api/ideas/alerts/acks?keys=a']);
  assert.deepEqual(changedUrls({type: 'position_changed'}, urls), ['/api/trades/personal/positions?status=all']);
  assert.deepEqual(changedUrls({type: 'monitor_changed', ids: ['live:all'], version: 'v2'}, urls),
    ['/api/ideas/monitor?mode=live&view=desk', '/api/ideas/monitor?mode=live&view=alerts']);
  for (const raw of [{type: 'decision_recorded'}, {type: 'quote_freshness_changed'}, {type: 'toString'}, '{not json', null]) {
    assert.deepEqual(changedUrls(raw, urls), []);
  }
});

test('events: ONE connection for every listener and facade; frames reach all; the last one out closes it', () => {
  const c = clock(), {FakeES, made} = fakeEventSource();
  const ev = createEvents({...c, EventSource: FakeES, window: fakeWindow()});
  assert.equal(made.length, 0, 'nothing opens before someone listens');
  const alarm = ev.facade(), got = [];
  alarm.addEventListener('decision', e => got.push(['alarm', e.data]));
  const off = ev.on('change', e => got.push(['desk', e.data]));
  ev.on('change', () => { throw new Error('a broken listener'); });
  assert.equal(made.length, 1);
  assert.equal(made[0].url, EVENTS_PATH);
  made[0].openNow();
  assert.equal(ev.state(), 'open');
  assert.equal(alarm.readyState, 1);
  const quiet = console.error; console.error = () => {};
  try { made[0].emit('change', '{"type":"new_idea"}'); made[0].emit('decision', '{"decision_id":"D1"}'); } finally { console.error = quiet; }
  assert.deepEqual(got, [['desk', '{"type":"new_idea"}'], ['alarm', '{"decision_id":"D1"}']]);
  assert.equal(made.length, 1, 'still one connection');
  off(); alarm.close();
  assert.equal(made.length, 1);
  assert.equal(ev.stats().listeners, 1, 'the throwing listener is still registered');
});

test('events: a stream the browser gave up on is retried 3 s, 6 s, ... later; pagehide closes, pageshow reopens', () => {
  const c = clock(), {FakeES, made} = fakeEventSource(), win = fakeWindow();
  const ev = createEvents({...c, EventSource: FakeES, window: win});
  const got = [];
  ev.on('change', e => got.push(e.data));
  made[0].fail(false);                         // CONNECTING again: the browser reconnects by itself
  c.advance(60000); assert.equal(made.length, 1);
  made[0].fail(true);                          // CLOSED (e.g. HTTP 404): our retry
  assert.equal(ev.state(), 'closed');
  c.advance(2999); assert.equal(made.length, 1);
  c.advance(1);    assert.equal(made.length, 2);
  made[1].fail(true);
  c.advance(5999); assert.equal(made.length, 2);
  c.advance(1);    assert.equal(made.length, 3);
  made[2].openNow(); made[2].emit('change', 'x');
  assert.deepEqual(got, ['x'], 'listeners move to the new connection');
  made[0].emit('change', 'old');               // a dead connection never delivers
  assert.deepEqual(got, ['x']);
  win.fire('pagehide');
  assert.equal(made[2].closed, true);
  assert.equal(ev.state(), 'closed');
  c.advance(120000); assert.equal(made.length, 3, 'no retry while the page is hidden away');
  win.fire('pageshow');
  assert.equal(made.length, 4);
  made[3].emit('change', 'y');
  assert.deepEqual(got, ['x', 'y']);
});
