// T-1515: the smoke's page timing without a browser (a fake page and clock). Old smoke: Playwright 'networkidle', which
// never fires while a page keeps an event stream open, so the Desk and Charts always read "15 s, network still busy".
const assert = require('node:assert/strict');
const test = require('node:test');
const {EventEmitter} = require('node:events');
const {hasDataShown, isStream, trackQuiet} = require('./page-timing.cjs');

const req = (url, type = 'fetch') => ({url: () => url, resourceType: () => type});

function fakeClock() {
  let t = 0;
  const timers = [];
  return {
    now: () => t,
    setTimer: (fn, ms) => { timers.push({at: t + ms, fn}); },
    run(until) {
      while (t <= until) {
        timers.sort((a, b) => a.at - b.at);
        const next = timers.shift();
        if (!next) return;
        t = Math.max(t, next.at);
        next.fn();
      }
    },
    at: ms => { t = ms; },
  };
}

test('the decisions event stream, the price stream and EventSource requests are streams; data reads are not', () => {
  assert.equal(isStream(req('http://x/api/orchestrator/events')), true);
  assert.equal(isStream(req('http://x/api/zerodha/prices/stream?symbols=A')), true);
  assert.equal(isStream(req('http://x/anything', 'eventsource')), true);
  // T-2110: the browser's front-door paths, the one rule shared with the in-app beacon (mia/web/lib/stream-paths.cjs)
  assert.equal(isStream(req('http://x/mia-backend/server/zerodha/prices/stream?symbols=NSE%3ANIFTY')), true);
  assert.equal(isStream(req('http://x/mia-backend/orchestrator/api/orchestrator/events')), true);
  assert.equal(isStream(req('http://x/api/market-insight/stream-health')), false);
  assert.equal(isStream(req('http://x/api/orchestrator/monitor?view=desk')), false);
  assert.equal(isStream(req('http://x/mia-backend/orchestrator/api/operations/events')), false);   // a POST beacon, it ends
  assert.equal(isStream(req('http://x/api/shell/stream')), false);   // a plain GET of the WebSocket's health
});

test('a page with an open event stream settles when its data reads are done (old: never, 15 s cap)', async () => {
  const page = new EventEmitter();
  const clock = fakeClock();
  const timing = trackQuiet(page, {now: clock.now, setTimer: clock.setTimer});
  const stream = req('http://x/api/orchestrator/events', 'eventsource');
  const monitor = req('http://x/api/orchestrator/monitor?view=desk');
  const inbox = req('http://x/api/orchestrator/inbox?limit=200');
  page.emit('request', stream);
  page.emit('request', monitor);
  page.emit('request', inbox);
  const done = timing.wait();
  clock.at(800); page.emit('requestfinished', monitor);
  clock.at(2900); page.emit('requestfinished', inbox);
  clock.run(20000);
  const r = await done;
  assert.equal(r.timedOut, false);
  assert.equal(r.settledMs, 2900);
  assert.deepEqual(r.streams, ['http://x/api/orchestrator/events']);
});

test('a read that never answers is named at the cap', async () => {
  const page = new EventEmitter();
  const clock = fakeClock();
  const timing = trackQuiet(page, {now: clock.now, setTimer: clock.setTimer, capMs: 15000});
  page.emit('request', req('http://x/mia-backend/server/news'));
  const done = timing.wait();
  clock.run(20000);
  const r = await done;
  assert.equal(r.timedOut, true);
  assert.equal(r.settledMs, 15000);
  assert.deepEqual(r.busy, ['http://x/mia-backend/server/news']);
});

test('a failed read ends like a finished one', async () => {
  const page = new EventEmitter();
  const clock = fakeClock();
  const timing = trackQuiet(page, {now: clock.now, setTimer: clock.setTimer});
  const r1 = req('http://x/api/a');
  page.emit('request', r1);
  const done = timing.wait();
  clock.at(300); page.emit('requestfailed', r1);
  clock.run(5000);
  assert.equal((await done).settledMs, 300);
});

test('first content is a fresh card with data, a Desk row or the chart; a loading or stale card is not', () => {
  const doc = ({oldRows = false, reactRows = false, chart = false, cards = []}) => ({
    querySelector: sel => ((oldRows && sel.includes('.dv-row')) || (chart && sel.includes('canvas'))
      || (reactRows && sel.includes('[data-testid="react-desk"] [data-testid="desk-row"]')) ? {} : null),
    querySelectorAll: () => cards.map(([state, text]) => ({innerText: text, state})).filter(c => c.state === 'ok'),
  });
  const words = 'NIFTY 50 25,310.40 +0.42 % · advance / decline 31 / 19 · as of 11:41';
  assert.equal(hasDataShown(doc({cards: [['ok', 'Market overview · Loading the indices from Kite…']]})), false);
  assert.equal(hasDataShown(doc({cards: [['stale', words]]})), false);
  assert.equal(hasDataShown(doc({cards: [['ok', 'Market']]})), false);   // the title alone
  assert.equal(hasDataShown(doc({cards: [['ok', words]]})), true);
  assert.equal(hasDataShown(doc({oldRows: true})), false);   // T-1758: the framed old Desk's rows no longer count
  assert.equal(hasDataShown(doc({reactRows: true})), true);   // T-1645: the React Desk (the default /orchestrator) has no frame
  assert.equal(hasDataShown(doc({chart: true})), true);
});
