// 9 Oct 2026 (user, INOXWIND pick case file): watch-only rows get a plain sentence and key cards (trigger, stop,
// target, distance now in ₹ and %, score), the steps that do not apply collapse into ONE muted line, the market-context
// card never shows an empty header, and the AI panel explains a pick from its own figures (computed, never "AI").
// Fixture: the pick as the user saw it (INOXWIND, SELL below the 20-day low 62.50, stop 66.50, T1 60.50), SIMULATED LTP.
const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');
const dash = path.join(__dirname, '../orchestrator/dashboard');
const F = require(path.join(dash, 'desk-format.js'));
const M = require(path.join(dash, 'desk-model.js'));
const AI = require(path.join(dash, 'desk-ai.js'));

const PICK = {slot: 1, symbol: 'INOXWIND', side: 'SELL', status: 'WATCHING', trigger: {kind: '20D_LOW', level: 62.5},
  levels: {entry: 62.5, stop: 66.5, targets: [60.5, null, null]}, ltp: 63.0, distance_pct: 0.79, distance_atr: 0.08, score: 82.8,
  why: ['daily-scan score 82.8', '0.08 ATR from the trigger', 'index trend unknown']};
const ADVICE = /\b(approve it|you should|recommend|place (an|the) order|size up|how many lots)\b/i;

test('pick: the plain sentence says what WOULD happen, in plain words, and that nothing is to approve', () => {
  const p = F.plainPick(PICK);
  assert.equal(p.sentence, 'Watch only: if INOXWIND falls below ₹62.50 (its 20-day low), the rule would SELL with a stop at ₹66.50 (₹4.00 above, risk per share) and a first target at ₹60.50. Nothing to approve now.');
  assert.doesNotMatch(p.sentence, /20D|ATR/);
  assert.doesNotMatch(p.sentence, ADVICE);
});

test('pick: key cards Trigger · Stop · Target · Distance now (₹ and % from the last price) · Score', () => {
  const p = F.plainPick(PICK);
  assert.deepEqual(p.cards.map(c => c.label), ['Trigger ₹', 'Stop ₹', 'Target ₹', 'Distance now', 'Score']);
  assert.equal(p.cards[0].sub, '20-day low · sell below');
  assert.equal(p.cards[1].sub, '₹4.00 above · risk per share');
  assert.equal(p.cards[3].value, '₹0.50 · 0.79%');
  assert.equal(p.cards[3].sub, 'from the last price ₹63.00');
  assert.equal(p.cards[4].value, '82.8');
  assert.deepEqual(p.ladder.map(r => r.label), ['Stop', 'Now', 'Trigger', 'Target 1']);
  assert.equal(p.ladder.find(r => r.label === 'Stop').rupees, '−₹4.00', 'per share, paise kept');
});

test('pick without a live price: % from the last close, ₹ UNKNOWN; no score = not scored yet, never zero; BUY wording', () => {
  const p = F.plainPick({...PICK, side: 'BUY', trigger: {kind: 'PDH', level: 100}, levels: {entry: 100, stop: 96, targets: [106]}, ltp: null, distance_pct: 0.4, score: null});
  assert.match(p.sentence, /^Watch only: if INOXWIND rises above ₹100\.00 \(its previous day's high\), the rule would BUY with a stop at ₹96\.00 \(₹4\.00 below, risk per share\)/);
  assert.equal(p.cards[3].value, '0.40%');
  assert.match(p.cards[3].sub, /last close .*₹ UNKNOWN/);
  assert.equal(p.cards[4].value, 'not scored yet');   // T-934 (17 Oct): plain words for a missing score; never zero
  const t = F.plainPick({...PICK, status: 'TRIGGERED', triggered_price: 62.4});
  assert.match(t.sentence, /^Triggered at ₹62\.40: INOXWIND fell below ₹62\.50 \(its 20-day low\); .*Tracked on paper; nothing to approve\.$/);
});

test('the not-applicable steps of a pick collapse into ONE muted line', () => {
  const desk = M.buildDesk({picks: {picks: [PICK]}}, {now: Date.parse('2026-10-09T05:00:00Z')});
  const row = desk.byKey.get('pick:1');
  assert.ok(row, 'pick row built');
  const steps = M.caseSteps(row, {picks: {picks: [PICK]}}, {now: Date.parse('2026-10-09T05:00:00Z')});
  const na = steps.filter(s => s.na);
  assert.deepEqual(na.map(s => s.id), ['evidence', 'risk', 'decision', 'trade']);
  assert.equal(F.naLine(na, 'pick'), "Steps 3–6 · Evidence, risk, decision and your trade don't apply to a watch-only pick.");
  assert.equal(F.naLine([na[0]], 'observed'), "Step 3 · Evidence doesn't apply to an observe-only signal.");
  assert.equal(F.plainWatchRow(row).sentence, F.plainPick(PICK).sentence, 'the Idea step of a pick row leads with the plain sentence');
});

test('market context: "unavailable: reason", never an empty header', () => {
  assert.equal(F.contextText('none', 'INOXWIND'), 'Market context unavailable: Insight returned no context for INOXWIND (the Insight service is not answering, or it has no data for this symbol yet). Nothing is inferred.');
  assert.match(F.contextText('nosymbol', null), /^Market context unavailable: this row has no underlying symbol/);
  assert.match(F.contextText('nopanel', 'NIFTY'), /^Market context unavailable: /);
  assert.match(F.contextText('loading', 'NIFTY'), /NIFTY/);
});

test('AI panel: a pick is explained from its own figures (computed, not AI) and a question carries them', async () => {
  const row = {key: 'pick:1', kind: 'pick', name: 'INOXWIND · pick 1', symbol: 'INOXWIND', src: PICK};
  assert.equal(AI.subjectOf(row), null, 'the explain route has no pick subject');
  const own = AI.rowExplain(row, F);
  assert.equal(own.text, F.plainPick(PICK).sentence);
  assert.deepEqual(own.why, PICK.why);
  assert.equal(own.note, 'AI explains ideas and decisions; ask about this pick below.');
  assert.equal(AI.rowExplain({key: 'pos:1', kind: 'position', src: {}}, F), null);
  const calls = [];
  const core = AI.createCore({fetchJson: async (url, init) => { calls.push({url, init}); return {available: true, text: 'SIMULATED answer', provider: 'AIAD'}; },
    now: () => 0, isCritical: () => false, setTimer: () => 0, onChange: () => {}});
  const res = await core.ask('What does the stop mean?', null, own.focus);
  assert.equal(res.status, 'ok');
  const body = JSON.parse(calls[0].init.body);
  assert.match(body.question, /^About INOXWIND · pick 1 \(pick\): Watch only: .* Question: What does the stop mean\?$/);
  assert.ok(body.question.length <= 500);
  assert.equal(body.idea_id, undefined);
});
