import {describe, expect, it, vi} from 'vitest';
import {cellView, fetchLedger, fetchLedgerSession, simulationLabel} from '../components/paper-ledger/model.js';
import {resultTone} from '../components/paper-ledger/PaperLedger.jsx';

describe('paper ledger view contract', () => {
  it('uses the shared up/down result shade only for a signed expectancy', () => {
    expect(resultTone(0.24)).toBe('good');
    expect(resultTone(-0.12)).toBe('bad');
    expect(resultTone(0)).toBeUndefined();
    expect(resultTone(null)).toBeUndefined();
  });

  it('keeps insufficient samples from presenting a hit rate, interval, or expectancy', () => {
    expect(cellView({status: 'INSUFFICIENT_SAMPLE', n: 4, min_n: 30, hits: 2, hit_rate: null, hit_rate_ci: null,
      expectancy_r: {n: 0, mean: null, ci: null}})).toEqual({
      sample: '2 of 4 hits', result: 'Too few trades to judge (4 of 30)', interval: null, expectancy: null,
    });
  });

  it('formats the server Wilson interval and after-cost expectancy without recalculating them', () => {
    expect(cellView({status: 'OK', n: 40, min_n: 30, hits: 25, hit_rate: 0.625, hit_rate_ci: [0.47, 0.76],
      expectancy_r: {n: 35, mean: 0.24, ci: [0.1, 0.39]}})).toEqual({
      sample: '25 of 40 hits', result: '63% hit rate', interval: {low: 0.47, high: 0.76, label: '95% Wilson confidence interval: 47% to 76%'},
      expectancy: '0.24 R after costs',
    });
  });

  it('keeps the replay label distinct and calls the read-only scores and session endpoints', async () => {
    expect(simulationLabel('LIVE')).toBe('PAPER / SIMULATED');
    expect(simulationLabel('REPLAY')).toBe('REPLAY / SIMULATED');
    const fetcher = vi.fn().mockResolvedValue({ok: true, json: async () => ({status: 'OK'})});
    vi.stubGlobal('window', {});   // a browser read
    try {
      await fetchLedger(fetcher, 'LIVE');
      await fetchLedger(fetcher, 'REPLAY');
      await fetchLedgerSession(fetcher, '2026-10-16', 'REPLAY');
    } finally { vi.unstubAllGlobals(); }
    // T-1757: through the decisions proxy prefix, never the deleted bare same-origin /api/orchestrator rewrite
    const base = '/mia-backend/orchestrator';
    expect(fetcher.mock.calls.map(([url]) => url)).toEqual([
      `${base}/api/orchestrator/paper-ledger?kind=LIVE`,
      `${base}/api/orchestrator/paper-ledger?kind=REPLAY`,
      `${base}/api/orchestrator/paper-ledger/sessions/2026-10-16?kind=REPLAY`,
    ]);
    for (const [, init] of fetcher.mock.calls) expect(init).toMatchObject({method: 'GET', cache: 'no-store'});
  });
});
