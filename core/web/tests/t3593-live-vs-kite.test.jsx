// T-3593: the Research rules card's face says, per live stock family, how often the trigger fired on the live tick bars
// against Kite's candles (the nightly bar_parity job), or why it has not been checked. Fixed data; no network.
import {describe, expect, it} from 'vitest';
import {liveVsKiteRow} from '../components/backtesting/ResearchRulesCard.jsx';

const BLOCK = {state: 'OK', sessions: ['2026-11-12', '2026-11-13'], families: {
  S01_ORB: {title: 'Opening-range breakout', fired_live: 5, fires_on_kite: 4, both: 3, agreement: 0.5},
  SCANNER_ORB: {title: 'Scanner opening-range tag', fired_live: 10, fires_on_kite: 10, both: 10, agreement: 1},
}};

describe('liveVsKiteRow', () => {
  it('names each family with fired live, fires on Kite bars and the agreement, and flags a low one', () => {
    const row = liveVsKiteRow(BLOCK);
    expect(row.value).toBe('50% lowest agreement');
    expect(row.level).toBe('watch');
    expect(row.sentence).toContain('Opening-range breakout: fired live 5, fires on Kite bars 4, both 3 (50% agree)');
    expect(row.sentence).toContain('last 2 sessions');
  });

  it('says why when the night has not run', () => {
    const row = liveVsKiteRow({state: 'UNAVAILABLE', reason: 'the live-vs-Kite bar check has not run yet (nightly job bar_parity)'});
    expect(row.value).toBe('Not checked yet');
    expect(row.sentence).toContain('bar_parity');
    expect(liveVsKiteRow(undefined).value).toBe('Not checked yet');
  });
});
