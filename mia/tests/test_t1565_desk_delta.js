// T-1565 client half: the one conditional GET (desk-poll.js createReader) asks a list read for a delta against its last
// cursor and merges it; a delta against another cursor or one that cannot be merged is a full reload. SIMULATED rows only.
// Old code: no `since=` was ever sent and a delta answer would have replaced the list with its top-level fields.
const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');
const {createReader, mergeDelta} = require(path.join(__dirname, '../orchestrator/dashboard/desk-poll.js'));

const row = (id, status) => ({idea_id: id, status, symbol: `SIM-${id}`});
const response = (status, body, headers = {}) => ({ok: status >= 200 && status < 300, status,
  headers: {get: k => headers[k.toLowerCase()] ?? null}, json: async () => body});

test('mergeDelta: the kept rows, the changed rows and the new order rebuild the full body', () => {
  const previous = {as_of: 't1', count: 3, items: [row('a', 'ACTIVE'), row('b', 'ACTIVE'), row('c', 'WATCH')]};
  const full = {as_of: 't2', count: 3, items: [row('n', 'ACTIVE'), row('a', 'ACTIVE'), row('c', 'T1_HIT')]};
  const answer = {as_of: 't2', count: 3, delta: {base: 'k1', cursor: 'k2', id: 'idea_id', changed: [row('n', 'ACTIVE'), row('c', 'T1_HIT')],
    removed: ['b'], order: ['n', 'a', 'c']}};
  const merged = mergeDelta(previous, answer);
  assert.deepEqual(merged, full);
  assert.strictEqual(merged.items[1], previous.items[0], 'an unchanged row is the kept object (no re-render)');
  assert.throws(() => mergeDelta({items: []}, answer), /incomplete/);
});

test('the reader asks since=<cursor> after a cursor was named and merges the delta it gets', async () => {
  const sent = [];
  let step = 0;
  const fetch = async (url, init) => {
    sent.push({url, inm: init.headers['If-None-Match']});
    step += 1;
    if (step === 1) return response(200, {as_of: 't1', items: [row('a', 'ACTIVE'), row('b', 'ACTIVE')]}, {etag: '"ideas-k1"', 'x-delta-cursor': 'ideas-k1'});
    if (step === 2) return response(200, {as_of: 't2', delta: {base: 'ideas-k1', cursor: 'ideas-k2', id: 'idea_id', changed: [row('b', 'STOPPED')], removed: [], order: ['a', 'b']}},
      {etag: '"ideas-k2"', 'x-delta-cursor': 'ideas-k2'});
    return response(304, null, {etag: '"ideas-k2"'});
  };
  const r = createReader({fetch});
  const url = '/api/orchestrator/ideas?mode=live&limit=400';
  const first = await r.getJson(url);
  const second = await r.getJson(url);
  assert.equal(sent[0].url, url);
  assert.equal(sent[1].url, `${url}&since=ideas-k1`);
  assert.equal(sent[1].inm, '"ideas-k1"');
  assert.deepEqual(second, {as_of: 't2', items: [row('a', 'ACTIVE'), row('b', 'STOPPED')]});
  assert.strictEqual(second.items[0], first.items[0]);
  const third = await r.getJson(url);
  assert.equal(sent[2].url, `${url}&since=ideas-k2`);
  assert.strictEqual(third, second, 'a 304 is the merged body again');
});

test('a delta against another cursor or a broken one is a full reload without since', async () => {
  for (const bad of [{base: 'other', cursor: 'k9', id: 'idea_id', changed: [], removed: [], order: []},
    {base: 'k1', cursor: 'k9', id: 'idea_id', changed: [], removed: [], order: ['ghost']}]) {
    const sent = [];
    let step = 0;
    const fetch = async url => {
      sent.push(url); step += 1;
      if (step === 1) return response(200, {items: [row('a', 'ACTIVE')]}, {etag: '"k1"', 'x-delta-cursor': 'k1'});
      if (step === 2) return response(200, {as_of: 'x', delta: bad}, {etag: '"k9"', 'x-delta-cursor': 'k9'});
      return response(200, {items: [row('a', 'STOPPED')]}, {etag: '"k3"', 'x-delta-cursor': 'k3'});
    };
    const r = createReader({fetch});
    await r.getJson('/api/orchestrator/inbox?mode=live');
    const body = await r.getJson('/api/orchestrator/inbox?mode=live');
    assert.deepEqual(sent, ['/api/orchestrator/inbox?mode=live', '/api/orchestrator/inbox?mode=live&since=k1', '/api/orchestrator/inbox?mode=live']);
    assert.deepEqual(body, {items: [row('a', 'STOPPED')]});
  }
});

test('a read without a cursor header never sends since (old servers, every other read)', async () => {
  const sent = [];
  const r = createReader({fetch: async url => { sent.push(url); return response(200, {items: []}, {etag: 'W/"x"'}); }});
  await r.getJson('/api/orchestrator/risk-day');
  await r.getJson('/api/orchestrator/risk-day');
  assert.deepEqual(sent, ['/api/orchestrator/risk-day', '/api/orchestrator/risk-day']);
});

test('a failed read names the status and keeps the body detail', async () => {
  const r = createReader({fetch: async () => response(503, {detail: 'Session outcomes unavailable; check Operations.'})});
  await assert.rejects(r.getJson('/api/orchestrator/session-outcomes'), e => e.message === 'HTTP 503' && e.status === 503
    && e.detail === 'Session outcomes unavailable; check Operations.');
});
