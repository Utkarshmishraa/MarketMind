// T-586 client half: the Desk re-reads at once on an Orchestrator 'change' event (desk-poll.js events + coalescer,
// desk-poll.js changedUrls, push-first cadence, the frame bridge). Fake timers and a fake EventSource; SIMULATED payloads only, never market evidence.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const dashboard = path.join(__dirname, '../orchestrator/dashboard');
const {create, createEvents, createBridge, coalescer, changedUrls, EVENTS_PATH, PUSH_SAFETY_MS} = require(path.join(dashboard, 'desk-poll.js'));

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

test('coalescer: a burst of change hints gives ONE re-read per source, 250 ms after the first hint', () => {
  const c = clock(), runs = [];
  const q = coalescer(keys => runs.push([...keys].sort()), 250, c);
  q.add(['monitor', 'ideas']); c.advance(100);
  q.add(['monitor']); q.add(['monitor', 'history']); q.add([]); q.add(null);
  c.advance(149); assert.deepEqual(runs, []);
  c.advance(1);   assert.deepEqual(runs, [['history', 'ideas', 'monitor']]);
  // a fixed window: a steady stream still re-reads every 250 ms instead of never
  for (let i = 0; i < 10; i += 1) { q.add(['monitor']); c.advance(50); }
  assert.equal(runs.length, 3);
  q.add(['monitor']); q.cancel(); c.advance(1000);
  assert.equal(runs.length, 3, 'cancel drops a pending re-read (resync re-reads everything)');
  assert.equal(c.pending(), 0);
});

test('changedUrls: the documented types name their reads by URL (desk and web forms); unknown or broken hints name nothing', () => {
  // T-1380: a raw hint never re-reads /monitor (the server rebuilds its snapshot once, then sends monitor_changed)
  const urls = ['/api/orchestrator/monitor?mode=live&view=desk', '/mia-backend/orchestrator/api/orchestrator/monitor?mode=live&view=alerts',
    '/api/orchestrator/ideas?mode=live&limit=400&notified_only=true', '/api/orchestrator/ideas/top?n=10', '/api/orchestrator/ideas/config',
    '/api/orchestrator/inbox?mode=live&limit=200', '/api/orchestrator/inbox?mode=replay&view=queue&limit=500', '/api/orchestrator/inbox/E1',
    '/api/orchestrator/alerts/history', '/api/orchestrator/alerts/acks?keys=a', '/mia-backend/tracker/api/tracker/personal/positions?status=all',
    '/api/orchestrator/risk-day'];
  assert.deepEqual(changedUrls(JSON.stringify({type: 'new_idea', ids: ['I1'], seq: 4, epoch: 'aa', schema: 1}), urls),
    ['/api/orchestrator/ideas?mode=live&limit=400&notified_only=true', '/api/orchestrator/ideas/top?n=10']);
  assert.deepEqual(changedUrls({type: 'idea_state_changed'}, urls), changedUrls({type: 'new_idea'}, urls));
  assert.deepEqual(changedUrls({type: 'inbox_changed'}, urls), ['/api/orchestrator/inbox?mode=live&limit=200', '/api/orchestrator/inbox?mode=replay&view=queue&limit=500']);
  assert.deepEqual(changedUrls({type: 'alert_raised'}, urls), ['/api/orchestrator/alerts/history']);
  assert.deepEqual(changedUrls({type: 'alert_acked'}, urls), ['/api/orchestrator/alerts/acks?keys=a']);
  assert.deepEqual(changedUrls({type: 'position_changed'}, urls), ['/mia-backend/tracker/api/tracker/personal/positions?status=all']);
  assert.deepEqual(changedUrls({type: 'monitor_changed', ids: ['live:all'], version: 'v2'}, urls),
    ['/api/orchestrator/monitor?mode=live&view=desk', '/mia-backend/orchestrator/api/orchestrator/monitor?mode=live&view=alerts']);
  for (const raw of [{type: 'decision_recorded'}, {type: 'quote_freshness_changed'}, {type: 'toString'}, '{not json', null]) {
    assert.deepEqual(changedUrls(raw, urls), []);
  }
});

test('push first: while the stream is open an event-covered source polls at the safety interval, the rest keep theirs', async () => {
  const c = clock(), calls = [];
  const p = create({...c, document: {hidden: false, addEventListener() {}}, fetch: async url => { calls.push(url); return {ok: true, status: 200, json: async () => ({})}; }});
  const flush = async () => { for (let i = 0; i < 20; i++) await Promise.resolve(); };
  p.subscribe('/api/orchestrator/monitor?mode=live&view=desk', 15000, () => {});
  p.subscribe('/api/orchestrator/risk-day', 30000, () => {});
  await flush();
  p.setPushHealthy(true);
  calls.length = 0;
  for (let i = 0; i < 24; i += 1) { c.advance(5000); await flush(); }   // two minutes
  assert.equal(calls.filter(u => u.includes('/monitor')).length, 1, 'monitor: once per PUSH_SAFETY_MS (was 8 at 15 s)');
  assert.equal(calls.filter(u => u.includes('/risk-day')).length, 4, 'not event-covered: its own 30 s');
  assert.equal(p.stats()['/api/orchestrator/monitor?mode=live&view=desk'].intervalMs, PUSH_SAFETY_MS);
  p.setPushHealthy(false);                                             // the stream went away: back to 15 s
  calls.length = 0;
  for (let i = 0; i < 12; i += 1) { c.advance(5000); await flush(); }
  assert.equal(calls.filter(u => u.includes('/monitor')).length, 4);
});

test('hidden tab: no poll at all while the stream is open, even for whileHidden; an event still re-reads it', async () => {
  const c = clock(), calls = [];
  const document = {hidden: false, addEventListener(n, fn) { this.l = fn; }};
  const p = create({...c, document, fetch: async url => { calls.push(url); return {ok: true, status: 200, json: async () => ({})}; }});
  const flush = async () => { for (let i = 0; i < 20; i++) await Promise.resolve(); };
  const MON = '/api/orchestrator/monitor?mode=live&view=desk';
  p.subscribe(MON, 15000, () => {}, null, {whileHidden: true});
  p.subscribe('/api/orchestrator/picks', 10000, () => {});
  await flush();
  p.setPushHealthy(true);
  document.hidden = true; document.l();
  calls.length = 0;
  for (let i = 0; i < 60; i += 1) { c.advance(5000); await flush(); }  // five minutes hidden
  assert.deepEqual(calls, [], 'a hidden tab makes no request while push works');
  await p.refreshNow(MON, {unlessPaused: true}); await p.refreshNow('/api/orchestrator/picks', {unlessPaused: true}); await flush();
  assert.deepEqual(calls, [MON], 'the CRITICAL source is woken by its event; the others wait for the tab to come back');
  calls.length = 0;
  p.setPushHealthy(false);                                             // stream lost while hidden: the safety source polls again
  await flush();
  for (let i = 0; i < 6; i += 1) { c.advance(5000); await flush(); }
  assert.ok(calls.length >= 2 && calls.every(u => u === MON), calls.join(','));
});

test('the frame bridge: reads go to the shell with the source period as their age limit; the relayed stream opens the Desk', async () => {
  const c = clock(), posted = [], win = {l: null, addEventListener(n, fn) { if (n === 'message') this.l = fn; }};
  const parent = {postMessage: (m, o) => posted.push([m, o])};
  const b = createBridge({...c, window: win, parent, origin: 'http://app.test'});
  const answer = b.read('/api/orchestrator/picks', {maxAgeMs: 10000});
  assert.deepEqual(posted[0], [{mm: 'hub-read', v: 1, rid: 1, url: '/api/orchestrator/picks', maxAgeMs: 10000}, 'http://app.test']);
  win.l({source: {}, origin: 'http://app.test', data: {mm: 'hub-answer', rid: 1, ok: true, data: {forged: true}}});   // not the parent: ignored
  win.l({source: parent, origin: 'http://app.test', data: {mm: 'hub-answer', rid: 1, ok: true, data: {n: 1}}});
  assert.deepEqual(await answer, {n: 1});
  const failed = b.read('/api/orchestrator/picks', {});
  win.l({source: parent, origin: 'http://app.test', data: {mm: 'hub-answer', rid: 2, ok: false, message: 'HTTP 503', status: 503}});
  await assert.rejects(failed, e => e.message === 'HTTP 503' && e.status === 503);
  const health = [];
  const ev = createEvents({...c, EventSource: b.RelayedEventSource, window: fakeWindow(), onHealth: h => health.push(h)});
  const got = [];
  ev.on('change', e => got.push(e.data));
  assert.equal(posted.at(-1)[0].mm, 'hub-stream?', 'the frame asks for the stream state');
  win.l({source: parent, origin: 'http://app.test', data: {mm: 'hub-stream', open: true}});
  assert.equal(ev.state(), 'open');
  win.l({source: parent, origin: 'http://app.test', data: {mm: 'hub-event', type: 'change', data: '{"type":"new_idea"}', lastEventId: 'a-1'}});
  assert.deepEqual(got, ['{"type":"new_idea"}']);
  assert.deepEqual(health, [true]);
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

test('poller: refreshNow(url, {unlessPaused}) skips a hidden-paused source; refreshAll loads every live source once', async () => {
  const c = clock(), calls = [];
  const document = {hidden: false, addEventListener() {}};
  const p = create({...c, document, fetch: async url => { calls.push(url); return {ok: true, json: async () => ({url})}; }});
  const flush = async () => { for (let i = 0; i < 20; i++) await Promise.resolve(); };
  p.subscribe('/a', 15000, () => {});
  p.subscribe('/b', 60000, () => {});
  p.subscribe('/c', 15000, () => {}, null, {whileHidden: true});
  await flush(); assert.deepEqual(calls.sort(), ['/a', '/b', '/c']);
  calls.length = 0;
  await p.refreshAll(); await flush();
  assert.deepEqual(calls.sort(), ['/a', '/b', '/c']);
  document.hidden = true; calls.length = 0;
  c.advance(15000); await flush();               // /a pauses, /c (whileHidden) keeps polling
  calls.length = 0;
  await p.refreshNow('/a', {unlessPaused: true}); await p.refreshNow('/c', {unlessPaused: true}); await flush();
  assert.deepEqual(calls, ['/c']);
  calls.length = 0;
  await p.refreshAll(); await flush();
  assert.deepEqual(calls, ['/c']);
});

test('wiring: the desk listens on the shared stream, re-reads through the polls and opens no EventSource of its own', () => {
  const v2 = fs.readFileSync(path.join(dashboard, 'desk-v2.js'), 'utf8');
  assert.match(v2, /POLL\.events\.on\('change'/);
  assert.match(v2, /POLL\.events\.on\('resync'[\s\S]{0,120}POLL\.refreshAll\(\)/);
  assert.match(v2, /POLL\.coalescer\(/);
  assert.match(v2, /POLL\.changedUrls\(/);
  assert.match(v2, /POLL\.refreshNow\(url, \{unlessPaused: true\}\)/);
  assert.doesNotMatch(v2, /new EventSource/);
  const html = fs.readFileSync(path.join(dashboard, 'index.html'), 'utf8');
  const at = name => html.indexOf(`<script src="/${name}"></script>`);
  assert.ok(at('desk-poll.js') > 0 && at('desk-poll.js') < at('trade-alarm.js'), 'the shared stream is installed before trade-alarm.js opens it');
  const src = fs.readFileSync(path.join(dashboard, 'desk-poll.js'), 'utf8');
  assert.doesNotMatch(src, /method:\s*['"](POST|PUT|DELETE)|place_order|modify_order|cancel_order|innerHTML|localStorage/);
});
