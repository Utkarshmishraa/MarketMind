// @vitest-environment node
// T-3242 (owner 8 Nov 2026: "far too much text"; "move the approved and live ones to the top and keep the priority"): the
// Backtest > My strategies cards come live with an edge first, then by grade and evidence; each face is a headline, badges
// and a few numbers, every sentence (cautions included) behind Details; the day card folds its contract list. Fails on the
// old code: no order (the server's order), every sentence and each contract on the face. SIMULATED data; behaviour, no pixels.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {myStrategyOrder, neededTrades, strategyFace, strategyWarnings} from '../components/backtesting/my-strategy-model.js';
import {myStrategyCardList} from '../components/backtesting/MyStrategyCards.jsx';

const FWD = 'Going forward: 0 trades with a recorded quote; 30 are needed before that record can move the grade.';
const row = (id, over = {}) => ({id, name: `Setup ${id}`, family: `MY_${id}`, enabled: true, grade: 'NO EDGE', grade_word: 'No edge yet',
  grade_label: `No edge yet: a long sentence about ${id}`, grade_forward: FWD, direction: 'breakout', universe: 'index', live_note: '',
  weight: 'Lost after time decay', watchlist: null, timeframe_minutes: 45, average: 'EMA', fast: 9, slow: 20,
  evidence: 'exploratory tuned, did not beat the luck test', backtest: {}, forward: null, today: 0, ...over});
// the server's order: off first, then no edge, then the edges, as the API sends them
const ROWS = [
  row('off', {enabled: false, grade: 'SMALL EDGE'}),
  row('weak', {backtest: {net_r: -0.025, trades: 10649}}),
  row('strong', {backtest: {net_r: 0.516, trades: 184}}),
  row('small', {grade: 'SMALL EDGE', evidence: 'Modelled premium'}),
  row('proven', {grade: 'PROVEN', evidence: 'Measured'}),
  row('ungraded', {grade: undefined}),
];
const ids = list => list.map(s => s.id);
const text = node => renderToStaticMarkup(node);
const face = html => html.split('<details')[0];

describe('the order', () => {
  it('puts live alerts first, then Proven, Small edge, No edge yet, ungraded, then the rest', () => {
    expect(ids(myStrategyOrder(ROWS))).toEqual(['proven', 'small', 'strong', 'weak', 'ungraded', 'off']);
    expect(ids(ROWS)[0]).toBe('off');   // the input is left as it was
  });
  it('inside a group, more live trades first, then the higher backtest result, then more backtest trades', () => {
    const g = [row('a', {backtest: {net_r: 0.1, trades: 50}}), row('b', {backtest: {net_r: 0.1, trades: 90}}),
      row('c', {forward: {trades: 3}, backtest: {net_r: -0.2, trades: 10}}), row('d'), row('e', {backtest: {net_r: 0.3, trades: 5}})];
    expect(ids(myStrategyOrder(g))).toEqual(['c', 'e', 'b', 'a', 'd']);
  });
  it('the page shows the live setups with an edge, then the day card, then the others', () => {
    const cards = myStrategyCardList({line: 'My strategy, not proven', strategies: ROWS}, {session: null});
    expect(cards.map(c => c.id)).toEqual(['my-strategy-proven', 'my-strategy-small', 'my-strategies-day',
      'my-strategy-strong', 'my-strategy-weak', 'my-strategy-ungraded', 'my-strategy-off']);
    expect(myStrategyCardList(null, null)).toEqual([]);
  });
});

describe('a card face', () => {
  const s = row('x', {name: 'Stock breakout, DEMA 9/20', watchlist: ['SBIN'], live_note: 'Without the expiry filter',
    backtest: {net_r: -0.025, trades: 10649, after_decay_r: -0.074}, today: 2});
  it('is a headline with the timeframe, the alert state, a short grade badge and the cautions', () => {
    const f = strategyFace(s);
    expect(f.headline).toBe('Stock breakout, DEMA 9/20 · 45 min');
    expect(strategyFace(row('y', {name: 'BANKNIFTY, 15 min', timeframe_minutes: 15})).headline).toBe('BANKNIFTY, 15 min');
    expect(f.grade.word).toBe('No edge yet');
    expect(f.warnings).toEqual(['Picked after the test', 'Exploratory', 'Not as tested']);
    expect(strategyWarnings(row('z', {grade: undefined, watchlist: [], evidence: 'Measured'}))).toEqual(['Not proven', 'Fires nothing']);
  });
  it('has the key numbers only', () => {
    expect(strategyFace(s).facts.map(x => [x.label, x.value])).toEqual([
      ['Backtest, a trade after costs', '−0.025 R'], ['Backtest trades', '10649'], ['Live trades', '0 of 30 needed'], ['Ideas today', '2']]);
    expect(strategyFace(row('f', {forward: {trades: 4, mean_net_r: -0.1}})).facts.map(x => x.value)).toEqual(['4 of 30 needed, −0.100 R', '0']);
    expect(neededTrades(row('n', {grade_forward: ''}))).toBeNull();
  });
  it('T-3205: shows the tilt by market type in a few words, its numbers and basis behind Details', () => {
    const tilt = {label: 'UNCALIBRATED', basis: 'By market type, UNCALIBRATED: a label, never a gate.',
      line: 'By market type (UNCALIBRATED, a label): up: holds up (backtest +0.159 % on 95, t 2.5; live none yet).',
      cells: [{market: 'up', tilt: 'holds up'}, {market: 'sideways', tilt: 'not clear'}, {market: 'down', tilt: 'loses'}]};
    const t = row('m', {market_tilt: tilt});
    expect(strategyFace(t).facts.at(-1)).toEqual({key: 'market', label: 'By market type (uncalibrated)', value: 'up holds up · sideways not clear · down loses'});
    const html = text(myStrategyCardList({line: 'L', strategies: [t]}, null).find(c => c.id === 'my-strategy-m').body);
    expect(face(html)).not.toContain('backtest +0.159');
    expect(html.split('<details')[1]).toContain('never a gate');
  });
  it('folds every sentence behind Details, the honest labels included', () => {
    const card = myStrategyCardList({line: 'My strategy, not proven: its grade says what the evidence found', strategies: [s]}, null)
      .find(c => c.id === 'my-strategy-x');
    const html = text(card.body);
    expect(face(html)).not.toContain('selection bias');
    expect(face(html)).not.toContain('a long sentence');
    expect(face(html)).not.toContain('Weight:');
    expect(face(html)).toContain('Picked after the test');
    expect(face(html)).toContain('No edge yet');
    expect(html).toContain('<summary>Details</summary>');
    for (const words of ['not proven', 'selection bias', 'a long sentence about x', 'Weight: Lost after time decay.', 'Without the expiry filter.', 'exploratory tuned'])
      expect(html.split('<details')[1]).toContain(words);
    expect(card.title).toBe('Stock breakout, DEMA 9/20 · 45 min');
    expect(text(card.chip)).toContain('Live alerts on');
    expect(card.urgency).toBe('watch');
  });
});

describe('the day card', () => {
  const sig = n => ({tradingsymbol: `SIMCO26NOV${n}PE`, symbol: 'SIMCO', entry: 100, exit: 112, exit_at: '2026-11-06T13:05:00+05:30', taken: false, owner: []});
  const side = {trades: 50, win_pct: 42, mean_net_r: 0.025, net_rupees_1_lot: 18251, label: 'Paper'};
  const day = {session: '2026-11-06', sides: {my_strategies: {trades: 0, label: 'Paper'}, system: side, owner: {trades: 10, net_rupees: 24328, label: 'Real fills'}},
    caught_only_by: {my_strategies: [], system: ['AAA26NOV100CE', 'BBB26NOV200PE'], owner: []}, overlap: {},
    strategies: [{name: 'A', signals: [sig(1000), sig(1010)], taken: 1, missed: 1}], owner_not_signalled: [{tradingsymbol: 'CCC26NOV300CE'}]};
  it('shows the sides as short numbers and folds the contracts', () => {
    const card = myStrategyCardList({line: 'x', strategies: []}, day).find(c => c.id === 'my-strategies-day');
    const html = text(card.body);
    expect(face(html)).toContain('50 trades, +₹18,251');
    expect(face(html)).toContain('10 trades, +₹24,328');
    expect(face(html)).toContain('2, you took 1');
    for (const contract of ['AAA26NOV100CE', 'CCC26NOV300CE', 'SIMCO · PE']) {
      expect(face(html)).not.toContain(contract);
      expect(html.split('<details')[1]).toContain(contract);
    }
  });
  it('says plainly when there is no session yet', () => {
    const html = text(myStrategyCardList({line: 'x', strategies: []}, {session: null})[0].body);
    expect(html).toContain('First comparison');
    expect(html).not.toContain('<details');
  });
});
