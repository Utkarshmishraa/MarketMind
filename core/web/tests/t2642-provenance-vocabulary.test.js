// T-2642 (owner mandate Part 8): one provenance vocabulary on every card that shows numbers, and one idea-type lifecycle
// (from the server) on the Backtest page and in the Desk card's evidence. Fails on the old code: there was no
// vocabulary (each page had its own 'PAPER / SIMULATED' / 'REPLAY' / 'real option prices' copy) and no stage line.
// SIMULATED inputs, no clock, no fetch.
import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';
import {PROVENANCE, PROVENANCE_LABELS, countsAsPaperProof, provenanceKey, provenanceLabel, provenanceTable} from '../lib/ui-core/provenance.js';
import {simulationLabel} from '../components/paper-ledger/model.js';
import {OUTSIDE_LABEL} from '../components/paper-ledger/outside-calls.js';
import {LADDER, stageLineOf, stagesModel} from '../components/backtesting/idea-type-stages.js';
import {replayNote} from '../components/chart/display.js';

const require = createRequire(import.meta.url);

describe('T-2642 the one provenance vocabulary', () => {
  it('has exactly the six labels', () => {
    expect(PROVENANCE_LABELS).toEqual(['REAL LIVE MARKET DATA', 'REAL HISTORICAL MARKET DATA', 'MODELLED / SYNTHETIC',
      'HISTORICAL REPLAY', 'TEST FIXTURE / DEMO', 'LIVE-DATA PAPER OUTCOME']);
  });
  it('maps every existing label onto it', () => {
    const existing = [['REAL_OPTION', 'backtest'], ['REAL_OPTION|minute', 'backtest'], ['MODELLED|5minute', 'backtest'],
      ['MODELLED', 'paper'], ['EQUITY', 'paper'], ['REPLAY', 'paper'], ['TEST', 'paper'], ['LIVE', 'paper'], ['LIVE', 'market'],
      ['SIMULATED', 'paper'], ['DEMO', 'market'], ['PAPER / SIMULATED', 'paper'], ['REPLAY / SIMULATED', 'paper'],
      ['TEST / HISTORICAL REPLAY', 'market'], ['TEST / HISTORICAL REPLAY (SIMULATED)', 'market'], ['TEST DATA (SIMULATED)', 'market'],
      ['TEST DATA', 'market'], ['RESEARCH / SIMULATED', 'backtest'], ['OUTSIDE CALL / PAPER / SIMULATED', 'paper'],
      ['PAPER · not your trade', 'paper'], ['MODELLED_BACKTEST', 'backtest'], ['PAPER_LIVE', 'paper']];
    for (const [raw, ctx] of existing) expect(provenanceKey(raw, ctx), `${raw} (${ctx})`).not.toBeNull();
    expect(provenanceLabel('REAL_OPTION', 'backtest')).toBe(PROVENANCE.REAL_HISTORICAL);
    expect(provenanceLabel('REAL_OPTION', 'paper')).toBe(PROVENANCE.PAPER_OUTCOME);
    expect(provenanceLabel('LIVE', 'market')).toBe(PROVENANCE.REAL_LIVE);
    expect(provenanceLabel('DEMO', 'market')).toBe(PROVENANCE.TEST);
    expect(provenanceLabel('HISTORICAL REPLAY', 'paper')).toBe(PROVENANCE.REPLAY);   // a vocabulary label is itself
    expect(provenanceLabel('SOMETHING_NEW', 'paper')).toBe(PROVENANCE.MODELLED);    // unknown: never passed off as real
    for (const ctx of Object.keys(provenanceTable())) {
      for (const label of Object.values(provenanceTable()[ctx])) expect(PROVENANCE_LABELS).toContain(label);
    }
  });
  it('MODELLED never counts as paper proof', () => {
    expect(PROVENANCE_LABELS.filter(countsAsPaperProof)).toEqual([PROVENANCE.PAPER_OUTCOME]);
    expect(countsAsPaperProof(provenanceLabel('MODELLED', 'paper'))).toBe(false);
    expect(countsAsPaperProof(provenanceLabel('MODELLED_BACKTEST', 'backtest'))).toBe(false);
  });
  it('the old copies now read the vocabulary', () => {
    expect(simulationLabel('LIVE')).toBe('LIVE-DATA PAPER OUTCOME');
    expect(simulationLabel('REPLAY')).toBe('HISTORICAL REPLAY');
    expect(OUTSIDE_LABEL).toBe('OUTSIDE CALL · LIVE-DATA PAPER OUTCOME');
    expect(replayNote({at: 1762248780, what: 'ENTRY', symbol: 'INFY', contract: null})).toMatch(/^HISTORICAL REPLAY · /);
    const R = require('../lib/desk-logic/desk-review.js');
    expect(R.testDayBanner({session: '2026-11-03'}, Date.parse('2026-11-03T04:00:00Z'))).toContain('(HISTORICAL REPLAY)');
  });
});

const STAGES = {
  'STAGED_BREAKOUT|BUY|OPTION': {type: ['STAGED_BREAKOUT', 'BUY', 'OPTION'], state: 'PAPER TESTING', text: 'Paper testing: 23 of 30 ideas, -Rs 180 avg'},
  'SWING|SELL|EQUITY': {type: ['SWING', 'SELL', 'EQUITY'], state: 'READY FOR USER REVIEW', text: 'Ready for your review: proven on paper (41 ideas, Rs 120 avg), backtest certified, awaiting the owner\'s approval'},
};

describe('T-2642 idea-type lifecycle (server states shown as they are)', () => {
  it('the Backtest card lists each type with its stage, furthest first', () => {
    const v = stagesModel({ladder: LADDER, rule: 'Each stage needs the one before it.', types: [...Object.values(STAGES),
      {type: ['X', 'BUY', 'OPTION'], label: 'X (option buy)', state: null, text: 'Stage unknown: the paper record could not be read'},
      {type: ['W', 'BUY', 'OPTION'], label: 'W (option buy)', state: 'WATCH', text: 'Watch: paper record not positive (412 ideas, -Rs 210 avg)'}]});
    expect(v.state).toBe('ok');
    expect(v.rows.map(r => [r.key, r.value, r.level])).toEqual([
      ['W|BUY|OPTION', 'Watch', 'watch'], ['SWING|SELL|EQUITY', 'Ready for review', 'act'],
      ['STAGED_BREAKOUT|BUY|OPTION', 'Paper testing', 'info'], ['X|BUY|OPTION', 'Unknown', 'unknown']]);
    expect(v.rows[2].sentence).toBe('Paper testing: 23 of 30 ideas, -Rs 180 avg');
    expect(stagesModel(null, true).state).toBe('na');
    expect(stagesModel({types: []}).state).toBe('empty');
  });
  it('the Desk card evidence names its own type\'s stage', () => {
    const card = {payload: {family: 'STAGED_BREAKOUT', kind: 'OPTION'}, idea: {}};   // side absent: BUY, as the ledger keys it
    expect(stageLineOf(card, STAGES)).toEqual({text: 'Paper testing: 23 of 30 ideas, -Rs 180 avg', state: 'PAPER TESTING'});
    expect(stageLineOf({payload: {family: 'OTHER', kind: 'OPTION'}}, STAGES)).toBeNull();
    expect(stageLineOf(card, undefined)).toBeNull();   // no server answer: no line is invented
  });
});
