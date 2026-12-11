// T-2642 (owner mandate Part 8): one provenance vocabulary on every card that shows numbers, and one idea-type lifecycle
// (from the server) on the Backtest page and in the Desk card's evidence. Fails on the old code: there was no
// vocabulary (each page had its own 'PAPER / SIMULATED' / 'REPLAY' / 'real option prices' copy) and no stage line.
// SIMULATED inputs, no clock, no fetch.
import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';
import {PROVENANCE, PROVENANCE_LABELS, countsAsPaperProof, provenanceKey, provenanceLabel, provenanceTable} from '../lib/ui-core/provenance.js';
import {simulationLabel} from '../components/paper-ledger/model.js';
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
      ['TEST DATA', 'market'], ['RESEARCH / SIMULATED', 'backtest'],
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
    expect(replayNote({at: 1762248780, what: 'ENTRY', symbol: 'INFY', contract: null})).toMatch(/^HISTORICAL REPLAY · /);
  });
});

const STAGES = {
  'STAGED_BREAKOUT|BUY|OPTION': {type: ['STAGED_BREAKOUT', 'BUY', 'OPTION'], state: 'PAPER TESTING', text: 'Paper testing: 23 of 30 ideas, -Rs 180 avg'},
  'SWING|SELL|EQUITY': {type: ['SWING', 'SELL', 'EQUITY'], state: 'READY FOR USER REVIEW', text: 'Ready for your review: 41 paper ideas, +0.12 R, +Rs 120 avg, backtest certified, awaiting the owner\'s approval'},
};
