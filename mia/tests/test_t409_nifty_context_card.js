// T-409 / U1 (user 8 Oct 2026): the desk v2 NIFTY market-context card model (desk-model.js niftyContextCard) and the v1
// dashboard's CONTEXT decision wording. Fixtures follow the shape of GET /api/orchestrator/nifty-context
// (mia/orchestrator/nifty_context.py assemble() + data_integrity.run_checks()). SIMULATED values only: never market evidence.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {test} = require('node:test');
const dash = path.join(__dirname, '../orchestrator/dashboard');
const M = require(path.join(dash, 'desk-model.js'));

const NOW = Date.parse('2026-10-09T09:50:00Z');   // Fri 9 Oct 2026 15:20 IST (SIMULATED clock)
const check = (name, status, detail, mode = 'blocking') => ({name, status, detail, mode});
function payload(over = {}) {
  return {
    kind: 'NIFTY_MARKET_CONTEXT', as_of: '2026-10-09T09:49:40+00:00', information_only: true, entry_alerts: false,
    decision_basis: 'U1 (user 8 Oct 2026): market-context card; labels staged NIFTY ideas; never an entry, an approval or a sound',
    source: {state: 'SINGLE_SOURCE', keys: ['ZERODHA'], label: 'Single live source: Kite'},
    summary: {bias: 'BULLISH', strength: 2, text: 'Trend up, next resistance 25,250.00', close: 25184.3, regime: 'TREND_UP', regime_confidence: 'MODERATE',
      regime_15m: 'TREND_UP', trend_60m: 'ABOVE_EMA20', forecast_state: 'WATCH_CE', forecast_quality: 'B', breadth: 'POSITIVE'},
    levels: {previous_day: {date: '2026-10-08', high: 25230.5, low: 25010.25, close: 25120, basis: 'Kite 5-minute index bars (last bar close; the official close can differ)'},
      opening_range: {high: 25160, low: 25090, minutes: 15, complete: true}, day_open: 25110, nearest_support: 25100, nearest_resistance: 25250, atr_5m: 18.4},
    integrity: {status: 'PASS', evidence_usable: true, phase: 'CONTINUOUS', failed: [], unavailable: [],
      checks: [check('SPOT_FRESH', 'PASS', 'Kite NIFTY observation is 3 s old (limit 60 s)'), check('OPTION_QUOTE_FRESH', 'PASS', 'Kite-built option chain is 5 s old (limit 60 s)'),
        check('OPTION_DEPTH_SANE', 'PASS', 'ATM CE and PE books two-sided, ask above bid by at least one tick'), check('CANDLE_CONTINUITY', 'PASS', '73 consecutive closed 5-minute bars from the open'),
        check('FUT_SPOT_BASIS', 'UNAVAILABLE', 'near-month NIFTY future quote not fetched yet (design B2, shared Kite limiter)', 'report'),
        check('PARITY_FORWARD', 'REPORT_ONLY', 'band UNCALIBRATED: recorded, never blocks yet', 'report')],
      source_line: 'Single live source: Kite (Insight is computed from Kite and is not an independent source)', rate: 0.065,
      limits: 'These checks find stale, frozen or inconsistent Kite data; they cannot detect a price that is wrong for the whole Kite feed.'},
    notes: [],
    age_seconds: 20, stale: false,
    insight: {available: true, source_label: 'Insight (computed from Kite data: not an independent source)', source: 'KITE_LIVE', as_of: '2026-10-09T09:49:30+00:00', stale: false,
      oi_support: {strike: 25000}, oi_resistance: {strike: 25300}, pcr: {value: 1.12, band: 'NEUTRAL', bias: 'NEUTRAL'}, max_pain: {strike: 25100, source: 'Insight'}, expiry: '2026-10-13'},
    staged_nifty_ideas: [
      {idea_id: 'i-1', status: 'ACTIVE', family: 'STAGED_BREAKOUT', side: 'BULLISH', contract: 'NIFTY 13th w OCT 25200 CE', opened_session: '2026-10-09', carried: false,
        context: {agreement: 'AGREES', why: 'context bullish, idea bullish'}},
      {idea_id: 'i-2', status: 'ACTIVE', family: 'STAGED_BREAKDOWN', side: 'BEARISH', contract: 'NIFTY 13th w OCT 25000 PE', opened_session: '2026-10-08', carried: true,
        context: {agreement: 'DISAGREES', why: 'context bullish, idea bearish'}}],
    label_note: 'Context label only: it never approves, ranks, gates or sounds an idea (U1).',
    pre_break_notice: null, ...over};
}
const sec = (card, id) => card.sections.find(s => s.id === id);
const text = card => JSON.stringify(card.sections);

test('full context: plain direction, levels, Kite-derived Insight, integrity, labels and data age', () => {
  const card = M.niftyContextCard(payload(), {now: NOW, receivedAt: NOW});
  assert.equal(card.state, 'ok');
  assert.equal(card.tone, '');
  assert.equal(card.line, 'NIFTY context · Trend up, next resistance 25,250.00 · checks PASS · staged NIFTY ideas: 1 agrees, 1 disagrees');
  assert.equal(card.age.text, '20 s'); assert.equal(card.age.stale, false);
  assert.deepEqual(card.sections.map(s => s.id), ['direction', 'levels', 'insight', 'integrity', 'ideas', 'age']);
  const lv = Object.fromEntries(sec(card, 'levels').rows.map(r => [r[0], r[1]]));
  assert.equal(lv['Previous day'], '2026-10-08 H 25,230.50 · L 25,010.25 · C 25,120.00');
  assert.equal(lv['Opening range'], '15 min H 25,160.00 · L 25,090.00');
  const ins = sec(card, 'insight');
  assert.match(ins.title, /Kite-derived/);
  assert.ok(ins.notes.some(n => /computed from Kite data: not an independent source/.test(n)));
  const iv = Object.fromEntries(ins.rows.map(r => [r[0], r[1]]));
  assert.equal(iv['OI support wall'], '25,000.00'); assert.equal(iv['OI resistance wall'], '25,300.00');
  assert.equal(iv.PCR, '1.12 (neutral)'); assert.equal(iv['Max pain'], '25,100.00');
  const integ = sec(card, 'integrity');
  assert.match(integ.title, /PASS/);
  assert.ok(integ.notes[0].startsWith('Single live source: Kite'), integ.notes[0]);
  assert.match(integ.notes.join(' '), /cannot detect a price that is wrong for the whole Kite feed/);
  assert.equal(M.niftyContextCard(payload({integrity: {status: 'FAIL', checks: []}}), {now: NOW}).sections[3].notes[0], 'Single live source: Kite');
  const rows = Object.fromEntries(integ.rows.map(r => [r[0], [r[1], r[2]]]));
  assert.deepEqual(rows['SPOT FRESH'], ['PASS: Kite NIFTY observation is 3 s old (limit 60 s)', 'ok']);
  assert.match(rows['FUT SPOT BASIS (report-only, never blocks)'][0], /^UNAVAILABLE: near-month/);
  assert.match(rows['PARITY FORWARD (report-only, never blocks)'][0], /^REPORTED: band UNCALIBRATED/);
  // direction in context words: the old WATCH state is not an entry
  const dir = Object.fromEntries(sec(card, 'direction').rows.map(r => [r[0], r[1]]));
  assert.equal(dir['Forecast state'], 'watching the upside (context)');
  assert.match(sec(card, 'age').rows[0][1], /20 s old$/);
});

test('staged ideas carry only AGREES / DISAGREES / UNAVAILABLE labels, never approve or rank wording', () => {
  const card = M.niftyContextCard(payload({staged_nifty_ideas: [...payload().staged_nifty_ideas,
    {idea_id: 'i-3', status: 'PENDING', side: null, contract: 'NIFTY 13th w OCT 25100 CE', carried: false, context: {agreement: 'MAYBE', why: 'unknown'}}]}), {now: NOW, receivedAt: NOW});
  const ideas = sec(card, 'ideas').rows;
  assert.deepEqual(ideas.map(r => r[3]), ['AGREES', 'DISAGREES', 'UNAVAILABLE'], 'an unknown label falls back to UNAVAILABLE');
  assert.match(ideas[1][0], /carried/);
  for (const r of ideas) assert.doesNotMatch(`${r[0]} ${r[1]}`, /approv|rank|\bbuy\b|\bsell\b|enter now/i);
  assert.match(card.line, /1 agrees, 1 disagrees, 1 unavailable/);
});

test('stale context: the age turns amber and the card says STALE; client elapsed time is added to the server age', () => {
  const card = M.niftyContextCard(payload({stale: true, age_seconds: 400}), {now: NOW + 30000, receivedAt: NOW});
  assert.equal(card.state, 'stale'); assert.equal(card.tone, 'warn');
  assert.equal(card.age.stale, true); assert.equal(card.age.text, '7 min');   // 400 s + 30 s
  assert.match(sec(card, 'age').rows[0][1], /STALE/);
  assert.equal(sec(card, 'age').rows[0][2], 'warn');
  assert.equal(M.niftyContextCard(payload({age_seconds: null}), {now: NOW}).state, 'stale', 'unknown age is stale');
});

test('endpoint missing (404) or failing: "context unavailable", never blank; before the first load: loading', () => {
  const c404 = M.niftyContextCard(undefined, {now: NOW, error: new Error('HTTP 404')});
  assert.equal(c404.state, 'unavailable'); assert.equal(c404.tone, 'warn');
  assert.match(c404.line, /^NIFTY context unavailable \(endpoint not on this server yet: HTTP 404\)$/);
  assert.match(c404.detail, /Nothing is inferred/);
  const c500 = M.niftyContextCard(payload(), {now: NOW, error: new Error('HTTP 503')});
  assert.match(c500.line, /unavailable \(HTTP 503\)/, 'an error never shows the last payload as current');
  const loading = M.niftyContextCard(undefined, {now: NOW});
  assert.equal(loading.state, 'loading'); assert.ok(loading.line.length > 0);
});

test('no context recorded yet: honest words, staged ideas still listed as UNAVAILABLE', () => {
  const body = {kind: 'NIFTY_MARKET_CONTEXT', available: false, reason: 'NO_CONTEXT_YET', information_only: true, entry_alerts: false,
    age_seconds: null, stale: true, insight: {available: false, reason: 'INSIGHT_UNREACHABLE', source_label: 'Insight (computed from Kite data: not an independent source)'},
    staged_nifty_ideas: [{idea_id: 'i-1', status: 'ACTIVE', side: 'BULLISH', contract: 'NIFTY 13th w OCT 25200 CE', carried: false,
      context: {agreement: 'UNAVAILABLE', why: 'no NIFTY context recorded yet'}}], label_note: 'Context label only.', pre_break_notice: null};
  const card = M.niftyContextCard(body, {now: NOW, receivedAt: NOW});
  assert.equal(card.state, 'none');
  assert.equal(card.line, 'NIFTY context · no context recorded yet · staged NIFTY ideas: 1 unavailable');
  assert.match(text(card), /No NIFTY context recorded yet \(NO_CONTEXT_YET\)/);
  assert.match(text(card), /UNAVAILABLE \(INSIGHT UNREACHABLE\)/);
  assert.equal(sec(card, 'ideas').rows[0][3], 'UNAVAILABLE');
});

test('pre-weekend / holiday 15:15 notice is shown when the server sends it', () => {
  const notice = {kind: 'PRE_WEEKEND', next_non_trading_day: '2026-10-10',
    text: '15:15: plan says exit before the weekend. Nothing is closed automatically; a carried result is reported separately (2 staged NIFTY idea(s) open).'};
  const card = M.niftyContextCard(payload({pre_break_notice: notice}), {now: NOW, receivedAt: NOW});
  assert.equal(card.notice.text, notice.text);
  assert.match(card.line, /exit-before-break notice$/);
  assert.equal(M.niftyContextCard(payload(), {now: NOW}).notice, null);
});

test('teaching text: what the card is and is not', () => {
  assert.match(M.NIFTY_CONTEXT_WHY, /not a signal/);
  assert.match(M.NIFTY_CONTEXT_WHY, /staged NIFTY ideas are the alert source/);
  assert.match(M.NIFTY_CONTEXT_WHY, /context label only/);
 assert.equal(M.ageText(5), '5 s'); assert.equal(M.ageText(3700), '1 h 2 min'); assert.equal(M.ageText(90000, Date.parse('2026-10-17T12:00:00Z')), '16 Oct'); assert.equal(M.ageText(null), 'age unknown');
});

test('v1 dashboard: the CONTEXT decision reads "Context only", never as a trade state', () => {
  const src = fs.readFileSync(path.join(dash, 'dashboard.js'), 'utf8');
  const start = src.indexOf('const CONTEXT_DECISION ='), end = src.indexOf('function decisionPillClass');
  assert.ok(start > 0 && end > start, 'decisionLabel block present');
  const ctx = {}; vm.runInNewContext(`${src.slice(start, end)}; this.decisionLabel = decisionLabel; this.T = CONTEXT_DECISION_TEXT;`, ctx);
  assert.equal(ctx.T, 'Context only — the NIFTY engine does not alert (user decision 8 Oct)');
  assert.equal(ctx.T, M.CONTEXT_DECISION_TEXT, 'one wording in both desks');
  const label = ctx.decisionLabel('CONTEXT');
  assert.equal(label.text, 'CONTEXT ONLY'); assert.match(label.title, /does not alert.*staged NIFTY ideas are the alert source/);
  assert.equal(ctx.decisionLabel('NO_TRADE').text, 'NO TRADE');
  assert.match(src, /badge\.textContent = contextOnly \? 'CONTEXT ONLY'/);
});
