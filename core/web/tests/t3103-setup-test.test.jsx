import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {compareCard, resultCards, runRow} from '../components/backtesting/SetupTest.jsx';
import {PAGE_TABS} from '../components/shell/nav.js';
import {figureText, getAt, heldWords, inUse, lineFacts, loosePlaces, numberOf, problemFor, readAnswer, rupeeText, setAt} from '../components/backtesting/setup-test.js';

// T-3103 (owner 6 Nov 2026): Backtest > Test a setup. SIMULATED fixtures, behaviour only. Fails on the old code: no tab, no
// form values, no result cards.
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ');
const line = {ideas: 5, priced: 2, sessions: 2, t1: 1, t2: 1, t3: 0, stopped: 1, mean_r: -0.5, rs_per_lot: -2000, stress_r: -0.7, stress_rs_per_lot: -2600, ci95: [-1.2, 0.4]};
const VIEW = {
  top_line: '5 of 143 ideas qualified; 2 have a result', from: '2026-10-15', to: '2026-11-06', sessions: 16,
  verdict: {word: 'Not proven', why: '2 of 30 paper ideas.'}, does_not_change_alerts: 'This does not change your alerts.', tries: {total: 58, added: 1},
  warnings: ['Exploratory: chosen after seeing 2026-11-06.', 'Paper fills on real recorded option prices.'],
  groups: [{key: 'qualifies', label: 'Qualified', ...line}, {key: 'fails', label: 'Did not qualify', ...line, priced: 0}],
  todays_rules: line, stocks: {ideas: 0, priced: 0}, sides: [{key: 'CE', label: 'Calls (CE)', ...line}, {key: 'PE', label: 'Puts (PE)', ...line}],
  kinds: [{key: 'index', label: 'Index options', ...line}, {key: 'stock', label: 'Stock options', ...line}],
  robust: {best_day: '2026-11-06', without_best_day: line, without_best_idea: line, without_chosen_day: line, chosen_day: '2026-11-06'},
  random: {picked_mean_r: 0.1, random_mean_r: -0.2, share_at_least: 0.11},
  conditions: [{label: 'Moving average crossover', stopped: 120, alone: 40, passed: 3, no_data: 0}],
  ideas: [{id: 'a', idea: 'GLENMARK NOV 2560 CE', session: '2026-11-06', time: '10:00', has_result: true, net_r: 2.45, net_rs: 32829, outcome: 'Target 3 hit', note: 'paper result as recorded'},
    {id: 'b', idea: 'HAVELLS NOV 1500 CE', session: '2026-11-06', time: '11:00', has_result: false, net_r: null, net_rs: null, outcome: 'No result: never entered', note: ''}],
  ideas_not_shown: 3,
  winners: {day: '2026-11-06', in_range: true, rows: [{idea: 'GLENMARK NOV 2560 CE', caught: true, time: '10:00', net_r: 2.45, net_rs: 32829}, {idea: 'NIFTY 24500 CE', caught: false, time: '10:29', net_r: 2.4, net_rs: 12545, stopped_by: ['Large volume'], no_data: []}]},
  nearby: [{settings: 'slow average 21, volume 1.5 times', yours: false, mean_r: 0.3, qualify: 4, priced: 2, stress_r: 0.1, ci95: null}],
};
const page = view => text(renderToStaticMarkup(<>{resultCards(view).map(c => <section key={c.id}><h2>{c.title}</h2>{c.chip}{c.body}</section>)}</>));

describe('the result reads top down in plain words', () => {
  it('leads with the top line, the verdict and what this does not do, with the count of tries', () => {
    const cards = resultCards(VIEW);
    expect(cards[0].id).toBe('answer');
    const face = page(VIEW);
    expect(face).toContain('5 of 143 ideas qualified; 2 have a result');
    expect(face).toContain('Not proven');
    expect(face).toContain('This does not change your alerts.');
    expect(face).toContain('58 tries');
    expect(face).toContain('Exploratory');
  });

  it('shows the groups apart, CE and PE, index and stock, and without its best', () => {
    const face = page(VIEW);
    for (const word of ['Qualified', 'Did not qualify', 'Calls (CE)', 'Puts (PE)', 'Index options', 'Stock options', 'Without the best day (2026-11-06)', 'Without the best idea']) expect(face).toContain(word);
    expect(face).toContain('−₹2,000');
    expect(face).toContain('After realistic spread');
    expect(face).toContain('−0.70 R');
  });

  it('an idea that never entered says no result, and the rest not listed are counted', () => {
    const face = page(VIEW);
    expect(face).toContain('No result: never entered');
    expect(face).toContain('And 3 more, not listed.');
    expect(face).toContain('+2.45 R');
  });

  it('names the winners caught and missed, and says when the day is outside the dates', () => {
    const face = page(VIEW);
    expect(face).toContain('Caught');
    expect(face).toContain('Missed');
    expect(face).toContain('Stopped by Large volume');
    expect(page({...VIEW, winners: {day: '2026-11-06', in_range: false, rows: []}})).toContain('These dates do not include that day.');
  });

  it('warns that the top nearby row is the luckiest, and has no nearby card without a grid', () => {
    expect(page(VIEW)).toContain('luckiest');
    expect(resultCards({...VIEW, nearby: []}).map(c => c.id)).not.toContain('nearby');
  });
});

describe('the form values', () => {
  it('changes a copy, never the starting values', () => {
    const start = {ema: {fast: 9}};
    expect(setAt(start, 'ema.fast', 5).ema.fast).toBe(5);
    expect(getAt(start, 'ema.fast')).toBe(9);
  });

  it('an empty box stays empty so the server names it, never a zero', () => {
    expect(numberOf('')).toBeNull();
    expect(numberOf('2.5')).toBe(2.5);
  });

  it('a field whose switch is off reads as not in use', () => {
    const field = {path: 'extras.adx.min', needs: 'extras.adx.enabled'};
    expect(inUse(field, {extras: {adx: {enabled: false}}})).toBe(false);
    expect(inUse(field, {extras: {adx: {enabled: true}}})).toBe(true);
  });

  it('reads every problem at once, and a refusal in words', async () => {
    const reply = (status, body) => ({ok: status < 300, status, json: async () => body});
    const bad = await readAnswer(reply(422, {detail: {message: 'Fix the marked settings.', problems: [{path: 'ema.fast', label: 'Fast average', text: 'a whole number'}, {path: 'date_from', label: 'From date', text: 'a date'}]}}));
    expect(bad.ok).toBe(false);
    expect(problemFor(bad.problems, 'ema.fast').text).toBe('a whole number');
    expect(bad.problems).toHaveLength(2);
    expect((await readAnswer(reply(423, {detail: 'Runs are held'}))).message).toBe('Runs are held');
    expect((await readAnswer({ok: false, status: 500, json: async () => { throw new Error('no body'); }})).message).toBe('HTTP 500');
  });

  it('a problem no field shows is still said', () => {
    const groups = [{fields: [{path: 'ema.fast'}]}];
    expect(loosePlaces([{path: 'ema.fast'}, {path: 'extras.time_window'}, {path: 'date_to'}], groups)).toEqual([{path: 'extras.time_window'}]);
  });

  it('says why a run is held in session, and nothing off-market', () => {
    expect(heldWords({held: true, start: '08:15', end: '15:45'})).toContain('heavy work');
    expect(heldWords({held: false})).toBe('');
  });
});

describe('figures', () => {
  it('uses the shared money format and says no result, never a zero', () => {
    expect(rupeeText(null)).toBe('no result');
    expect(rupeeText(-2000)).toBe('−₹2,000');
    expect(figureText(null, 'r')).toBe('no result');
    expect(figureText(0.5, 'r')).toBe('+0.50 R');
  });

  it('a group with no result shows only its counts', () => {
    expect(lineFacts({ideas: 3, priced: 0}).map(f => f.key)).toEqual(['ideas', 'priced']);
  });
});

describe('runs and compare', () => {
  it('a run says its state and its reason', () => {
    const row = run => text(renderToStaticMarkup(<ul>{runRow(run)}</ul>));
    expect(row({run_id: 'S1', state: 'QUEUED', from: '2026-10-15', to: '2026-11-06'})).toContain('Queued');
    expect(row({run_id: 'S1', state: 'RUNNING', from: 'a', to: 'b'})).toContain('Running');
    expect(row({run_id: 'S1', state: 'FAILED', from: 'a', to: 'b', error: 'no paper ledger'})).toContain('no paper ledger');
    expect(row({run_id: 'S1', state: 'REFUSED', from: 'a', to: 'b', error: 'Runs are held'})).toContain('Refused');
  });

  it('compare shows what changed and each figure in its format', () => {
    const face = text(renderToStaticMarkup(compareCard({note: 'Two tries: a better figure may be luck.', same_setup: false,
      changed: [{label: 'Volume at least (times usual)', a: '1.5', b: '2'}],
      figures: [{label: 'Net per trade (R)', a: 0.5, b: -0.2, kind: 'r'}, {label: 'Net per trade (₹, one lot)', a: 500, b: null, kind: 'rupees'}]})));
    expect(face).toContain('Volume at least (times usual) 1.5 2');
    expect(face).toContain('+0.50 R −0.20 R');
    expect(face).toContain('no result');
    expect(face).toContain('luck');
  });
});

describe('the tab', () => {
  it('sits on the Backtest header', () => {
    expect(PAGE_TABS.backtest.map(t => t.label)).toContain('Test a setup');
    expect(PAGE_TABS.backtest.find(t => t.label === 'Test a setup').href).toBe('/backtesting?tab=setup-test');
  });
});
