import {describe, expect, it} from 'vitest';
import {reliabilityCard} from '../components/system/reliability-model';
import {ticksLine} from '../components/system/data-collection.js';

// T-3018 (live 6 Nov 05:57 IST): System › Health said "the collector did not answer (ConnectTimeout)" and "Ticks · Not
// read" (watch) while the night rest had stopped the collector on purpose. The services decide the resting state
// through shared.session (core/ideas/ops_board.py collector_resting); the card models say it as information. SIMULATED
// bodies shaped like core/ideas/reliability_day.py and data_collection.py; before the fix both read as errors.
const body = engine => ({
  schema: 'mm.reliability_day.v1', day: '2026-11-05', computed_at: '2026-11-06T00:27:00+00:00',
  measures: [{id: 'capture', status: 'measured', level: 'info', expected_minutes: 385, gap_minutes: 0, gaps: [],
    datasets: [{name: 'NIFTY option chain', minutes: 385, expected: 385, share: 1}], engine}]});
const capture = b => reliabilityCard(b).lines.find(l => l.id === 'capture');

describe('T-3018 a resting collector is information, never "could not check"', () => {
  it('reliability: off-market the engine line says it rests and what the session captured', () => {
    const l = capture(body({status: 'resting', level: 'info',
      why: 'Collector resting until the morning start; last session captured 385 of 385 minutes'}));
    expect(l.level).toBe('info');
    expect(l.notes.at(-1)).toBe('Live ticks and bars per minute: Collector resting until the morning start; last session captured 385 of 385 minutes.');
    expect(l.notes.join(' ')).not.toMatch(/did not answer|could not check/i);
  });

  it('reliability: in session a collector that does not answer is still said as could not check', () => {
    const l = capture(body({status: 'error', why: 'the collector did not answer (ConnectTimeout)'}));
    expect(l.notes.at(-1)).toBe('Live ticks and bars per minute: could not check (the collector did not answer (ConnectTimeout)).');
  });

  it('data collection: resting ticks are information with a plain word; an unanswered read in session stays watch', () => {
    expect(ticksLine({state: 'resting', text: 'Collector resting until the morning start'})).toEqual({level: 'info',
      label: 'Ticks', value: 'Resting', text: 'Ticks: Collector resting until the morning start.'});
    expect(ticksLine({state: 'unavailable', text: 'the signal engine did not answer (ConnectError)'}))
      .toMatchObject({level: 'watch', value: 'Not read'});
  });
});
