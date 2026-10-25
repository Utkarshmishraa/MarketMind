import {describe, it, expect} from 'vitest';
const M = require('../lib/desk-logic/desk-model.js');

describe('T-1874 Desk NIFTY side', () => {
  it('uses a neutral closed label when the last session context exists but watch has no side', () => {
    const now = Date.parse('2026-10-25T11:30:00+05:30');
    const facts = M.deskKpiFacts({phase: {id: 'closed'}, lanes: [], closedRows: []}, {
      watch: {bias: {state: 'UNAVAILABLE', reason: 'no current bias'}},
      niftyCtx: {available: true, as_of: '2026-10-23T10:00:00+05:30', age_seconds: 3600,
        summary: {bias: 'BULLISH', text: 'Bullish'}},
      at: {watch: now, niftyCtx: now}, err: {},
    }, now).find(k => k.id === 'nifty');

    expect(facts).toMatchObject({value: 'Closed', state: 'info', loading: false});
    expect(facts.change).toContain('closed · last');
    expect(facts.change).toContain('10:00');
    expect(facts.reason).toContain('NIFTY context');
  });

  it('does not invent a closed label when there is no last session context', () => {
    const now = Date.parse('2026-10-25T11:30:00+05:30');
    const facts = M.deskKpiFacts({phase: {id: 'closed'}, lanes: [], closedRows: []}, {
      watch: {bias: {state: 'UNAVAILABLE', reason: 'no current bias'}},
      niftyCtx: {available: false, reason: 'no context'}, at: {watch: now, niftyCtx: now}, err: {},
    }, now).find(k => k.id === 'nifty');

    expect(facts.value).toBeNull();
    expect(facts.reason).toBe('no current bias');
  });
});
