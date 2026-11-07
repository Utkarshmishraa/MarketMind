// T-3201: the position's state line carries its exit read from the shell's feed. Owner 7 Nov 2026: the alert states its plain exit and levels. Data is SIMULATED.
import {describe, expect, it} from 'vitest';
import {stateLineOf} from '../components/personal/model.js';

describe('stateLineOf', () => {
  const p = {position_id: 'P1', state_line: 'SIM NOV 100 CE · ON PLAN'};
  it('adds the exit read of the same position', () => {
    const feed = {data: {active: [{position_id: 'P2', exit_read: 'thin'}, {position_id: 'P1', exit_read: 'hard to exit'}]}};
    expect(stateLineOf(p, feed)).toBe('SIM NOV 100 CE · ON PLAN · hard to exit');
  });
  it('says nothing it does not hold', () => {
    expect(stateLineOf(p, {data: {active: [{position_id: 'P1'}]}})).toBe(p.state_line);
    expect(stateLineOf(p, null)).toBe(p.state_line);
    expect(stateLineOf({position_id: 'P1'}, null)).toBeNull();
  });
});
