// T-3931 (17 Nov 2026 click audit, Trades > Strategies): Account A's strip said "4 · 0 grouped · 4 single legs" over two
// hedged pairs (the Open tab's pairs, here the groupings waiting for you); under Both "Margin now" was Account B's alone,
// unnamed; Account B's four cards were all titled "NIFTY · long call"; a breakeven read "25,377.3". Root causes: the
// strip counted every open leg as a single leg although a leg on a grouping is not drawn as one, and never counted the
// suggested groupings; the margin tile named its account only when two were read; the title was the structure's words
// alone; breakevens were printed with up to two decimals. Fixed SIMULATED workbench answers shaped like GET
// /api/trades/personal/strategy-workbench; no clock, no pixels. Fails on the old code on every expectation below.
import {describe, expect, it, vi} from 'vitest';

vi.mock('next/navigation', () => ({usePathname: () => '/trades', useRouter: () => ({push: () => {}}),
  useSearchParams: () => new URLSearchParams('tab=strategies')}));
const {strategyCards, strategyTitle} = await import('../components/trades/strategies/StrategyCard.jsx');
const {strategyKpis} = await import('../components/trades/strategies/StrategiesView.jsx');
const {breakevenWords} = await import('../components/trades/strategies/strategy-words.js');

const leg = (key, tradingsymbol, type, extra = {}) => ({leg_key: `PERSONAL_LEG:${key}`, ref_kind: 'PERSONAL_LEG', leg_ref: key,
  transaction_side: 'BUY', instrument_type: type, tradingsymbol, underlying: extra.underlying || 'NIFTY', ...extra});
const NF = leg('nf', 'NIFTY27JANFUT', 'FUTURE'), NP = leg('np', 'NIFTY27JAN25000PE', 'OPTION', {option_right: 'PE', strike: 25000});
const BF = leg('bf', 'BANKNIFTY27JANFUT', 'FUTURE', {underlying: 'BANKNIFTY'});
const BP = leg('bp', 'BANKNIFTY27JAN60000PE', 'OPTION', {underlying: 'BANKNIFTY', option_right: 'PE', strike: 60000});
const one = (l, structure) => ({strategy_id: `one:${l.leg_key}`, underlying: l.underlying, structure, legs: [l]});
const ACCOUNT_A = {strategies: [], suggestions: [
  {suggestion_id: 'suggest:hedge:BANKNIFTY:LONG', underlying: 'BANKNIFTY', structure: 'LONG_FUTURE + LONG_PUT', legs: [BF, BP]},
  {suggestion_id: 'suggest:hedge:NIFTY:LONG', underlying: 'NIFTY', structure: 'LONG_FUTURE + LONG_PUT', legs: [NF, NP]}],
  single_legs: [one(NP, 'LONG_PUT'), one(NF, 'LONG_FUTURE'), one(BP, 'LONG_PUT'), one(BF, 'LONG_FUTURE')]};
const call = (key, strike) => leg(key, `NIFTY26NOV${strike}CE`, 'OPTION', {option_right: 'CE', strike});
const ACCOUNT_B = {strategies: [], suggestions: [], single_legs: [one(call('c1', 25000), 'LONG_CALL'), one(call('c2', 25150), 'LONG_CALL'),
  one(leg('w1', 'NIFTY26N1725200CE', 'OPTION', {option_right: 'CE', strike: 25200}), 'LONG_CALL'),
  one({...call('c3', 25300), transaction_side: 'SELL'}, 'SHORT_CALL')]};
const tile = (wb, risk, id) => strategyKpis(wb, risk).find(k => k.id === id);

describe('T-3931 the Strategies strip counts what the page draws', () => {
  it('two hedged pairs waiting for you are two groupings and no single leg', () => {
    const cards = strategyCards(ACCOUNT_A).filter(c => c.id !== 'coming-up');
    const strip = tile(ACCOUNT_A, null, 'strategies');
    expect(cards.length).toBe(2);
    expect(strip.value).toBe('2');                                            // old: "4"
    expect(strip.change).toBe('2 suggested groupings · 0 single legs');       // old: "0 grouped · 4 single legs"
  });
  it('single legs are counted as before when nothing groups them', () => {
    expect(tile(ACCOUNT_B, null, 'strategies')).toMatchObject({value: '4', change: '4 single legs'});
    const mixed = {strategies: [{strategy_id: 's1', legs: [NF, NP]}], suggestions: [], single_legs: [one(NF, 'LONG_FUTURE'), one(BF, 'LONG_FUTURE')]};
    expect(tile(mixed, null, 'strategies')).toMatchObject({value: '2', change: '1 grouped · 1 single leg'});
  });
});

describe('T-3931 the margin tile says whose margin it is and what it leaves out', () => {
  const B = {state: 'ok', margin: 155000, account: {label: 'Account B (main)'}};
  it('under Both it names the account shown and says the other beside it; nothing is added', () => {
    const notRead = tile(ACCOUNT_A, {margin: {primary: {state: 'not_read', word: 'not read', account: {label: 'Account A'}}, second: B}}, 'margin');
    expect(notRead.label).toBe('Margin now · Account B (main)');             // old: "Margin now", B's figure unnamed
    expect(notRead.change).toBe('Account A: not read');
    const both = tile(ACCOUNT_A, {margin: {primary: {state: 'ok', margin: 400000, account: {label: 'Account A'}}, second: B}}, 'margin');
    expect([both.label, both.value, both.change]).toEqual(['Margin now · Account A', '₹4 L', 'Account B (main): ₹1.55 L']);
  });
  it('one account alone needs no name', () => {
    expect(tile(ACCOUNT_B, {margin: {second: B}}, 'margin')).toMatchObject({label: 'Margin now', change: ''});
  });
});

describe('T-3931 a card\'s title names its contract', () => {
  it('single legs of one underlying are told apart by expiry and strike', () => {
    const titles = strategyCards(ACCOUNT_B).filter(c => c.id !== 'coming-up').map(c => c.title);
    expect(titles).toEqual(['NIFTY Nov 25000 Call · long', 'NIFTY Nov 25150 Call · long', 'NIFTY 17 Nov 25200 Call · long',
      'NIFTY Nov 25300 Call · short']);                                       // old: "NIFTY · long call" four times
    expect(new Set(titles).size).toBe(4);
  });
  it('a hedged pair names both legs; legs that name no contract keep the structure\'s words', () => {
    expect(strategyTitle({...ACCOUNT_A.suggestions[0], recognised: {id: 'PROTECTIVE_PUT', name: 'protective put'}})).toBe('BANKNIFTY protective put · Jan future + Jan 60000 Put');   // T-4170: the name Open uses
    expect(strategyTitle({underlying: 'NIFTY', structure: 'LONG_CALL + SHORT_CALL', legs: [{leg_key: 'a'}, {leg_key: 'b'}]}))
      .toBe('NIFTY · long call + short call');
  });
});

describe('T-3931 a breakeven is a price', () => {
  it('says two decimals unless it is a whole number', () => {
    expect(breakevenWords({state: 'ok', breakevens: [25377.3]})).toBe('25,377.30');   // old: "25,377.3"
    expect(breakevenWords({state: 'ok', breakevens: [24800, 25370.516667]})).toBe('24,800 and 25,370.52');
  });
});
