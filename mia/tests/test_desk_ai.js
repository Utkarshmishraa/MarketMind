// 9 Oct 2026 demo: the desk AI assistant (desk-ai.js) and desk v2 as the default view (index.html switch).
// Fake fetch / clock / document only; every text is SIMULATED. No AIAD, no Kite, no orders.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {test} = require('node:test');
const dashboard = path.join(__dirname, '../orchestrator/dashboard');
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
const ok = {available: true, text: 'Why it fired: SIMULATED breakout. What to check: stop 80. Data quality: LIVE.', provider: 'qwen via AIAD (local model)'};
const ideaRow = (id, extra = {}) => ({key: `q:e-${id}`, kind: 'idea', ideaId: `i-${id}`, src: {}, ...extra});

test('opening a case file asks once per subject; the answer is cached', async () => {
  const h = harness(ok);
  h.core.opened(ideaRow('1'));
  await h.flush();
  assert.equal(h.calls.length, 1);
  assert.match(h.calls[0].url, /\/api\/orchestrator\/desk\/ai\/explain\?idea_id=i-1&mode=live$/);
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
  const h = harness({available: false, reason: 'AIAD HTTP 401'});
  h.core.opened(ideaRow('1'));
  await h.flush();
  assert.equal(h.core.unavailable(), 'AIAD HTTP 401');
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
  for (const reason of ['generation unavailable: no configured provider answered', 'AIAD HTTP 503', 'AIAD unreachable: ConnectError',
    'AIAD still working (timeout); try again shortly', 'busy with another AI request; it will be asked again shortly',
    'generation unavailable: no local model fits the free VRAM', 'AIAD status failed']) {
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
  const r = await h.core.ask('Which risk checks applied?', AI.subjectOf(ideaRow('7', {test: true})));
  assert.equal(r.status, 'ok');
  assert.equal(h.calls[0].url, '/api/orchestrator/desk/ai/ask');
  assert.deepEqual(JSON.parse(h.calls[0].init.body), {question: 'Which risk checks applied?', mode: 'replay', idea_id: 'i-7'});
  assert.equal((await h.core.ask('x', null)).status, 'unavailable');
  await h.core.debrief();
  assert.equal(h.calls.at(-1).url, '/api/orchestrator/desk/ai/debrief');
});

test('subjects: idea id, decision id, or nothing', () => {
  assert.equal(AI.subjectOf({key: 'pos:1', kind: 'position', src: {}}), null);
  assert.deepEqual(AI.subjectOf({key: 'watch:e1', kind: 'watch', src: {payload: {decision_id: 'd-1'}}}), {key: 'decision:d-1', decision_id: 'd-1', mode: 'live'});
  assert.equal(AI.afterClose(Date.parse('2026-10-09T10:05:00Z')), true);    // 15:35 IST
  assert.equal(AI.afterClose(Date.parse('2026-10-09T06:00:00Z')), false);   // 11:30 IST
});

test('the panel uses the AI chip, plays no sound and offers no approve / size control', () => {
  const src = fs.readFileSync(path.join(dashboard, 'desk-ai.js'), 'utf8');
  assert.match(src, /MIA_FMT\.aiChip\(doc\)/);
  assert.match(src, /AI-written — please verify\./);
  assert.doesNotMatch(src, /\b(Audio|AudioContext|\.play\(|playSound|MIA_SOUND_GATE)\b/);
  const labels = [...src.matchAll(/el\('(?:button|b)', null, '([^']+)'\)/g)].map(m => m[1]);
  assert.deepEqual(labels.sort(), ['AI assistant', 'Ask', 'Debrief my day', 'Hide'].sort());
  for (const l of labels) assert.doesNotMatch(l, /approve|reject|size|lots|order|buy|sell/i);
  assert.doesNotMatch(src, /\/approve|\/reject|place_order|modify_order|cancel_order/);
});

test('desk-ai.js is loaded by the page and served by the Orchestrator allowlist', () => {
  const html = fs.readFileSync(path.join(dashboard, 'index.html'), 'utf8');
  assert.ok(html.indexOf('/desk-ai.js') > html.indexOf('/desk-v2.js'));
  const api = fs.readFileSync(path.join(__dirname, '../orchestrator/api.py'), 'utf8');
  assert.match(api, /'desk-tour', 'desk-ai'(, '[a-z-]+')*\}/);   // T-886: later desk scripts (desk-watch, desk-view) may follow
  assert.match(api, /desk_ai_router import build_router/);
});

// ── the default-v2 switch (index.html), run in a VM with a fake window, top-level and framed ──────────────────────────
function runSwitch({search = '', framed = false, stored = null}) {
  const html = fs.readFileSync(path.join(dashboard, 'index.html'), 'utf8');
  const code = html.split('<script>').map(s => s.split('</script>')[0]).find(s => s.includes('MIA_DESK_V2_ON'));
  const store = new Map(stored ? [['mia.desk', stored]] : []);
  const removed = [];
  const win = {};
  win.self = win; win.top = framed ? {} : win;
  Object.assign(win, {
    location: {search}, URLSearchParams,
    localStorage: {getItem: k => (store.has(k) ? store.get(k) : null), setItem: (k, v) => store.set(k, v)},
    document: {body: {classList: {add() {}}}, head: {appendChild() {}}, createElement: () => ({}),
      getElementById: id => ({remove: () => removed.push(id)})},
    addEventListener() {},
  });
  win.window = win;
  vm.runInNewContext(code, win);
  return {on: win.MIA_DESK_V2_ON, removed, store};
}

test('desk v2 is the default: standalone, framed, and even with an old remembered v1', () => {
  assert.equal(runSwitch({}).on, true);
  assert.equal(runSwitch({framed: true}).on, true, 'the Athena frame opens v2');
  assert.equal(runSwitch({framed: true, stored: 'v1'}).on, true, 'a remembered v1 never forces the frame to v1');
  assert.equal(runSwitch({stored: 'v1'}).on, true);
  assert.ok(runSwitch({}).removed.includes('triggered-ideas'), 'old panel roots removed, no double polling');
});

test('?desk=v1 still opens the old layout (standalone and framed); ?desk=v2 opens v2', () => {
  assert.equal(runSwitch({search: '?desk=v1'}).on, false);
  assert.equal(runSwitch({search: '?desk=v1', framed: true}).on, false);
  assert.equal(runSwitch({search: '?desk=v2', stored: 'v1'}).on, true);
});

test('desk-v2.js no longer sends the framed switch to a new tab and defaults to v2 without index.html', () => {
  const src = fs.readFileSync(path.join(dashboard, 'desk-v2.js'), 'utf8');
  assert.doesNotMatch(src, /window\.self !== window\.top && v === 'v2'/);
  assert.match(src, /return true;   \/\/ 9 Oct 2026: desk v2 is the default/);
});
