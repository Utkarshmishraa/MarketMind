// @vitest-environment node
// T-2952 / T-2953 (owner decisions 5 Nov 2026 16:10, multiple choice "Live verification check" and "Verified only
// alert"): every option card shows the server's "With the NIFTY day: yes / no" check in its Verdict step. T-3092 (owner
// decision 6 Nov 2026) reverses "Verified only alert": the rail lists every idea's alert, stating its status. Fails on the
// old code: the Verdict step had no NIFTY day line.
// SIMULATED data, fixed clock; behaviour only, no pixels.
import {createRequire} from 'node:module';
import {describe, expect, it, vi} from 'vitest';

vi.mock('next/navigation', () => ({usePathname: () => '/orchestrator', useRouter: () => ({push: () => {}}), useSearchParams: () => new URLSearchParams('')}));
const {alertBox} = await import('../components/alerts-global/alert-box');

const require = createRequire(import.meta.url);
const M = require('../lib/desk-logic/desk-model.js');

const NOW = Date.parse('2026-11-05T05:00:00Z');   // 10:30 IST
const at = min => new Date(NOW - min * 60000).toISOString();
const card = (id, over = {}) => ({event_id: `E-${id}`, status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO', event_at: at(2),
  payload: {symbol: 'SIMCO', event_type: 'ACTIVATED', side: 'BUY', price: 121.68, idea_id: id,
    contract: {tradingsymbol: `SIMCO26NOV${id}CE`, option_type: 'CE', lot_size: 100, underlying: 'SIMCO'}, detail: {stop: 100, targets: [150]}},
  risk_gate: {verdict: 'PASS', checks: []}, ...over});
const WITH = {ok: true, answer: 'yes', detail: 'NIFTY +0.42% since the open, +0.05% over the last 60 min',
  text: 'With the NIFTY day: yes (NIFTY +0.42% since the open, +0.05% over the last 60 min)'};
const AGAINST = {ok: false, answer: 'no', detail: 'NIFTY -0.35% since the open, -0.20% over the last 60 min; a bullish card needs it up at least 0.2% since the open and not down more than 0.1% over the last 60 min'};
AGAINST.text = `With the NIFTY day: no (${AGAINST.detail})`;
const VERIFIED = card('V1', {desk_action: 'TAKE', why_take: `Type proven · ${WITH.text} · Risk checks pass`, nifty_day: WITH});
const AGAINST_DAY = card('A1', {desk_action: 'WATCH', not_actionable: 'Not with the NIFTY day', watch_reason: AGAINST.text, nifty_day: AGAINST});
const src = {session: {mode: 'LIVE', calendar_verified: true}, limits: {},
  monitor: {config: {}, active: [], waiting: [], alerts: [], queue: {items: [VERIFIED, AGAINST_DAY], blocked: [], hard_to_exit: [], held: [], notices: [], watch: []}}};
const desk = M.buildDesk(src, {now: NOW});
const row = id => desk.rows.find(r => r.ideaId === id);
const verdictOf = id => M.caseSteps(row(id), src, {now: NOW}).find(s => s.id === 'decision');

describe('T-2952: With the NIFTY day is a verification line on every option card', () => {
  it('the against-the-day idea is listed under Being tested on paper with that reason, and its Verdict says no', () => {
    const watch = desk.lanes.find(l => l.id === 'watch');
    expect(watch.rows.map(r => r.ideaId)).toContain('A1');
    expect(row('A1').desk.reason).toBe(AGAINST.text);
    const v = verdictOf('A1');
    expect(v.chip.text).toBe('BEING TESTED ON PAPER');
    expect(v.lines).toContainEqual(expect.objectContaining({k: 'With the NIFTY day', v: `no · ${AGAINST.detail}`}));
  });
  it('the verified idea says yes in its Verdict', () => {
    expect(desk.lanes.find(l => l.id === 'decide').rows.map(r => r.ideaId)).toEqual(['V1']);
    const v = verdictOf('V1');
    expect(v.chip.text).toBe('READY - VERIFIED');
    expect(v.lines).toContainEqual(expect.objectContaining({k: 'With the NIFTY day', v: `yes · ${WITH.detail}`}));
  });
  it('a card without the server check shows no line (the server already held it)', () => {
    const plain = M.buildDesk({...src, monitor: {...src.monitor, queue: {...src.monitor.queue, items: [card('P1', {desk_action: 'WATCH', watch_reason: 'x'})]}}}, {now: NOW});
    const r = plain.rows.find(x => x.ideaId === 'P1');
    expect(r.niftyDay).toBeNull();
  });
});

describe('T-3092: the rail lists every idea and states its status', () => {
  const row = (id, event_type, verification) => ({event_id: `E-${id}`, alert_key: `k-${id}`, event_type, category: 'OPTION_IDEA', tier: 'action', event_at: at(1), idea_id: id, verification});
  it('a not-verified idea alerts and says so; the verified one is distinct', () => {
    const alerts = [row('V1', 'READY_TO_TAKE', {ready: true, text: 'Ready, verified'}), row('A1', 'ACTIVATED', {ready: false, text: `Not verified: ${AGAINST.text}`})];
    const box = alertBox({now: NOW, monitor: {alerts, active: [], alerts_derived: [], queue: {items: [VERIFIED, AGAINST_DAY]}}});
    expect(box.items.find(i => i.id === 'k-V1')).toMatchObject({word: 'READY, VERIFIED', tier: 'dec'});
    expect(box.items.find(i => i.id === 'k-V1').line).toMatch(/^Ready, verified/);
    expect(box.items.find(i => i.id === 'k-A1').line).toMatch(/^Not verified: /);
    expect(box.needYou).toBe(2);
  });
  it('the owner\'s position stop still alerts while every idea is unverified', () => {
    const stop = {event_id: 'e-stop', alert_key: 'k-stop', event_type: 'STOP_HIT', tier: 'critical', category: 'PERSONAL_TRADE',
      event_at: at(1), position_id: 'P7', tradingsymbol: 'SIMCO26NOV120CE'};
    const box = alertBox({now: NOW, monitor: {alerts: [stop], active: [], alerts_derived: [], queue: {items: [AGAINST_DAY]}}});
    expect(box.items.map(i => [i.id, i.tier])).toEqual([['k-stop', 'crit']]);
  });
});
