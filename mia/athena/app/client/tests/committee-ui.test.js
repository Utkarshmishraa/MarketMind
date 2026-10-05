import {describe, expect, it} from 'vitest';
import {cardTooltip} from '../lib/card-guide';
import {keepRate, SUCCESS_GET_SAMPLE} from '../lib/telemetry';

// F6-08: a card tooltip is specific to the metric or absent; never the generic page sentence, never a source file name.
describe('card tooltips (F6-08)', () => {
  it('explains a known metric and names no internal file', () => {
    const t = cardTooltip('Max drawdown');
    expect(t).toContain('What it means for you');
    expect(t).not.toMatch(/\.jsx|\.py|Source & debugging|SignalHeatmapDashboard/);
  });
  it('adds nothing for price panels and keeps an existing title untouched', () => {
    expect(cardTooltip('Index levels')).toBe('');
    expect(cardTooltip('Top movers', 'Own title')).toBe('Own title');
  });
});

// F6-09: fast successful GETs are sampled, everything that matters is kept.
describe('browser telemetry sampling (F6-09)', () => {
  it('always keeps errors, network failures, writes and slow requests', () => {
    for (const row of [{method: 'GET', status: 503, duration_ms: 5}, {method: 'GET', status: 0, duration_ms: 5},
      {method: 'POST', status: 200, duration_ms: 5}, {method: 'GET', status: 200, duration_ms: 1500}])
      expect(keepRate({...row, request_id: 'abc'})).toBe(1);
  });
  it('keeps roughly the configured fraction of fast successful GETs, deterministically', () => {
    let kept = 0;
    for (let i = 0; i < 2000; i++) {
      const row = {method: 'GET', status: 200, duration_ms: 20, request_id: `req-${i}-x${i * 7}`};
      const a = keepRate(row);
      expect(keepRate(row)).toBe(a);
      if (a !== null) { expect(a).toBe(SUCCESS_GET_SAMPLE); kept++; }
    }
    expect(kept / 2000).toBeGreaterThan(0.1);
    expect(kept / 2000).toBeLessThan(0.3);
  });
});

import {chartWindows} from '../lib/chart-window';
import {istDateTimeLong} from '../lib/ist-format';
import {batchAlertLines} from '../lib/batch-health';

describe('chart window and dates (F7-14)', () => {
  it('asks once for the wide window when no candle can exist yet, otherwise base then wide', () => {
    expect(chartWindows('5minute', new Date('2026-10-04T08:00:00Z'))).toEqual([10]);   // Sunday
    expect(chartWindows('5minute', new Date('2026-10-05T02:00:00Z'))).toEqual([10]);   // Monday 07:30 IST
    expect(chartWindows('5minute', new Date('2026-10-05T05:00:00Z'))).toEqual([2, 10]); // Monday 10:30 IST
  });
  it('never exceeds the 60-day API limit', () => {
    expect(chartWindows('day', new Date('2026-10-05T05:00:00Z'))).toEqual([60]);
    expect(Math.max(...chartWindows('60minute', new Date('2026-10-05T05:00:00Z')))).toBeLessThanOrEqual(60);
  });
  it('writes dates unambiguously', () => {
    const text = istDateTimeLong('2026-10-05T09:55:00Z');
    expect(text).toMatch(/5 Oct 2026/);
    expect(text).not.toMatch(/\d+\/\d+\/\d+/);
    expect(istDateTimeLong('nonsense')).toBe('');
  });
  it('batch alert times use it too', () => {
    const [line] = batchAlertLines({alerts: [{severity: 'INCIDENT', job: 'market_events', at: '2026-10-04T21:41:00Z', message: 'x'}]});
    expect(line.summary).toMatch(/5 Oct 2026/);
  });
});
