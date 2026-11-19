// Owner 12 Nov 2026 ("focus on Trades, Desk, Backtest, System ... make sure the user wins money"): the clear wins of the
// four-page review. Desk: a "Take this?" summary on the selected idea (answer, entry zone, stop and T1 with ₹ per lot,
// R:R, lots today's room allows, risk and charges per lot, one line why, regime and scenario). Trades: each open
// position's one next action and today's line against the plan. Backtest: "Winning now" (edges now, the options lane
// under the stress model, what is experimental). System: one "Safe to trade?" answer with its reasons.
// Old behaviour: none of these existed (the case repeated the row's numbers; Trades rows had no action; Backtest had no
// stress view; Health had only the KPI tile). Fixed SIMULATED data, no clock, no pixels.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {DeskCase} from '../components/desk/DeskView';
import {TakeView} from '../components/desk/TakeThis';
import {settingLine, takeAnswer, takeStrings, takeSummary, traceLine} from '../components/desk/take-summary';
import {screenStrings} from '../components/desk/desk-view-model';
import {nextAction, planLine} from '../components/trades/trades-extras';
import {OpenRow} from '../components/trades/TradesList';
import {safeVerdict} from '../components/system/safe-verdict';
import {SafeToTrade} from '../components/system/HealthView';
import {edgeRows, experimentalRows, stressRows, winningNow} from '../components/backtesting/winning-now';
import {winningCard} from '../components/backtesting/FamiliesTab';

const CODE = /\bT-\d|\b[A-Z][A-Z0-9]*_[A-Z0-9_]+\b/;
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');

// ── Desk ──
const ROW = {key: 'idea:O1', band: 'act', kind: 'idea', label: 'Buy NIFTY NOV 25300 CE (SIMULATED)', status: 'Ready',
  numbers: [{name: 'Entry', value: '120.50'}, {name: 'Stop', value: '101.25'}, {name: 'T1', value: '140.00'}, {name: 'Now', value: '118.00'}, {name: 'R:R', value: '1.0'}],
  why: 'Proven family', setting: {regime: 'NIFTY uptrend', scenario: 'Opening range retest', maturity: 'Experimental'}};
const IDEA = {idea_id: 'I-O1', cards: [
  {id: 'decision', verdict: {tone: 'ok', text: 'Ready - verified: Proven family · all checks pass'},
    notes: [{tone: 'act', text: 'Premium ran 6% past the entry: wait for a pullback'}, {tone: 'info', text: 'Risk 1 lot: ₹1,444'}]},
  {id: 'levels', rows: [{key: 'entry', value: '120.50'}, {key: 'stop', value: '101.25', sub: '-₹1,444 per lot'}, {key: 't1', value: '140.00', sub: '+₹1,462 per lot'}]}]};
const SIZE = {rows: [{key: 'need', label: '1 lot needs (cash)', value: '₹9,100'}, {key: 'risk', label: 'Risks to the stop', value: '₹1,500 per lot with charges'},
  {key: 'charges', label: 'Round-trip charges', value: '₹56 per lot, in and out'}, {key: 'room', label: "Today's room allows", value: '3 lots', tone: ''}]};

describe('Desk: Take this?', () => {
  it('answers from the served status and orders the facts entry, stop, T1, R:R, room, risk, charges', () => {
    const s = takeSummary({row: ROW, idea: IDEA, size: SIZE});
    expect(s.answer).toEqual({word: 'Ready: your call', tone: 'ok'});
    expect(s.facts.map(f => f.key)).toEqual(['entry', 'stop', 't1', 'rr', 'room', 'risk', 'cost']);
    expect(s.facts.find(f => f.key === 'entry').value).toBe('120.50 · now 118.00');
    expect(s.facts.find(f => f.key === 'stop').value).toBe('101.25 (-₹1,444 per lot)');
    expect(s.facts.find(f => f.key === 'room').value).toBe('3 lots');
    expect(s.warn).toMatch(/wait for a pullback/);
    expect(s.why).toMatch(/^Ready - verified/);
    expect(s.setting).toBe('NIFTY uptrend · Opening range retest · Experimental');
    expect(takeStrings(s).join(' ')).not.toMatch(CODE);
  });
  it('says Not yet / Paper only, and falls back to the row while the case loads', () => {
    expect(takeAnswer({status: 'Watch'}).word).toBe('Not yet');
    expect(takeAnswer({status: 'Paper'}).word).toBe('Paper only: do not take');
    const s = takeSummary({row: {...ROW, status: 'Watch', setting: undefined}});
    expect(s.facts.map(f => f.key)).toEqual(['entry', 'stop', 't1', 'rr']);
    expect(s.why).toBe('Proven family');
    expect(settingLine({})).toBe('');
  });
  it('draws the summary in the case instead of the plain numbers, with the experimental chip', () => {
    const take = <TakeView summary={takeSummary({row: ROW, idea: IDEA, size: SIZE})} />;
    const html = render(<DeskCase row={ROW} now={null} take={take} />);
    expect(html).toContain('data-testid="take-this"');
    expect(html).toContain('data-testid="take-experimental"');
    expect(html).not.toContain('desk-case-why');
    expect(text(html)).toMatch(/Lots your room allows 3 lots/);
    expect(text(html)).toMatch(/never does/);
    // owner 16 Nov 2026: with no summary, the act-now card leads with the decision, why now included
    const plain = render(<DeskCase row={ROW} now={null} />);
    expect(plain).toContain('data-testid="desk-decision"');
    expect(text(plain)).toContain('Why now Proven family');
    expect(plain).not.toContain('take-this');
  });
  it('MM-MVP-028: one trace line says the quote the alert was judged on, in plain words', () => {
    // T-3812 reopened (live 19 Nov 2026: 'Used options lane baseline regime router · settings a68c44b8b1f9' on a sent
    // idea): the rule set's internal name and the settings fingerprint are served for the record, never drawn
    const row = {...ROW, setting: {...ROW.setting, strategy_id: 'options lane baseline regime router', config_hash: 'a68c44b8b1f9', quote_at: '09:42'}};
    const s = takeSummary({row, idea: IDEA, size: SIZE});
    expect(s.trace).toBe('Judged on its quote of 09:42');
    expect(takeStrings(s).join(' ')).not.toMatch(CODE);
    const drawn = text(render(<TakeView summary={s} />));
    expect(drawn).toMatch(/Judged on its quote of 09:42/);
    expect(drawn).not.toMatch(/regime router|a68c44b8b1f9|settings/);
    expect(traceLine(ROW)).toBe('');
    expect(traceLine({setting: {strategy_id: 'options lane baseline regime router', config_hash: 'a68c44b8b1f9'}})).toBe('');
  });
  it('T-3842 reopened: a sent idea that can no longer be taken says the row\'s own reason, not the case read\'s', () => {
    // live 19 Nov 2026: the row served 'signal gone ...' and the card drew the case read's line instead
    const gone = 'Was ready at 09:35. No longer takeable since 09:39: signal gone: NIFTY closed 25,150.20 at 09:39, back over the 25,141.80 it broke';
    const row = {...ROW, status: 'No longer takeable', part: 'running', why: gone};
    const s = takeSummary({row, idea: IDEA, size: SIZE});
    expect(s.answer.word).toBe('Not yet');
    expect(s.why).toBe(gone);
    expect(text(render(<TakeView summary={s} />))).toContain('signal gone: NIFTY closed 25,150.20 at 09:39');
    expect(takeSummary({row: {...ROW, part: 'take'}, idea: IDEA, size: SIZE}).why).toBe('Ready - verified: Proven family · all checks pass');
  });
  it('puts the served setting among the screen words', () => {
    expect(screenStrings({rows: [ROW]}, null)).toContain('NIFTY uptrend · Opening range retest · Experimental');
  });
});

// ── Trades ──
const OPEN = {id: 'P1', name: 'NIFTY 25300 CE', word: 'hold', entry: 120, stop: 101.25, target: 140, plan_exit: '15:00', chips: [], keep: null, file: {time: {}}};
describe('Trades: the next action of each open position', () => {
  it('picks the first served fact that matters', () => {
    expect(nextAction({...OPEN, word: 'stop hit'}).word).toBe('Exit now');
    expect(nextAction({...OPEN, word: 'no stop', stop: null}).word).toBe('Set a stop');
    expect(nextAction({...OPEN, file: {time: {plan_exit_applies: true, minutes_to_plan_exit: -2}}}).word).toBe('Time exit due');
    expect(nextAction({...OPEN, file: {time: {plan_exit_applies: true, minutes_to_plan_exit: 25}}}).word).toBe('Hold');
    expect(nextAction({...OPEN, word: 'targets hit'}).word).toBe('Exit');
    expect(nextAction({...OPEN, chips: [{key: 'expiry', text: 'Expires today'}]}).word).toBe('Exit today');
    expect(nextAction({...OPEN, word: 'target hit', file: {time: {}, targets: [{n: 1, price: 140, hit_at: '2026-11-12T04:30:00+00:00'}]}}).word).toBe('Book part at T1');
    expect(nextAction({...OPEN, keep: {word: 'trail', stop: 130}})).toMatchObject({word: 'Trail stop', text: 'to 130.00'});
    const hold = nextAction(OPEN);
    expect(hold).toMatchObject({word: 'Hold', now: false});
    expect(hold.text).toBe('stop 101.25 · target 140.00 · exit by 15:00');
  });
  it('says today against the plan: the served room state and how many need action', () => {
    const riskDay = state => ({room_today: {state, limit: 5000, used: 1000, left: 4000}});
    expect(planLine({open: [OPEN, {...OPEN, id: 'P2', word: 'stop hit'}], riskDay: riskDay('OK')}))
      .toEqual({text: 'Within your daily limit · 1 of 2 open needs action now', tone: 'act'});
    expect(planLine({open: [OPEN], riskDay: riskDay('OVER')})).toEqual({text: 'Over your daily limit: stop for today · 1 open: hold', tone: 'crit'});
    expect(planLine({open: [], riskDay: null}).text).toBe('Daily limit not known · No open position');
  });
  it('draws the next action on the open row', () => {
    const html = render(<OpenRow row={{...OPEN, word: 'stop hit', now: {price: 99}}} now={0} selected={false} onSelect={() => {}} />);
    expect(html).toContain('data-action="exit-stop"');
    expect(text(html)).toMatch(/Next: Exit now the stop is hit/);
  });
});

// ── System ──
const kite = {id: 'kite', title: 'Kite login', urgency: 'act', state: 'Expired', todo: 'Log in now (live PC only).'};
const ban = {id: 'ban', title: 'F&O ban list', urgency: 'watch', state: 'Yesterday’s list', todo: 'Retry the NSE fetch.'};
const backups = {id: 'backups', title: 'Backups', urgency: 'watch', state: 'Late', todo: 'Open Storage.'};
const board = state => ({header: {readiness: {state, count: state === 'FIX' ? 1 : 0, watch_count: 0, worst: {id: 'kite'}, items: []}}});
describe('System: safe to trade?', () => {
  it('says No with the reason to fix first when the server says fix', () => {
    const v = safeVerdict({items: [kite, ban, backups], board: board('FIX')});
    expect(v.word).toBe('No: fix first');
    expect(v.tone).toBe('crit');
    expect(v.reasons.map(r => r.id)).toEqual(['kite', 'ban']);   // backups is not a trading item to watch
    expect(v.reasons[0]).toEqual({id: 'kite', text: 'Kite login: Expired', todo: 'Log in now (live PC only).'});
  });
  it('says Yes, with care when ready with a trading item to watch, Yes when all fine, Not known without an answer', () => {
    expect(safeVerdict({items: [ban], board: board('READY')}).word).toBe('Yes, with care');
    expect(safeVerdict({items: [backups], board: board('READY')})).toMatchObject({word: 'Yes', reasons: []});
    expect(safeVerdict({items: [], board: null}).word).toBe('Not known: check before you trade');
  });
  it('draws the answer and its reasons', () => {
    const html = render(<SafeToTrade verdict={safeVerdict({items: [kite], board: board('FIX')})} />);
    expect(text(html)).toMatch(/Safe to trade\? No: fix first/);
    expect(text(html)).toMatch(/Kite login: Expired · Log in now/);
  });
});

// ── Backtest ──
const STRATEGIES = {
  performance: {status: 'ok', label: 'post-initial-tuning comparison — not independent validation', experiments: [
    {name: 'execution-portfolio-2026-11-11', results: [{name: 'router base plan', trades: 746, net: 324993.47, win: 0.55, pf: 1.42},
      {name: 'router stress plan', trades: 746, net: -183165.59, win: 0.48, pf: 0.82}]},
    {name: 'older', results: [{name: 'router stress plan', trades: 10, net: 500}]}]},
  maturity: {status: 'ok', groups: [{maturity: 'EXPERIMENTAL', scenarios: [{id: 'S2', enabled: true}]}, {maturity: 'approved', scenarios: [{id: 'B1', enabled: true}]}]},
};
const FAM = [
  {key: 'ORB-LONG', name: 'Opening range · LONG', grade: 'SMALL EDGE', badge: {word: 'Small edge'}, result: '+₹410', trades: '88', raw: {recent: {last_60: {expectancy_rs: 220}}}},
  {key: 'VWAP-SHORT', name: 'VWAP · SHORT', grade: 'PROVEN', badge: {word: 'Proven'}, result: '+₹300', trades: '120', raw: {recent: {last_60: {expectancy_rs: -40}}}},
  {key: 'GAP-LONG', name: 'Gap · LONG', grade: 'NO EDGE', badge: {word: 'No edge'}, result: '-₹20', trades: '50', raw: {}},
];
describe('Backtest: winning now', () => {
  it('shows the options lane under the stress model, the newest result once', () => {
    const rows = stressRows(STRATEGIES);
    expect(rows).toHaveLength(1);
    expect(rows[0]).toMatchObject({label: 'Options lane · Router plan', value: 'Loses under stress', level: 'act', wins: false});
    expect(rows[0].sentence).toMatch(/746 trades/);
  });
  it('splits the edges by their last 60 sessions and lists the experimental scenarios', () => {
    expect(edgeRows(FAM).map(r => [r.label, r.value])).toEqual([['Opening range · LONG', 'Winning now'], ['VWAP · SHORT', 'Edge, not lately']]);
    expect(experimentalRows(STRATEGIES).map(r => [r.label, r.value])).toEqual([['Scenario S2', 'Experimental · on']]);
  });
  it('builds the card: one winning ranks watch (UI spec RR4: research is never act-now); says so when the lane is unread', () => {
    const w = winningNow({rows: FAM, strategies: STRATEGIES});
    expect(w).toMatchObject({winning: 1, chip: '1 winning', urgency: 'watch'});
    expect(w.lines.map(l => l.value).join(' ')).not.toMatch(CODE);
    const unread = winningNow({rows: FAM, strategies: null, strategiesFailed: 'no answer'});
    expect(unread.lines.at(-1)).toMatchObject({label: 'Options lane', value: 'Could not be read'});
    expect(winningCard({rows: FAM, strategies: STRATEGIES, loading: true})).toBeNull();
    expect(winningCard({rows: FAM, strategies: STRATEGIES}).title).toBe('Winning now');
  });
});
