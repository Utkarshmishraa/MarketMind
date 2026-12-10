// @vitest-environment node
// T-3242 (owner 8 Nov 2026: "far too much text"; "move the approved and live ones to the top and keep the priority"): the
// Research > My strategies cards come live with an edge first, then by grade and evidence; each face is a headline, badges
// and a few numbers, every sentence (cautions included) behind Details; the day card folds its contract list. Fails on the
// old code: no order (the server's order), every sentence and each contract on the face. SIMULATED data; behaviour, no pixels.
// T-3404 (owner 12 Nov 2026: "consolidate similar details into one"): one My strategies card, one table row per setup in that
// order; a row's name opens the setup's whole record (every sentence that sat behind each old card's Details).
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {myStrategyOrder, neededTrades, recordFigures, strategyFace, strategyWarnings, verdictOf} from '../components/backtesting/my-strategy-model.js';
import {MyStrategiesTable, StrategyDetail, dayCard, myStrategiesCard} from '../components/backtesting/MyStrategyCards.jsx';
import {DrawerProvider} from '../components/ui/Drawer.tsx';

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
  it('T-3404: the one card lists every setup as a table row in that order; no setup says what will appear', () => {
    const card = myStrategiesCard({data: {my_strategies: {line: 'My strategy, not proven', strategies: ROWS}}});
    expect(card).toMatchObject({id: 'my-strategies', title: 'What may raise live ideas', lead: true, count: 6, urgency: 'info'});
    const html = text(<DrawerProvider>{card.body}{card.full}</DrawerProvider>);   // UI spec RR9: the first rows on the face, the rest behind more
    expect([...html.matchAll(/data-family="MY_(\w+)"/g)].map(m => m[1])).toEqual(['proven', 'small', 'strong', 'weak', 'ungraded', 'off']);
    expect(text(card.chip)).toContain('5 live · 0 paper only');
    const none = myStrategiesCard({data: {my_strategies: {line: 'x', strategies: []}}});
    expect(text(none.body)).toMatch(/No setup yet: a setup you approve appears here/);
    expect(myStrategiesCard({isError: true, error: new Error('HTTP 503')})).toMatchObject({state: 'na', reason: 'Could not be read: HTTP 503'});
  });
});

describe('a card face', () => {
  const s = row('x', {name: 'Stock breakout, DEMA 9/20', watchlist: ['SBIN'], live_note: 'Without the expiry filter',
    backtest: {net_r: -0.025, trades: 10649, after_decay_r: -0.074}, today: 2});
  it('is a headline with the timeframe, the alert state, a short grade badge and the cautions', () => {
    const f = strategyFace(s);
    expect(f.headline).toBe('Stock breakout, DEMA 9/20 · 45 min');
    expect(strategyFace(row('y', {name: 'BANKNIFTY, 15 min', timeframe_minutes: 15})).headline).toBe('BANKNIFTY, 15 min');
    expect(f.grade.word).toBe('No edge');
    expect(f.warnings).toEqual(['Picked after the test', 'Exploratory', 'Not as tested']);
    expect(strategyWarnings(row('z', {grade: undefined, watchlist: [], evidence: 'Measured'}))).toEqual(['Not proven', 'Fires nothing']);
  });
  it('has the key numbers only', () => {
    expect(strategyFace(s).facts.map(x => [x.label, x.value])).toEqual([
      ['Backtest, a trade after costs', '−0.025 R'], ['Backtest trades', '10,649'], ['Live trades', '0 of 30 needed'], ['Ideas today', '2']]);
    expect(strategyFace(row('f', {forward: {trades: 4, mean_net_r: -0.1}})).facts.map(x => x.value)).toEqual(['4 of 30 needed', '−0.100 R', '0']);
    expect(neededTrades(row('n', {grade_forward: ''}))).toBeNull();
  });
  it('T-3205: shows the tilt by market type in a few words, its numbers and basis behind Details', () => {
    const tilt = {label: 'UNCALIBRATED', basis: 'By market type, UNCALIBRATED: a label, never a gate.',
      line: 'By market type (UNCALIBRATED, a label): up: holds up (backtest +0.159 % on 95, t 2.5; live none yet).',
      cells: [{market: 'up', tilt: 'holds up'}, {market: 'sideways', tilt: 'not clear'}, {market: 'down', tilt: 'loses'}]};
    const t = row('m', {market_tilt: tilt});
    expect(strategyFace(t).facts.at(-1)).toEqual({key: 'market', label: 'By market type (uncalibrated)', value: 'up holds · sideways unclear · down loses'});
    // T-3635: the compact table leaves the tilt to the row's record (its drawer)
    const html = text(<DrawerProvider><MyStrategiesTable list={[t]} line="L" /></DrawerProvider>);
    expect(html).not.toContain('backtest +0.159');
    const record = text(<StrategyDetail s={t} line="L" />);
    expect(record).toContain('up holds · sideways unclear · down loses');
    expect(record).toContain('never a gate');
  });
  it('keeps every sentence in the row\'s record (its drawer), the honest labels included; the row has the short facts', () => {
    const line = 'My strategy, not proven: its grade says what the evidence found';
    const card = myStrategiesCard({data: {my_strategies: {line, strategies: [s]}}});
    const html = text(<DrawerProvider>{card.body}</DrawerProvider>);
    for (const words of ['selection bias', 'a long sentence', 'Weight:']) expect(html).not.toContain(words);
    for (const words of ['Stock breakout, DEMA 9/20 · 45 min', 'Picked after the test', 'No edge', 'not enough sessions', 'aria-haspopup="dialog"']) expect(html).toContain(words);
    const record = text(<StrategyDetail s={s} line={line} />);
    for (const words of ['−0.025 R', '10,649']) expect(record).toContain(words);   // the backtest figures are in the record
    for (const words of ['Live alerts on', 'not proven', 'selection bias', 'a long sentence about x', 'Weight: Lost after time decay.', 'Without the expiry filter.', 'exploratory tuned'])
      expect(record).toContain(words);
    expect(card.urgency).toBe('watch');   // an idea today
  });
});

describe('the day card', () => {
  const sig = n => ({tradingsymbol: `SIMCO26NOV${n}PE`, symbol: 'SIMCO', entry: 100, exit: 112, exit_at: '2026-11-06T13:05:00+05:30', taken: false, owner: []});
  const side = {trades: 50, win_pct: 42, mean_net_r: 0.025, net_rupees_1_lot: 18251, label: 'Paper'};
  const day = {session: '2026-11-06', sides: {my_strategies: {trades: 0, label: 'Paper'}, system: side, owner: {trades: 10, net_rupees: 24328, label: 'Real fills'}},
    caught_only_by: {my_strategies: [], system: ['AAA26NOV100CE', 'BBB26NOV200PE'], owner: []}, overlap: {},
    strategies: [{name: 'A', signals: [sig(1000), sig(1010)], taken: 1, missed: 1}], owner_not_signalled: [{tradingsymbol: 'CCC26NOV300CE'}]};
  it('shows the sides as short numbers and folds the contracts', () => {
    const card = dayCard(day);
    expect(card.title).toBe('The day against your trades, Fri 6 Nov');
    expect(card.chip).toBeUndefined();   // UI spec RR11: no "Owner only" chip
    const html = text(card.body);
    expect(face(html)).toContain('50 trades, +\u2060₹18,251');   // T-3969: the sign joined to its amount
    expect(face(html)).toContain('10 trades, +\u2060₹24,328');
    expect(face(html)).toContain('2, you took 1');
    // T-3963: a contract by its short name, never its raw Kite code
    for (const contract of ['AAA Nov 100 Call', 'BBB Nov 200 Put', 'CCC Nov 300 Call', 'SIMCO · PE']) {
      expect(face(html)).not.toContain(contract);
      expect(html.split('<details')[1]).toContain(contract);
    }
    expect(html).not.toMatch(/[A-Z]26NOV\d+(CE|PE)/);
  });
  it('says plainly when there is no session yet', () => {
    const html = text(dayCard({session: null}).body);
    expect(html).toContain('First comparison');
    expect(html).not.toContain('<details');
  });
});

describe('the verdict table figures (after costs, never a guess)', () => {
  it('uses the live record from 30 results, else the named research run, else says not enough sessions', () => {
    expect(recordFigures({forward: {trades: 40, win_pct: 50, profit_factor: 1.25}, nightly: {n: 900, win_pct: 60}}))
      .toMatchObject({win: '50 %', ratio: '1.00 to 1', pf: '1.25', source: 'live, 40 trades'});
    expect(recordFigures({forward: {trades: 4, win_pct: 75}, nightly: {n: 900, win_pct: 60}}))
      .toMatchObject({win: '60 %', ratio: '1.50 to 1', pf: 'not enough sessions', source: 'research, 900 trades'});
    expect(recordFigures({forward: {trades: 40, win_pct: 50}, nightly: null}).pf).toBe('not read');
    expect(recordFigures({forward: null, nightly: {n: 12, win_pct: 60}})).toMatchObject({win: 'not enough sessions', ratio: 'not enough sessions', pf: 'not enough sessions'});
  });
  it('words the verdict: Proven, Small edge, No edge, else Not enough data', () => {
    expect(['PROVEN', 'SMALL EDGE', 'NO EDGE', null].map(grade => verdictOf({grade}).word)).toEqual(['Proven', 'Small edge', 'No edge', 'Not enough data']);
  });
});

describe('A setup the live edge gate holds to paper says "Paper only" with the reason, never "Alerts on"', () => {
  const WHY = 'No proven edge yet: shown as a paper idea until its record earns a live alert';
  const held = row('held', {paper_only: WHY});
  const switches = {MY_held: {kind: 'strategy', key: 'MY_held', name: 'Setup held', on: true, switch: {name: 'strategy.MY_held'}}};

  it('in the table, in its record and in the card\'s count', () => {
    const table = text(<DrawerProvider><MyStrategiesTable list={[held]} line="L" switches={switches} /></DrawerProvider>);
    expect(table).toContain('Paper only');
    expect(table).toContain(WHY);
    expect(table).not.toMatch(/Alerts on|Live alerts on/);
    expect(table).toContain('aria-label="Setup held: paper only, switch off"');
    const record = text(<StrategyDetail s={held} line="L" />);
    expect(record).toContain('Paper only');
    expect(record).not.toContain('Live alerts on');
    const card = myStrategiesCard({data: {my_strategies: {line: 'x', strategies: [held, row('live', {grade: 'PROVEN'})]}}});
    expect(text(card.chip)).toContain('1 live · 1 paper only');
  });

  it('comes after the setups that may alert, before the ones switched off', () => {
    expect(ids(myStrategyOrder([row('off', {enabled: false}), held, row('live')]))).toEqual(['live', 'held', 'off']);
  });
});
