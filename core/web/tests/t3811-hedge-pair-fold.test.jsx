// Owner 17 Nov 2026 10:30 ("should have option to close hedge pair as its blocking others view"): on Trades > Open (Both
// accounts) the two hedged pairs filled the top of the list and pushed the other trades down; on Strategies the two
// suggested pairs filled the first row. Each hedged pair now closes to one line (name and net P&L; an act-now word
// stays on it), opens again, and the choice is remembered in this browser through the page's one fold store
// (lib/ui-core/viewer-prefs.js). Fails on the old code: a pair had no Close control and always drew its whole card.
// Fixed SIMULATED data, the client renderer on the small test DOM, no clock, no network, no pixels.
import {afterAll, beforeAll, describe, expect, it, vi} from 'vitest';
import {act} from 'react';
import {installMiniDom} from './support/mini-dom.js';

vi.mock('next/navigation', () => ({usePathname: () => '/trades', useRouter: () => ({push: () => {}}),
  useSearchParams: () => new URLSearchParams('')}));

let createRoot, HedgeGroup, StrategyBody, FOLD_KEY;
const store = new Map();
beforeAll(async () => {
  const events = new EventTarget();   // the window's events: the fold store tells every mounted fold of a change
  globalThis.addEventListener = events.addEventListener.bind(events);
  globalThis.removeEventListener = events.removeEventListener.bind(events);
  globalThis.dispatchEvent = events.dispatchEvent.bind(events);
  Object.defineProperty(globalThis, 'localStorage', {configurable: true, writable: true, value: {getItem: k => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => store.set(k, String(v)), removeItem: k => store.delete(k)}});
  installMiniDom();
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  ({createRoot} = await import('react-dom/client'));
  ({HedgeGroup} = await import('../components/trades/TradesList.jsx'));
  ({StrategyBody} = await import('../components/trades/strategies/StrategyCard.jsx'));
  ({FOLD_KEY} = await import('../lib/ui-core/viewer-prefs.js'));
});
afterAll(() => { delete globalThis.IS_REACT_ACT_ENVIRONMENT; delete globalThis.localStorage; });

function mount(element) {
  const host = document.createElement('div');
  const root = createRoot(host);
  act(() => root.render(element));
  return {host, unmount: () => act(() => root.unmount())};
}
/** Press a button the way a click does: its React onClick (the small test DOM has no event dispatch). */
function press(node) {
  const props = node[Object.keys(node).find(k => k.startsWith('__reactProps'))];
  act(() => props.onClick({preventDefault() {}, stopPropagation() {}}));
}
const text = host => host.textContent.replace(/\s+/g, ' ');

const GROUP = {id: 'hedge:NIFTY:LONG', label: 'NIFTY protective put', what: 'long NIFTY JAN FUT protected by NIFTY JAN 25000 PE',
  base_ids: ['f1'], legs: ['f1', 'p1'], pnl: 16409.25, pair_entry: 25520, pair_now: 25690, base_now: 25540, breakeven: 25520,
  stop: 25000, covered_at: 25000, at_stop: -32000, floor: -33000, premium_paid: 31434, protection_now: 19505};
const LEGS = [{id: 'f1', name: 'NIFTY JAN FUT', word: 'hold', pnl: 18310.5, now: {price: 25540}},
  {id: 'p1', name: 'NIFTY JAN 25000 PE', word: 'protection', pnl: -1901.25, now: {price: 482}}];

describe('Trades > Open: a hedged pair closes to one line', () => {
  it('closes, stays closed after a reload (this browser), and opens again', () => {
    store.clear();
    const first = mount(<HedgeGroup group={GROUP} legs={LEGS} />);
    expect(text(first.host)).toMatch(/Pair entry/);
    press(first.host.querySelector('[data-testid="hedge-fold"]'));
    expect(text(first.host)).toMatch(/NIFTY protective put\s*\+₹16,409\.25/);
    expect(text(first.host)).not.toMatch(/Pair entry|Protection paid/);
    expect(first.host.querySelector('[data-folded="true"]')).not.toBeNull();
    expect(JSON.parse(store.get(FOLD_KEY))).toMatchObject({'trades/pair-hedge:NIFTY:LONG': false});
    first.unmount();
    const again = mount(<HedgeGroup group={GROUP} legs={LEGS} />);   // a reload: the fold store remembers
    expect(again.host.querySelector('[data-folded="true"]')).not.toBeNull();
    press(again.host.querySelector('[data-testid="hedge-fold"]'));
    expect(text(again.host)).toMatch(/Pair entry/);
    again.unmount();
  });
  it('a leg that needs you now keeps its act-now word on the closed line', () => {
    store.clear();
    const stopHit = [{...LEGS[0], word: 'stop hit'}, LEGS[1]];
    const view = mount(<HedgeGroup group={GROUP} legs={stopHit} />);
    press(view.host.querySelector('[data-testid="hedge-fold"]'));
    expect(view.host.querySelector('[data-folded="true"]')).not.toBeNull();
    expect(text(view.host)).toMatch(/Next: Exit now the stop is hit/);
    view.unmount();
  });
});

const PAIR = {suggestion_id: 'suggest:hedge:NIFTY:LONG', family: 'PROTECTIVE_HEDGE', underlying: 'NIFTY', structure: 'LONG_FUTURE + LONG_PUT',
  legs: [{leg_key: 'a', instrument_type: 'FUTURE', transaction_side: 'BUY', quantity: 65}, {leg_key: 'b', instrument_type: 'OPTION', option_right: 'PE',
    transaction_side: 'BUY', strike: 25000, quantity: 65}],
  math: {state: 'ok', payoff: {state: 'ok', net: 'DEBIT', net_premium: 31434, max_loss: 52494, max_profit: 'UNLIMITED', breakevens: [25807.6]}}};

describe('Trades > Strategies: a suggested pair closes to one line with its Group button', () => {
  it('closes to one line that keeps "Group these legs as one strategy", remembered, and opens again', () => {
    store.clear();
    const grouped = [];
    const view = mount(<StrategyBody strategy={PAIR} kind="suggestion" onConfirm={s => grouped.push(s.suggestion_id)} />);
    press(view.host.querySelector('[data-testid="pair-fold"]'));
    expect(text(view.host)).toMatch(/2 legs · Net debit ₹31,434\.00 paid at entry/);
    expect(view.host.querySelector('[data-testid="strategy-legs"]')).toBeNull();
    press(view.host.querySelector('[data-testid="strategy-confirm"]'));
    expect(grouped).toEqual(['suggest:hedge:NIFTY:LONG']);
    view.unmount();
    const again = mount(<StrategyBody strategy={PAIR} kind="suggestion" onConfirm={() => {}} />);
    expect(again.host.querySelector('[data-folded="true"]')).not.toBeNull();
    press(again.host.querySelector('[data-testid="pair-fold"]'));
    expect(again.host.querySelector('[data-testid="strategy-legs"]')).not.toBeNull();
    again.unmount();
  });
  it('the control reads Hide / Show, never a word of an order, and the folded line keeps "nothing is sent to Kite"', () => {
    store.clear();
    const view = mount(<StrategyBody strategy={PAIR} kind="suggestion" onConfirm={() => {}} />);
    const fold = view.host.querySelector('[data-testid="pair-fold"]');
    expect(fold.textContent).toBe('Hide');
    expect(fold.getAttribute('aria-label')).toBe('Hide this card: view only, your legs are not changed');
    press(fold);
    expect(view.host.querySelector('[data-testid="pair-fold"]').textContent).toBe('Show');
    expect(text(view.host)).toContain('nothing is sent to Kite');
    expect(text(view.host)).not.toMatch(/\b(close|exit|square|sell|order)\b/i);
    view.unmount();
    const pair = mount(<HedgeGroup group={GROUP} legs={LEGS} />);
    expect(pair.host.querySelector('[data-testid="hedge-fold"]').textContent).toBe('Hide');
    pair.unmount();
  });
  it('a single leg is not a pair: no Hide control', () => {
    store.clear();
    const one = mount(<StrategyBody strategy={{...PAIR, suggestion_id: undefined, strategy_id: 'one:x', family: 'SINGLE_LEG', structure: 'LONG_CALL'}} kind="single" />);
    expect(one.host.querySelector('[data-testid="pair-fold"]')).toBeNull();
    one.unmount();
  });
});
