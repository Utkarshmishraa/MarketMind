// T-2642: the Paper page's Performance section shows the server's matrix and summary in words, never a rate of its own;
// "too few to judge" rows show counts only; a record opens on Charts through the existing alert -> chart link.
import {describe, expect, it, vi} from 'vitest';
import {confirmationRows, fetchOutcomeRecords, otherBlocks, recordItems, rowView, summaryLines, typeRows} from '../components/paper-ledger/performance-model.js';

const judged = {family: 'STAGED_BREAKOUT', side: 'BUY', kind: 'OPTION', status: 'OK', signals: 40, triggered: 35, closed: 31,
  wins: 14, losses: 17, win_rate: 0.4516, break_even_win_rate: 0.44, expectancy_r: 0.12, expectancy_r_ci: [-0.05, 0.3],
  profit_factor: 1.2, max_drawdown_r: 4.5, max_drawdown_session_r: 3.0, cost_r_sum: 2.1, net_r_sum: 3.7,
  last_evaluated: '2026-11-04', sample: 'enough to judge', by_regime: {RANGE: {closed: 10, expectancy_r: null}}};
const small = {family: 'OTHER', side: 'SELL', kind: 'EQUITY', status: 'INSUFFICIENT_SAMPLE', signals: 5, triggered: 3, closed: 2,
  wins: 1, losses: 1, win_rate: null, expectancy_r: null, sample: 'too few to judge (n=2, needs 30)', by_regime: {}};

describe('T-2642 performance model', () => {
  it('shows a judged row with the server figures and a small one as too few to judge', () => {
    const a = rowView(judged);
    expect(a.judged).toBe(true);
    expect(a.result).toContain('per idea after costs');
    expect(a.winRate).toBe('45% won · break-even 44%');
    expect(a.extra).toContain('profit factor 1.2');
    const b = rowView(small);
    expect(b.judged).toBe(false);
    expect(b.result).toBe('too few to judge (n=2, needs 30)');
    expect(b.winRate).toBeNull();
    expect(b.counts).toBe('5 signals · 3 triggered · 2 closed (1 won, 1 lost)');
  });

  it('lists judged idea types first, each with the filter of its alerts', () => {
    const rows = typeRows({blocks: {PAPER_LIVE: {by_type: [small, judged]}}});
    expect(rows.map(r => r.key)).toEqual(['STAGED_BREAKOUT|BUY|OPTION', 'OTHER|SELL|EQUITY']);
    expect(rows[0].params).toEqual({family: 'STAGED_BREAKOUT', side: 'BUY', kind: 'OPTION'});
    expect(rows[0].regimes).toEqual(['range: 10 closed']);
  });

  it('shows what a confirmation adds only from the server comparison', () => {
    const rows = confirmationRows({blocks: {PAPER_LIVE: {incremental: [
      {family: 'ALL', confirmation: 'market_now', base: {n: 40, mean_net_r: 0.05}, passed: {n: 31, mean_net_r: 0.2},
        failed: {n: 9, mean_net_r: -0.4}, delta_mean_net_r: 0.15},
      {family: 'F', confirmation: 'market_now', base: {n: 1}, passed: {n: 1}, failed: {n: 0}, delta_mean_net_r: null}]}}});
    expect(rows).toHaveLength(1);
    expect(rows[0].change).toContain('from keeping only the passed ones');
    expect(rows[0].params).toEqual({confirmation: 'market_now', result: 'passed'});
  });

  it('T-4293: a check no closed idea passed says what that means, not "too few to judge"', () => {
    const [row] = confirmationRows({blocks: {PAPER_LIVE: {incremental: [
      {family: 'ALL', confirmation: 'backtest_gate', base: {n: 1092}, passed: {n: 0, sample: 'too few to judge'}, failed: {n: 1092, mean_net_r: -0.1}, delta_mean_net_r: null}]}}});
    expect(row.face).toBe('none passed · alerts still sent');
    expect(row.change).toBe('No closed idea came from a type the nightly backtest passed. It is a warning label only: alerts are still sent.');
    expect(row.faceCounts).toBe('0 passed · 1092 failed');
  });

  it('keeps replay and the modelled backtest on their own lines', () => {
    const lines = otherBlocks({blocks: {REPLAY: {status: 'UNAVAILABLE', reason: 'no REPLAY run stored'},
      MODELLED_BACKTEST: {status: 'OK', families: [{}, {}]}}});
    expect(lines.map(l => l.label)).toEqual(['HISTORICAL REPLAY', 'MODELLED / SYNTHETIC']);   // T-2642 Part 8: the one vocabulary
    expect(lines[0].text).toBe('no REPLAY run stored');
    expect(lines[1].text).toContain('2 idea types');
  });

  it('writes the research summary from the stored numbers', () => {
    const view = summaryLines({status: 'OK', kind: 'weekly', period: '2026-W45', counts_by_stage: {STOP_HIT: 3, TARGET_HIT: 0},
      top_types: [], top_types_note: 'too few', top_failures: [{code: 'FALSE_BREAKOUT', plain: 'false breakout', count: 2}],
      regime_failures: {RANGE: {losses: 2}}, drift: [], changes: {improved: [], deteriorated: []}});
    expect(view.title).toBe('Week 2026-W45');
    expect(view.lines.find(l => l.key === 'stages').text).toBe('stop hit 3');
    expect(view.lines.find(l => l.key === 'failures').text).toBe('false breakout (2)');
    expect(view.face.map(l => l.text)).toEqual(['0 outcome records · 0 paper closes', 'top reason: false breakout']);
    expect(view.lines.find(l => l.key === 'types')?.head).toBe('Best paper idea types across all sessions');
    const drift = summaryLines({status: 'OK', drift: [{family: 'F', side: 'BUY', drift_rupees: -1250}, {family: 'G', side: 'SELL', drift_rupees: 40}]});
    expect(drift.lines.find(l => l.key === 'drift').text).toBe('f buy −₹1,250 · g sell +₹40');   // the rupee sign, never "Rs"
    expect(summaryLines({status: 'UNAVAILABLE', reason: 'none yet'})).toMatchObject({empty: 'No summary yet', why: 'none yet'});
  });

  it('gives each record the existing alert -> chart link', () => {
    const [item] = recordItems({items: [{idea_id: 'A', symbol: 'INFY', tradingsymbol: 'INFY', state: 'STOP_HIT', net_r: -1.1,
      failures: ['FALSE_BREAKOUT'], provenance: 'EQUITY', signal_at: '2026-11-04T10:00:00+05:30',
      chart: {symbol: 'INFY', tradingsymbol: 'INFY', entry_at: '2026-11-04T10:00:00+05:30', entry: 1500, stop: 1490, targets: [1520]}}]});
    // the shared link (lib/alert-chart-link.js via desk-review momentHref): timeframe, signal day, entry time and levels
    expect(item.chartHref).toBe('/charts?symbol=INFY&kind=stock&tf=5minute&date=2026-11-04&at=2026-11-04T04%3A30%3A00.000Z&replay=entry&entry=1500&stop=1490&t1=1520');
    expect(item.reasons).toBe('false breakout');
  });

  it('asks the records route with the row filter only', async () => {
    const fetcher = vi.fn(async () => ({ok: true, json: async () => ({items: []})}));
    await fetchOutcomeRecords(fetcher, {family: 'F', side: 'BUY', kind: '', confirmation: null});
    expect(fetcher.mock.calls[0][0]).toMatch(/\/api\/ideas\/performance\/records\?family=F&side=BUY&limit=100$/);
  });
});
