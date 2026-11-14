// T-3451: the nightly CUSUM decay monitor shows on Backtest's research rules: a warned line keeps its tier and says "decay warning" (a
// warning only: it still runs and alerts), and one face row counts the warned lines and the index rules together. Fails on the old code:
// no decay words, no decay row. Fixture data only (SIMULATED).
import {describe, expect, it} from 'vitest';
import {decayRow, researchRulesModel} from '../components/backtesting/research-rules.js';

const decayLine = {state: 'DECAY WARNING', s: 6.3, h: 5, breach_on: '2026-11-10', days: 22, masked: 3, control: 'CONTROL_X'};
const BODY = {research_rules: {state: 'OK', label: 'RESEARCH', session: '2026-11-13', minutes: 1, tries_counted: 10, tier_basis: '',
  rules: [{name: 'R1', title: 'Bull flag', state: 'OK', registered: '2026-11-08',
    tiers: {bull: {tier: 'SMALL EDGE', primary: {n: 300, mean: 0.1, t: 2.4}, forward: {n: 20}, neighbours_positive: '5/7', reasons: [], decay: decayLine},
      bear: {tier: 'NO EDGE', primary: {n: 200, mean: -0.1, t: -1}, forward: {n: 5}, neighbours_positive: '1/7', reasons: [], decay: {state: 'OK'}}}}],
  fired: [], decay: {session: '2026-11-13', masked_days: 41, portfolio: {state: 'OK', lines: 4}}}};

describe('T-3451 decay warning', () => {
  it('a warned line keeps its tier, says decay warning and that nothing is switched off', () => {
    const v = researchRulesModel(BODY);
    const bull = v.rows.find(r => r.key === 'rr-R1-bull');
    expect(bull).toMatchObject({tier: 'SMALL EDGE', value: 'Small edge · decay warning', level: 'watch', decay: 'DECAY WARNING'});
    expect(bull.sentence).toMatch(/since 2026-11-10/);
    expect(bull.sentence).toMatch(/still runs and still alerts/);
    expect(v.rows.find(r => r.key === 'rr-R1-bear').value).toBe('No edge');
  });

  it('one face row counts the warned lines and the index rules together', () => {
    const v = researchRulesModel(BODY);
    expect(v.decay).toMatchObject({label: 'Decay check', value: '1 line warned', level: 'watch'});
    expect(v.decay.sentence).toMatch(/nothing is switched off/);
    expect(decayRow({}, []).value).toBe('Not run yet');
  });
});
