// T-4164 (live 19 Nov 2026, System page check): the jobs list counted the chain's own summary row as a job ('62 of 62'
// beside the chain's 61 of 61); a service restarted by a deploy read 'No restart in 24 h'; 'Overall Slow' named no reason;
// the Minutes missing row did not say what it counts. Behaviour only; each fails on the old code.
import {describe, expect, it} from 'vitest';
import {schedulerJobCards} from '../lib/batch-health';
import {serviceCards, overallParts} from '../components/system/system-screens';
import {serviceRow} from '../components/system/ServiceCards';
import {strategyCards} from '../components/system/strategies-model';
import BODY from './fixtures/mvp028-strategy-status.json';

const card = (extra) => ({id: 'trades', label: 'Trades', service: 'TRACKER', health: 'OK', degrading: false, degrading_reasons: [],
  p50_ms: 10, p95_ms: 20, rate_5xx: 0, throughput_per_min: 1, cpu_percent: 1, rss_bytes: 2 ** 28, restarts_24h: 0,
  batch_failures_24h: null, message: null, sparkline: [], ...extra});

describe('System page words, T-4164', () => {
  it('the chain summary row is not one of the after-close jobs; a failed one stays', () => {
    const jobs = [{job: 'a', status: 'SUCCESS'}, {job: 'chain_summary', status: 'SUCCESS'}];
    expect(schedulerJobCards({jobs}).map((j) => j.id)).toEqual(['scheduler-a']);
    const failed = [{job: 'a', status: 'SUCCESS'}, {job: 'chain_summary', status: 'FAILED'}];
    expect(schedulerJobCards({jobs: failed})).toHaveLength(2);
  });

  it('a service that restarted only with a deploy does not read "No restart in 24 h"', () => {
    const [svc] = serviceCards({cards: [card({restarts_24h: 0, stack_restarts_24h: 2})]});
    expect(serviceRow(svc).since).toBe('2 restarts with the whole app in 24 h');
    const [calm] = serviceCards({cards: [card({restarts_24h: 0, stack_restarts_24h: 0})]});
    expect(serviceRow(calm).since).toBe('No restart in 24 h');
  });

  it('Overall Slow lists each slowing card with its own reason', () => {
    const board = {header: {overall: 'WARN', degrading: ['trades']},
      cards: [card({degrading: true, degrading_reasons: ['slow: 0.20 s (1 in 20 replies took longer; usually 0.05 s, over 3x the 7-day same-hour baseline)']})]};
    const parts = overallParts(board);
    expect(parts.names).toEqual(['Trades']);
    expect(parts.reasons).toHaveLength(1);
    expect(parts.reasons[0]).toMatch(/^Trades: slow: 0\.20 s/);
  });

  it('the freshness row says it counts session minutes with no update', () => {
    const body = {...BODY, freshness: {status: 'ok', word: 'Live', tone: 'info', text: 'data is live', last_update_age_s: 3, missing: {count: 0, sample: []}}};
    const labels = strategyCards(body).find((c) => c.id === 'freshness').rows.map((r) => r.label);
    expect(labels).toContain('Minutes with no update');
    expect(labels).not.toContain('Minutes missing');
  });
});
