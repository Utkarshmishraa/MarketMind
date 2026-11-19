// T-4170 (Trades round from the 19 Nov 2026 live check), the parts the page owns:
// (1) code words as event names: "Personal opened", "Pullback read", "Mia stop reached": the kinds whose enum name is a
//     code word now read in plain words on the row's Last alert, the trade file and its events;
// (2) Trades > Strategies headed a protective pair "long Jan future + long Jan 60000 Put" while Trades > Open called the
//     same pair "protective put": the Strategies title takes the market's name too.
// Fixed SIMULATED rows; behaviour, not layout. Each case fails on the old code.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';

vi.mock('next/navigation', () => ({usePathname: () => '/trades', useRouter: () => ({push: () => {}}),
  useSearchParams: () => new URLSearchParams('')}));
const {eventName} = await import('../lib/personal-trades');
const {MoreDetails} = await import('../components/trades/OpenFacts.jsx');
const {strategyTitle} = await import('../components/trades/strategies/StrategyCard.jsx');

const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/\s+/g, ' ').trim();

describe('T-4170 event names are plain words, never the service\'s code words', () => {
  it('your own position and the AI read of a dip', () => {
    expect(eventName('PERSONAL_OPENED')).toBe('Position opened');            // old: "Personal opened"
    expect(eventName('PERSONAL_CLOSED')).toBe('Position closed');
    expect(eventName('POSITION_ADDED')).toBe('Added to the position');
    expect(eventName('PULLBACK_READ')).toBe('AI read of the dip');            // old: "Pullback read"
    expect(eventName('PULLBACK_FAILING')).toBe('AI read: the dip is failing');
    expect(eventName('MIA_STOP_REACHED')).toBe('Rule stop reached');          // old: "Mia stop reached"
  });
  it('kinds that already read as words are unchanged', () => {
    expect(eventName('TARGET_2_HIT')).toBe('Target 2 hit');
    expect(eventName('STOP_NEAR')).toBe('Stop near');
    expect(eventName('PLAN_EXIT_REACHED')).toBe('Plan exit reached');
  });
  it('the trade file\'s events say them', () => {
    const row = {file: {events: [{type: 'PERSONAL_OPENED', at: '2026-11-19T10:06:11+05:30', price: 221.2}, {type: 'PULLBACK_READ', at: '2026-11-19T10:28:09+05:30'}]}};
    const words = text(renderToStaticMarkup(<MoreDetails row={row} now={Date.parse('2026-11-19T10:30:00+05:30')} />));
    expect(words).toContain('10:06 Position opened at 221.20');
    expect(words).toContain('10:28 AI read of the dip');
    expect(words).not.toMatch(/Personal opened|Pullback read/);
  });
});

describe('T-4170 Strategies names a protective pair as Open does', () => {
  const leg = (tradingsymbol, underlying, extra = {}) => ({leg_key: tradingsymbol, transaction_side: 'BUY', tradingsymbol, underlying, ...extra});
  it('legs the service recognises as a standard structure take its name (protective put, spread, condor ...)', () => {
    const pair = {underlying: 'BANKNIFTY', structure: 'LONG_FUTURE + LONG_PUT', recognised: {id: 'PROTECTIVE_PUT', name: 'protective put'},
      legs: [leg('BANKNIFTY27JANFUT', 'BANKNIFTY'), leg('BANKNIFTY27JAN60000PE', 'BANKNIFTY')]};
    expect(strategyTitle(pair)).toBe('BANKNIFTY protective put · Jan future + Jan 60000 Put');   // old: "BANKNIFTY · long Jan future + long Jan 60000 Put"
    const call = {underlying: 'BANKNIFTY', structure: 'SHORT_FUTURE + LONG_CALL', recognised: {id: 'PROTECTIVE_CALL', name: 'protective call'},
      legs: [leg('BANKNIFTY27JANFUT', 'BANKNIFTY', {transaction_side: 'SELL'}), leg('BANKNIFTY27JAN60000CE', 'BANKNIFTY')]};
    expect(strategyTitle(call)).toMatch(/^BANKNIFTY protective call · /);
    const condor = {underlying: 'NIFTY', structure: 'LONG_PUT + SHORT_PUT + SHORT_CALL + LONG_CALL', recognised: {id: 'IRON_CONDOR', name: 'iron condor'},
      legs: [leg('NIFTY26NOV24000PE', 'NIFTY'), leg('NIFTY26NOV24500PE', 'NIFTY', {transaction_side: 'SELL'}),
        leg('NIFTY26NOV25500CE', 'NIFTY', {transaction_side: 'SELL'}), leg('NIFTY26NOV26000CE', 'NIFTY')]};
    expect(strategyTitle(condor)).toMatch(/^NIFTY iron condor · Nov 24000 Put \+ Nov 24500 Put \+ /);
  });
  it('legs the service could not name keep their own words', () => {
    const spread = {underlying: 'NIFTY', structure: 'LONG_CALL + SHORT_CALL', recognised: {id: null, name: null, why: 'x'},
      legs: [leg('NIFTY26NOV25000CE', 'NIFTY'), leg('NIFTY26NOV25300CE', 'NIFTY', {transaction_side: 'SELL'})]};
    expect(strategyTitle(spread)).toBe('NIFTY · long Nov 25000 Call + short Nov 25300 Call');
    expect(strategyTitle({...spread, recognised: undefined})).toBe('NIFTY · long Nov 25000 Call + short Nov 25300 Call');
  });
});
