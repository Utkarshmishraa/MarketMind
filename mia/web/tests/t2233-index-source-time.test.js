import {describe, expect, it} from 'vitest';
import {cardState, freshChip, indicesWithSourceTime} from '../components/market-insight/model.js';
import {INDICES} from './market-insight-fixtures.js';

// T-2233 (live 29 Oct 2026): the Options "NIFTY today" card read "TIME UNKNOWN · source time not reported" although the
// index feed reports each index's quote time. SIMULATED payload in the Orchestrator's shape; fixed clock.
const NOW = Date.parse('2026-10-29T12:58:40+05:30');
const ctx = {session: {is_market_open: true}, now: NOW, staleAfter: 120};
const stamped = {
  ...INDICES,
  indices: INDICES.indices.map((r, i) => ({...r, timestamp: i === 0 ? '2026-10-29T12:58:30+05:30' : '2026-10-29T12:57:00+05:30'})),
  orchestrator: {observed_at: '2026-10-29T07:28:00+00:00'},
};
const chipOf = (query, symbol) => {
  const q = indicesWithSourceTime(query, symbol);
  return freshChip(cardState(q, ctx), q.data, {staleAfter: ctx.staleAfter});
};

describe('T-2233 index card source time', () => {
  it('a live index answer with breadth states the shown index own quote age, not TIME UNKNOWN', () => {
    const chip = chipOf({data: stamped}, 'NIFTY');
    expect(chip.state).toBe('LIVE');
    expect(chip.text).toContain('10 s');
    expect(chipOf({data: stamped}, 'BANKNIFTY').text).toContain('1 min');
  });

  it('falls back to the observation time when the index row has no time', () => {
    const noRows = {...stamped, indices: INDICES.indices};
    const chip = chipOf({data: noRows}, 'NIFTY');
    expect(chip.state).toBe('LIVE');
    expect(chip.text).toContain('40 s');
  });

  it('with no source time at all it still says the time is unknown (never LIVE without an age)', () => {
    expect(chipOf({data: INDICES}, 'NIFTY').text).toContain('TIME UNKNOWN');
  });

  it('a payload with its own top-level stamp is left unchanged', () => {
    const q = {data: {...stamped, timestamp: '2026-10-29T12:50:00+05:30'}};
    expect(indicesWithSourceTime(q, 'NIFTY')).toBe(q);
  });
});
