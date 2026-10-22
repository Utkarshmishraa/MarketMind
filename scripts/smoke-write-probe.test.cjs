// T-1275: the smoke's write probe, without the live stack (a fake fetch). Fails on the old smoke: it had no write.
const assert = require('node:assert/strict');
const test = require('node:test');
const {PROBE_PATH, PROBE_BODY, classifyWriteProbe, writeProbe} = require('./smoke-write-probe.cjs');

const reply = (status, json) => async () => ({status, text: async () => (json === undefined ? '' : JSON.stringify(json))});

test('422 with a validation list is the only pass: decisions got the write with the token and wrote nothing', async () => {
  const r = await writeProbe('http://127.0.0.1:3300', reply(422, {detail: [{type: 'model_attributes_type', loc: ['body']}]}));
  assert.equal(r.ok, true);
  assert.equal(r.status, 422);
});

test('the T-1273 defect (the proxy answering its own 404 Not found) fails the smoke', async () => {
  const r = await writeProbe('http://127.0.0.1:3300', reply(404, {detail: 'Not found'}));
  assert.equal(r.ok, false);
  assert.match(r.reason, /T-1273/);
});

test('missing token, guard refusal, backend down, accepted write and transport errors all fail', async () => {
  for (const [status, json, words] of [[401, {detail: 'service token required'}, /service token/], [403, {detail: 'Refused: foreign origin'}, /guard/],
    [502, {detail: 'The MarketMind service is unavailable.'}, /could not reach/], [200, {ok: true}, /ACCEPTED/],
    [422, {detail: 'not a list'}, /unexpected/], [500, undefined, /unexpected/]]) {
    const r = await writeProbe('http://127.0.0.1:3300', reply(status, json));
    assert.equal(r.ok, false, String(status));
    assert.match(r.reason, words, String(status));
  }
  const down = await writeProbe('http://127.0.0.1:3300', async () => { throw new Error('connect ECONNREFUSED'); });
  assert.equal(down.ok, false);
  assert.match(down.reason, /ECONNREFUSED/);
});

test('the probe goes along the browser path, same origin, with a body no route can accept', async () => {
  let seen;
  await writeProbe('http://127.0.0.1:3400/', async (url, init) => { seen = {url, init}; return {status: 422, text: async () => '{"detail":[]}'}; });
  assert.equal(seen.url, 'http://127.0.0.1:3400' + PROBE_PATH);
  assert.equal(seen.init.method, 'POST');
  assert.equal(seen.init.body, PROBE_BODY);
  assert.equal(seen.init.headers.Origin, 'http://127.0.0.1:3400');
  assert.equal(seen.init.headers['X-MarketMind-Service-Token'], undefined);   // only the Next.js server adds it
  assert.ok(PROBE_PATH.startsWith('/mia-backend/orchestrator/'));
  assert.equal(classifyWriteProbe(422, {detail: []}).ok, true);
});
