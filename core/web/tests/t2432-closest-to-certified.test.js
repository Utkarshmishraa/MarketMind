// T-2432 (owner 30 Oct): the "closest to certified" card model. Fixture answer (PAPER-SIMULATED figures), no clock.
// Behaviour only: the server's order is kept, each missed check reads in plain words with its shortfall, unknown stays
// unknown, no internal codes on screen.
import {describe, expect, it} from 'vitest';
import {checkText, closestView} from '../components/backtesting/backtest-screens';

const check = (id, label, kind, have, need, extra = {}) => ({id, label, kind, have, need, short: have === null ? null : Math.abs(need - have), ...extra});
const BODY = {closest_to_certified: {
  state: 'OK', current: true, basis: 'Research on modelled replay trades (PAPER-SIMULATED).',
  thresholds: {trades: 200, sessions: 40, t_stat: 3, fdr_q: 0.1, holdout_trades: 60},
  cells: [
    {rank: 1, family: 'STAGED_BREAKOUT', side: 'CE', layer: 'REAL_OPTION|minute', evidence: 'REAL_OPTION', status: 'DEVELOPMENT_FAIL', failing: 1,
      checks: [check('t_stat', 'Day-by-day t-score', 'number', 2.5, 3)]},
    {rank: 2, family: 'STAGED_BREAKDOWN', side: 'PE', layer: 'REAL_OPTION|minute', evidence: 'REAL_OPTION', status: 'DEVELOPMENT_FAIL', failing: 3,
      checks: [check('trades', 'Trades', 'count', 80, 200), check('sessions', 'Trading days', 'count', 20, 40),
        check('expectancy', 'Average trade after costs', 'rupees', -5, 0)]},
    {rank: 3, family: 'STAGED_BREAKDOWN', side: 'CE', layer: 'REAL_OPTION|minute', evidence: 'REAL_OPTION', status: 'PENDING_HOLDOUT_SAMPLE', failing: 1,
      checks: [check('holdout_trades', 'Holdout trades', 'count', 45, 60)]},
  ]}};

describe('closestView', () => {
  it('keeps the server order and says what each cell still misses, in plain words', () => {
    const v = closestView(BODY);
    expect(v.state).toBe('ok');
    expect(v.rows.map(r => r.rank)).toEqual([1, 2, 3]);
    expect(v.rows[0].checks[0].text).toBe('2.5 of 3 needed (0.5 short)');
    expect(v.rows[1].checks.map(c => c.text)).toEqual(['80 of 200 needed (120 short)', '20 of 40 needed (20 short)',
      '−₹5 per trade, needs ₹0 or more']);
    expect(v.rows[1].misses).toBe('3 tests to pass');
    expect(v.rows[2].stage).toMatch(/waiting for enough holdout trades/);
    expect(v.bar).toBe('Passing all tests needs 200 trades, 40 trading days, a day-by-day t-score of 3, the false-discovery test at 0.1 and 60 holdout trades.');
  });

  it('shows no internal codes and carries the paper label basis', () => {
    const v = closestView(BODY);
    const text = JSON.stringify(v.rows.map(({key, checks, ...shown}) => ({...shown, checks: checks.map(({label, text}) => ({label, text}))})));
    expect(text).not.toMatch(/DEVELOPMENT_FAIL|PENDING_HOLDOUT|REAL_OPTION|T_STAT|_/);
    expect(v.basis).toMatch(/PAPER-SIMULATED/);
  });

  it('limits the list and counts the rest', () => {
    const v = closestView(BODY, 2);
    expect(v.rows).toHaveLength(2);
    expect(v.more).toBe(1);
  });

  it('states unavailable, empty, missing and older-rules answers instead of guessing', () => {
    expect(closestView({}).state).toBe('missing');
    expect(closestView({closest_to_certified: {state: 'UNAVAILABLE', reason: 'no certification report found', cells: []}}))
      .toMatchObject({state: 'na', reason: 'no certification report found'});
    expect(closestView({closest_to_certified: {state: 'EMPTY', cells: []}})).toMatchObject({state: 'empty', why: null});
    // live 1 Nov: an empty list says why nothing can pass (every candidate an unproven idea type), not "none waiting"
    const why = 'none of the 8 candidate cells can be certified now: 8 idea type not yet backed by published research';
    expect(closestView({closest_to_certified: {state: 'EMPTY', reason: why, cells: []}}).why).toBe(why);
    expect(closestView({closest_to_certified: {...BODY.closest_to_certified, current: false}}).old).toMatch(/older rules/);
  });

  it('an unmeasurable check reads its detail, never a zero', () => {
    expect(checkText(check('regime', 'Market-type check', 'text', null, null, {detail: 'RANGE: mean session R -0.2'}))).toBe('RANGE: mean session R -0.2');
    expect(checkText(check('t_stat', 'Day-by-day t-score', 'number', null, 3))).toBe('cannot be measured yet');
  });
});
