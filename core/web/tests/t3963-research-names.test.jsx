// T-3963, the Research remainder (click audit 17 Nov, seen again live 19 Nov 2026): family keys and raw contract codes
// on Research. Details listed 'Trial nifty orb60 (option buy)' and 'Trial banknifty st30 CE · 0 tried'; the Paper
// scorecard's 'By scenario' named two groups 'Scenario'; Performance by idea type read 'staged breakout · buy · option';
// 'Details and every contract' was a wall of Kite codes ('ADANIPORTS26NOV1880PE, ...'). Behaviour on SIMULATED served
// shapes. Fails on the old code: every expectation below.
import {describe, expect, it} from 'vitest';
import {stageLabel, stagesModel} from '../components/backtesting/idea-type-stages.js';
import {typeName} from '../components/backtesting/research-loop.js';
import {scorecardView} from '../components/paper-ledger/scorecard.js';
import {typeRows, typeTitle} from '../components/paper-ledger/performance-model.js';
import {contractName, dayLines} from '../components/backtesting/MyStrategyCards.jsx';

describe('Details: an idea type by its plain name', () => {
  it('a trial family key is named, its segment kept', () => {
    expect(stageLabel('Trial nifty orb60 (option buy)')).toBe('NIFTY 60-min opening range (trial, option buy)');
    expect(stageLabel('Trial banknifty st30 (option buy)')).toBe('BANKNIFTY Supertrend 30 min (trial, option buy)');
    expect(stageLabel('Intraday 44ema pullback (option buy)')).toBe('44 EMA pullback (intraday) (option buy)');
    expect(stageLabel('Breakout (equity buy)')).toBe('Breakout (equity buy)');
    const rows = stagesModel({types: [{type: ['TRIAL_NIFTY_ORB60', 'BUY', 'OPTION'], label: 'Trial nifty orb60 (option buy)', state: 'PAPER TESTING', text: 'x'}]}).rows;
    expect(rows[0].label).not.toMatch(/orb60|Trial nifty/);
  });
  it('the tuning and research-loop rows name the family the same way; a plain family keeps its words', () => {
    expect(typeName('TRIAL_BANKNIFTY_ST30', 'CE')).toBe('BANKNIFTY Supertrend 30 min (trial) CE');   // old: 'Trial banknifty st30 CE'
    expect(typeName('STAGED_BREAKOUT', 'CE')).toBe('Staged breakout CE');
  });
});

describe('Paper scorecard: every group of a split has its own name', () => {
  const block = {alerts: 1, t1: 0, stopped: 0, open: 1};
  const body = {status: 'OK', session: '2026-11-18', totals: block,
    splits: {scenario: {EXPERIMENTAL: block, 'My strategy': block, R: block, 'Range (the live sideways rule)': block}}};
  it('a group that is not a scenario code keeps its words; none is the bare word Scenario', () => {
    const names = scorecardView(body).splits.find(s => s.key === 'scenario').rows.map(r => r.name);
    expect(names).toEqual(['Experimental', 'My strategy', 'Sideways rule', 'Range']);   // old: 'Scenario', 'Scenario', ...
    expect(new Set(names).size).toBe(names.length);
  });
});

describe('Performance by idea type: a row says the type in a trader\'s words', () => {
  it('the family by its name and what was done, never three keys in lower case', () => {
    expect(typeTitle({family: 'STAGED_BREAKOUT', side: 'BUY', kind: 'OPTION'})).toBe('Staged breakout · options bought');
    expect(typeTitle({family: 'TRIAL_NIFTY_ORB60', side: 'SELL', kind: 'EQUITY'})).toBe('NIFTY 60-min opening range (trial) · shares sold');
    expect(typeTitle({family: 'STAGED_BREAKOUT', side: 'BUY'})).toBe('Staged breakout · segment not recorded, bought');
    const rows = typeRows({blocks: {PAPER_LIVE: {by_type: [{family: 'STAGED_BREAKOUT', side: 'BUY', kind: 'OPTION', status: 'OK', closed: 3}]}}});
    expect(rows[0]).toMatchObject({key: 'STAGED_BREAKOUT|BUY|OPTION', title: 'Staged breakout · options bought', params: {family: 'STAGED_BREAKOUT', side: 'BUY', kind: 'OPTION'}});
  });
});

describe('My strategies day: a contract by its short name', () => {
  it('a Kite option code reads as its underlying, month, strike and side; a stock stays', () => {
    expect(contractName('ADANIPORTS26NOV1880PE')).toBe('ADANIPORTS Nov 1880 Put');
    expect(contractName('BAJAJ-AUTO26NOV10700PE')).toBe('BAJAJ-AUTO Nov 10700 Put');
    expect(contractName('NIFTY26N2425200CE')).toBe('NIFTY 24 Nov 25200 Call');
    expect(contractName('RELIANCE')).toBe('RELIANCE');
  });
  it('the day lines carry no raw contract code', () => {
    const day = {session: '2026-11-18', sides: {}, strategies: [], overlap: {my_and_system: ['SBIN26NOV800CE']},
      caught_only_by: {my_strategies: ['ADANIPORTS26NOV1880PE', 'BAJAJ-AUTO26NOV10700PE'], system: [], owner: []}, owner_not_signalled: [{tradingsymbol: 'TCS26NOV3000PE'}]};
    const all = dayLines(day).join(' ');
    expect(all).toContain('Only My strategies caught: ADANIPORTS Nov 1880 Put, BAJAJ-AUTO Nov 10700 Put.');
    expect(all).toContain('On both My strategies and the system: SBIN Nov 800 Call.');
    expect(all).toContain('You took and no setup signalled: TCS Nov 3000 Put.');
    expect(all).not.toMatch(/\d{2}NOV\d+(CE|PE)/);
  });
});
