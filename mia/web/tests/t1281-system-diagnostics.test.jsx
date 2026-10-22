import {describe, expect, it} from 'vitest';
import {evidenceRows, observedLines} from '../components/system/DecisionDiagnostics';

describe('T-1281 diagnostics read model', () => {
  it('shows source signal evidence fields without deriving values', () => {
    expect(evidenceRows({signals: {signals: [{signal_id: 's1', bar_open: '2026-10-22T03:30:00Z', symbol: 'INFY', side: 'BUY', status: 'OBSERVED', trigger_close: 1700, invalidation: 1688, reason: 'volume condition', conditions: [{id: 'volume', ok: true, value: 1.4, threshold: 1.2}]}]}}))
      .toMatchObject([{key: 's1', symbol: 'INFY', status: 'OBSERVED', trigger: 1700, invalidation: 1688, conditions: 'volume: met; value 1.4; threshold 1.2'}]);
  });

  it('shows observed hit-rate response as reported, including the sample count', () => {
    expect(observedLines({session: '2026-10-21', observed_hit_rate: {all_sessions: {rate: 0.5, n: 4, hit_1r: 2, stops: 1, time_exits: 1}, session: {rate: 0.5, n: 2, hit_1r: 1, stops: 1, time_exits: 0}}}))
      .toEqual(['All sessions: source rate 0.5; n=4; 2 1R first; 1 stops; 1 time exits', 'Session 2026-10-21: source rate 0.5; n=2; 1 1R first; 1 stops; 0 time exits']);
  });
});
