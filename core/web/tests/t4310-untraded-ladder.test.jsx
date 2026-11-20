// T-4310 item 6 (live review 20 Nov 2026): BANKEX's option chain was untraded near the price yet the Positions by strike card drew
// 21 empty strike bars. It is one sentence naming the day. Pure words; the ladder still draws for a traded chain.
import {describe, expect, it} from 'vitest';
import {untradedWords} from '../components/market-insight/InsightScreen.jsx';

describe('Positions by strike on an untraded chain', () => {
  it('says no options traded near the price, with the session day of a past chain', () => {
    const oi = {source: 'KITE_LAST_SESSION', last_session: {date: '2026-11-19'}, timestamp: '2026-11-19T16:30:00+05:30'};
    expect(untradedWords('BANKEX', oi)).toBe('No BANKEX options traded near the price on Thu 19 Nov.');
  });
  it('names no day for a live chain', () => {
    expect(untradedWords('BANKEX', {source: 'KITE', timestamp: '2026-11-19T11:00:00+05:30'})).toBe('No BANKEX options traded near the price.');
  });
});
