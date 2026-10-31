// 9 Oct 2026 demo: the desk AI assistant (desk-ai.js) and desk v2 as the default view (index.html switch).
// Fake fetch / clock / document only; every text is SIMULATED. No AIAD, no Kite, no orders.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const dashboard = path.join(__dirname, '../web/lib/desk-logic');
const AI = require(path.join(dashboard, 'desk-ai.js'));

function harness(reply) {
  const calls = [], timers = [];
  let t = Date.parse('2026-10-09T05:00:00Z'), critical = false;
  const core = AI.createCore({
    fetchJson: async (url, init) => { calls.push({url, init}); return typeof reply === 'function' ? reply(url, init) : reply; },
    now: () => t, isCritical: () => critical, setTimer: (fn, ms) => { timers.push({fn, ms}); return timers.length; }, onChange: () => {},
  });
  const flush = () => new Promise(r => setImmediate(r));
  return {core, calls, timers, flush, advance: ms => { t += ms; }, setCritical: v => { critical = v; }};
}
const ok = {available: true, text: 'Why it fired: SIMULATED breakout. What to check: stop 80. Data quality: LIVE.', provider: 'qwen (local model)'};
const ideaRow = (id, extra = {}) => ({key: `q:e-${id}`, kind: 'idea', ideaId: `i-${id}`, src: {}, ...extra});

test('opening a case file asks once per subject; the answer is cached', async () => {
  const h = harness(ok);
  h.core.opened(ideaRow('1'));
  await h.flush();
  assert.equal(h.calls.length, 1);
  assert.match(h.calls[0].url, /\/api\/ideas\/desk\/ai\/explain\?idea_id=i-1&mode=live$/);
  assert.equal(h.core.result('idea:live:i-1').status, 'ok');
  h.core.opened(ideaRow('1'));
  h.core.opened(ideaRow('1', {key: 'appr:i-1', kind: 'approaching'}));   // same idea, another row: same cache entry
  await h.flush();
  assert.equal(h.calls.length, 1, 'cached: no second request');
});

test('a NEW alert / idea row is explained automatically; rows present at load are not (no burst)', async () => {
  const h = harness(ok);
  h.core.observeRows([]);
  h.core.observeRows([ideaRow('1'), {key: 'pos:p1', kind: 'position', src: {}}]);
  h.advance(10000);
  h.core.observeRows([ideaRow('1'), ideaRow('2'), {key: 'pos:p1', kind: 'position', src: {}}]);   // a late source, still priming
  await h.flush();
  assert.equal(h.calls.length, 0, 'the first 30 s only prime');
  h.advance(25000);
  h.core.observeRows([ideaRow('1'), ideaRow('2'), ideaRow('3'), {key: 'pos:p2', kind: 'position', src: {}}]);
  await h.flush();
  assert.equal(h.calls.length, 1);
  assert.match(h.calls[0].url, /idea_id=i-3/);
  h.core.observeRows([ideaRow('3')]);
  await h.flush();
  assert.equal(h.calls.length, 1, 'once per event');
});

test('one request at a time: a second subject waits for the first', async () => {
  let release;
  const h = harness(() => new Promise(r => { release = () => r(ok); }));
  h.core.opened(ideaRow('1'));
  h.core.opened(ideaRow('2'));
  await h.flush();
  assert.equal(h.calls.length, 1, 'only one in flight');
  assert.equal(h.core.result('idea:live:i-2').status, 'queued');
  release(); await h.flush(); await h.flush();
  assert.equal(h.calls.length, 2);
});

test('T-1790: a pending explanation is asked again after the server\'s retry time; other rows go meanwhile', async () => {
  const answers = {'i-1': [{available: false, pending: true, retry_after_s: 5}, ok], 'i-2': [ok]};
  const h = harness(url => answers[url.match(/idea_id=(i-\d)/)[1]].shift());
  h.core.opened(ideaRow('1'));
  h.core.opened(ideaRow('2'));
  await h.flush(); await h.flush();
  assert.equal(h.calls.length, 2, 'the second row is asked while the first is pending');
  assert.equal(h.core.result('idea:live:i-1').status, 'loading');
  assert.equal(h.core.result('idea:live:i-2').status, 'ok');
  assert.equal(h.timers.at(-1).ms, 5000);
  h.timers.at(-1).fn(); await h.flush();
  assert.equal(h.calls.length, 2, 'not before its retry time');
  h.advance(5000); h.timers.at(-1).fn(); await h.flush();
  assert.equal(h.calls.length, 3);
  assert.equal(h.core.result('idea:live:i-1').status, 'ok');
  assert.equal(h.core.unavailable(), null, 'pending is not "AI unavailable"');
});

test('T-1790: a subject pending for too long says the AI is still writing (no endless polling)', async () => {
  const h = harness({available: false, pending: true, retry_after_s: 5});
  h.core.opened(ideaRow('1'));
  await h.flush();
  for (let i = 0; i < 40; i += 1) { h.advance(5000); if (h.timers.length) h.timers.at(-1).fn(); await h.flush(); }
  assert.equal(h.calls.length, 36);
  assert.match(h.core.result('idea:live:i-1').reason, /still writing/);
});

test('T-1195: a stopped AI is the plain off state, not an error', async () => {
  const h = harness({available: false, reason: 'AI is off: start it on System', ai_off: true});
  h.core.opened(ideaRow('1'));
  await h.flush();
  assert.equal(h.core.aiOff(), true);
  assert.equal(h.core.unavailable(), 'AI is off: start it on System');
  const failing = harness({available: false, reason: 'AI service HTTP 401'});
  failing.core.opened(ideaRow('1'));
  await failing.flush();
  assert.equal(failing.core.aiOff(), false, 'a real failure stays "unavailable"');
});

test('held during a CRITICAL moment, then asked', async () => {
  const h = harness(ok);
  h.setCritical(true);
  h.core.opened(ideaRow('1'));
  await h.flush();
  assert.equal(h.calls.length, 0);
  assert.equal(h.timers.at(-1).ms, 15000);
  h.setCritical(false); h.timers.at(-1).fn(); await h.flush();
  assert.equal(h.calls.length, 1);
});

test('AIAD unavailable: the reason is kept (never blank), nothing is cached, one retry after 2 minutes', async () => {
  const h = harness({available: false, reason: 'AI service HTTP 401'});
  h.core.opened(ideaRow('1'));
  await h.flush();
  assert.equal(h.core.unavailable(), 'AI service HTTP 401');
  assert.equal(h.core.result('idea:live:i-1').status, 'queued');
  h.core.opened(ideaRow('2'));            // another row while AIAD is down: no request
  await h.flush();
  assert.equal(h.calls.length, 1);
  assert.equal(h.timers.at(-1).ms, 120000);
  h.advance(120001); h.timers.at(-1).fn(); await h.flush();
  assert.equal(h.calls.length, 2, 'one probe after the pause');
});

test('T-515: an answer that failed the evidence check marks only that row; other rows are asked at once', async () => {
  const failed = {available: false, label: 'x', reason: 'generation unavailable: use only figures from the evidence; these are not in it: 2026'};
  const h = harness(url => (/idea_id=i-1&/.test(url) ? failed : ok));
  h.core.opened(ideaRow('1'));
  h.core.opened(ideaRow('2'));
  await h.flush(); await h.flush();
  const r1 = h.core.result('idea:live:i-1');
  assert.equal(r1.status, 'withheld');
  assert.equal(r1.reason, 'AI answer withheld (it did not pass the evidence check); the facts above are computed, not AI.');
  assert.doesNotMatch(r1.reason, /generation unavailable|not in it|2026/, 'never the raw validator text');
  assert.equal(h.core.unavailable(), null, 'not "AIAD down": no global pause');
  assert.equal(h.core.result('idea:live:i-2').status, 'ok', 'the next row is explained immediately');
  assert.equal(h.calls.length, 2);
  assert.ok(!h.timers.some(t => t.ms === 120000), 'no 2-minute retry timer');
  h.core.opened(ideaRow('1'));             // reopening the same row: not asked again for the same evidence
  h.core.opened(ideaRow('3'));
  await h.flush(); await h.flush();
  assert.equal(h.calls.filter(c => /idea_id=i-1&/.test(c.url)).length, 1);
  assert.equal(h.core.result('idea:live:i-3').status, 'ok');
});

test('T-515: validation shapes (validation.passed false, warnings) are withheld; infrastructure reasons stay unavailable', () => {
  assert.equal(AI.answerFailedCheck({available: false, validation: {passed: false, checks: []}}), true);
  assert.equal(AI.answerFailedCheck({available: false, warnings: ['generation unavailable: trade_instruction: buy']}), true);
  for (const reason of ['generation unavailable: no configured provider answered', 'AI service HTTP 503', 'AI service unreachable: ConnectError',
    'AIAD still working (timeout); try again shortly', 'busy with another AI request; it will be asked again shortly',
    'generation unavailable: no local model fits the free VRAM', 'AI service status failed']) {
    assert.equal(AI.answerFailedCheck({available: false, reason}), false, reason);
  }
});

test('T-515: Ask and Debrief show the plain withheld line, not the validator text', async () => {
  const h = harness({available: false, reason: 'generation unavailable: use only figures from the evidence; these are not in it: 2026'});
  const r = await h.core.ask('What happened at 2026 levels?', AI.subjectOf(ideaRow('7')));
  assert.equal(r.status, 'withheld');
  assert.equal(r.reason, AI.WITHHELD_VALIDATION);
  assert.equal((await h.core.debrief()).status, 'withheld');
  assert.equal(h.core.unavailable(), null);
});

test('fetch failure and HTTP errors become "unavailable: reason"', async () => {
  const h = harness(async () => { throw new Error('Orchestrator not reachable'); });
  h.core.opened(ideaRow('1'));
  await h.flush();
  assert.equal(h.core.unavailable(), 'Orchestrator not reachable');
});

test('approve / sizing / order wording is withheld on the client too', async () => {
  for (const text of ['You could approve this idea.', 'Position size: 3 lots.', 'Take 2 lots now.', 'Place an order at 100.']) {
    const h = harness({available: true, text, provider: 'x'});
    h.core.opened(ideaRow('1'));
    await h.flush();
    const r = h.core.result('idea:live:i-1');
    assert.equal(r.status, 'withheld', text);
    assert.equal(r.text, undefined);
  }
  assert.equal(AI.guardHit(ok.text), false);
});

test('Ask sends the open row as focus; Debrief calls its route', async () => {
  const h = harness(ok);
  // T-1851: there is no TEST store, so a TEST row has no AI subject; an idea is asked about on the live store
  assert.equal(AI.subjectOf(ideaRow('7', {test: true})), null);
  const r = await h.core.ask('Which risk checks applied?', AI.subjectOf(ideaRow('7')));
  assert.equal(r.status, 'ok');
  assert.equal(h.calls[0].url, '/api/ideas/desk/ai/ask');
  assert.deepEqual(JSON.parse(h.calls[0].init.body), {question: 'Which risk checks applied?', mode: 'live', idea_id: 'i-7'});
  assert.equal((await h.core.ask('x', null)).status, 'unavailable');
  await h.core.debrief();
  assert.equal(h.calls.at(-1).url, '/api/ideas/desk/ai/debrief');
});

test('subjects: idea id, decision id, or nothing', () => {
  assert.equal(AI.subjectOf({key: 'pos:1', kind: 'position', src: {}}), null);
  assert.deepEqual(AI.subjectOf({key: 'watch:e1', kind: 'watch', src: {payload: {decision_id: 'd-1'}}}), {key: 'decision:d-1', decision_id: 'd-1', mode: 'live'});
});

test('the AI logic plays no sound and calls no approve, reject or order route', () => {
  const src = fs.readFileSync(path.join(dashboard, 'desk-ai.js'), 'utf8');
  assert.doesNotMatch(src, /\b(Audio|AudioContext|\.play\(|playSound|MIA_SOUND_GATE)\b/);
  assert.doesNotMatch(src, /\/approve|\/reject|place_order|modify_order|cancel_order/);
});
