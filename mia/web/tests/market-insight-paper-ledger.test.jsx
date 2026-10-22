import {describe, expect, it, vi} from 'vitest';
import {cellView, fetchLedger, fetchLedgerSession, paperApproachingRows, paperIdeaRows, simulationLabel} from '../components/paper-ledger/model.js';

describe('paper ledger view contract', () => {
  it('maps the existing paper-ideas read without inferring outcomes or missing levels', () => {
    const rows = paperIdeaRows({items: [{idea_id: 'i1', triggered_at: '2026-10-22T03:30:00Z', symbol: 'TCS', side: 'BUY', status: 'ACTIVE',
      family: 'STAGED_BREAKOUT', entry: 4012.5, stop: 3990, targets: [4050]}]}, value => `IST(${value})`);
    expect(rows).toEqual([{key: 'i1', time: 'IST(2026-10-22T03:30:00Z)', instrument: 'TCS', side: 'BUY', state: 'ACTIVE', family: 'STAGED_BREAKOUT',
      entry: '4012.50', stop: '3990.00', target: '4050.00'}]);
    expect(paperIdeaRows({items: [{idea_id: 'i2'}]})[0]).toMatchObject({
      time: 'Time not reported by the ideas endpoint', instrument: 'Instrument not reported by the ideas endpoint',
      side: 'Not reported by the ideas endpoint', entry: 'Not reported by the ideas endpoint',
    });
    expect(paperIdeaRows({items: []})).toEqual([]);
  });

  it('keeps the Desk segment, short-stock, and history controls on Paper ledger', () => {
    const data = {items: [
      {idea_id: 'fno', kind: 'OPTION', symbol: 'NIFTY', status: 'ACTIVE'},
      {idea_id: 'buy', kind: 'STOCK', symbol: 'INFY', side: 'BUY', status: 'ACTIVE'},
      {idea_id: 'short', kind: 'STOCK', symbol: 'TCS', side: 'SELL', status: 'ACTIVE'},
      {idea_id: 'closed', kind: 'STOCK', symbol: 'SBIN', side: 'BUY', status: 'STOPPED', events: [{type: 'ACTIVATED'}]},
    ]};
    expect(paperIdeaRows(data, undefined, {segment: 'STOCK'}).map(row => row.key)).toEqual(['buy']);
    expect(paperIdeaRows(data, undefined, {segment: 'STOCK', shorts: true}).map(row => row.key)).toEqual(['buy', 'short']);
    expect(paperIdeaRows(data, undefined, {segment: 'STOCK', shorts: true, history: true}).map(row => row.key)).toEqual(['buy', 'short', 'closed']);
  });

  it('keeps the latest daily-scan approaching rows without inferring levels', () => {
    expect(paperApproachingRows({stocks: {buy: [{symbol: 'INFY', status: 'APPROACHING', as_of: 'stamp', trigger: 1700, reasons: ['near PDH']}]}}, value => `IST(${value})`))
      .toEqual([{key: 'buy:INFY', symbol: 'INFY', side: 'BUY', status: 'APPROACHING', scanned: 'IST(stamp)', level: 1700, reasons: 'near PDH'}]);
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
    await fetchLedger(fetcher, 'LIVE');
    await fetchLedger(fetcher, 'REPLAY');
    await fetchLedgerSession(fetcher, '2026-10-16', 'REPLAY');
    expect(fetcher.mock.calls.map(([url]) => url)).toEqual([
      '/api/orchestrator/paper-ledger?kind=LIVE',
      '/api/orchestrator/paper-ledger?kind=REPLAY',
      '/api/orchestrator/paper-ledger/sessions/2026-10-16?kind=REPLAY',
    ]);
    for (const [, init] of fetcher.mock.calls) expect(init).toMatchObject({method: 'GET', cache: 'no-store'});
  });
});
