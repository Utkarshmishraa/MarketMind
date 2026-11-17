// T-3527 (owner 14 Nov 2026, multi-leg strategies Phase 2): the Trades > Strategies card. Fixed SIMULATED workbench
// answers shaped like GET /api/trades/personal/strategy-workbench, static render, no pixels. Fails on the old code: there
// was no Strategies view, no strategy card and no payoff chart.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {renderWithQuery} from './support/render-query.jsx';

vi.mock('next/navigation', () => ({usePathname: () => '/trades', useRouter: () => ({push: () => {}}),
  useSearchParams: () => new URLSearchParams('tab=strategies')}));
const {StrategyBody, strategyCards} = await import('../components/trades/strategies/StrategyCard.jsx');
const {StrategiesBoard} = await import('../components/trades/strategies/StrategiesView.jsx');
const {confirmBody} = await import('../hooks/useStrategyWorkbench.ts');
const {PAGE_TABS} = await import('../components/shell/nav.js');

const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;|&#39;/g, "'").replace(/\s+/g, ' ').trim();
const between = (html, testid) => text((new RegExp(`data-testid="${testid}"[^>]*>(.*?)</dd>`).exec(html) || [])[1] || '');

const LEGS = [
  {leg_key: 'PERSONAL_LEG:lc', ref_kind: 'PERSONAL_LEG', transaction_side: 'BUY', instrument_type: 'OPTION', option_right: 'CE',
    strike: 25000, expiry: '2026-11-24', quantity: 75, tradingsymbol: 'NIFTY26NOV25000CE'},
  {leg_key: 'PERSONAL_LEG:sc', ref_kind: 'PERSONAL_LEG', transaction_side: 'SELL', instrument_type: 'OPTION', option_right: 'CE',
    strike: 25200, expiry: '2026-11-24', quantity: 75, tradingsymbol: 'NIFTY26NOV25200CE'},
];
const CURVE = [{spot: 24500, pnl: -4500}, {spot: 25000, pnl: -4500}, {spot: 25060, pnl: 0}, {spot: 25200, pnl: 10500}, {spot: 25600, pnl: 10500}];
const NOTE = 'Margin is the capital the broker blocks, not the maximum loss: read the payoff\'s max loss for that';
const MARK = {state: 'ok', quality: 'LIVE', greeks_label: 'MODELLED', underlying: {price: 25050, quality: 'LIVE'},
  totals: {delta: 31.2, gamma: 0.0012, vega: 210.5, theta_session: -380.25, value: 4875, pnl: 375}, incomplete: {}};
const STRESS = {state: 'ok', label: 'MODELLED', grid: [
  {move_pct: -1, iv_shift_points: 0, change: -900}, {move_pct: 0, iv_shift_points: 0, change: 0}, {move_pct: 1, iv_shift_points: 0, change: 1100},
  {move_pct: -1, iv_shift_points: 5, change: -700}, {move_pct: 0, iv_shift_points: 5, change: 150}, {move_pct: 1, iv_shift_points: 5, change: 1000}],
  decay: {sessions: 1, change: -380.25}, gaps: [{gap_pct: -5, change: -4100}, {gap_pct: 5, change: 5600}]};
const SPREAD = {strategy_id: 'strat:abc', source: 'PERSONAL', underlying: 'NIFTY', structure: 'LONG_CALL + SHORT_CALL', legs: LEGS,
  pnl: {total: 900, realised: 0, unrealised: 900, reason: null},
  math: {state: 'ok', reason: null, information_only: true,
    payoff: {state: 'ok', label: 'EXACT', net_premium: 4500, net: 'DEBIT', max_profit: 10500, max_loss: 4500, breakevens: [25060], unavailable: {}},
    curve: CURVE, mark: MARK, stress: STRESS,
    margin: {state: 'ok', initial: 52000, final: 31000, benefit: 21000, note: NOTE}}};
const NAKED = {strategy_id: 'one:PERSONAL_LEG:nk', source: 'PERSONAL', underlying: 'NIFTY', structure: 'SHORT_CALL',
  legs: [{...LEGS[1], leg_key: 'PERSONAL_LEG:nk', strike: 26000}], pnl: {total: 150, realised: 0, unrealised: 150},
  math: {...SPREAD.math, payoff: {state: 'ok', net_premium: -1500, net: 'CREDIT', max_profit: 1500, max_loss: 'UNLIMITED', breakevens: [26020], unavailable: {}},
    margin: {state: 'not_read', reason: "Kite's basket margin is read for a strategy of 2 to 4 legs", note: NOTE}}};
const UNKNOWN_IDEA = {strategy_id: 'strat:idea', source: 'IDEA', underlying: 'NIFTY', structure: 'LONG_CALL + SHORT_CALL', legs: LEGS,
  pnl: {total: null, reason: 'an idea or paper leg has no fill in the tracker: its P&L is the modelled mark, not a booked figure'},
  math: {state: 'unavailable', reason: 'NIFTY26NOV25200CE is closed: the payoff covers open legs only',
    payoff: {state: 'unavailable', reason: 'NIFTY26NOV25200CE is closed: the payoff covers open legs only'}, curve: [],
    mark: {state: 'unavailable', reason: 'NIFTY26NOV25200CE is closed: the payoff covers open legs only'},
    stress: {state: 'unavailable', reason: 'no underlying price'}, margin: {state: 'not_read', reason: 'market-data answered 503', note: NOTE}}};

describe('T-3527 a strategy card', () => {
  it('shows a debit spread: its legs, net debit, max profit, max loss, breakeven, P&L, Greeks, margin, chart and stress', () => {
    const html = renderToStaticMarkup(<StrategyBody strategy={SPREAD} kind="confirmed" />);
    const t = text(html);
    expect(t).not.toContain('long call + short call');   // UI spec TS3: the structure is the card's title, never repeated in the body
    expect(t).toMatch(/BUY CE 25,000 24 Nov 2026 75/);
    expect(t).toMatch(/SELL CE 25,200 24 Nov 2026 75/);
    expect(between(html, 'strategy-net')).toBe('Net debit ₹4,500.00 paid at entry');
    expect(between(html, 'strategy-max-profit')).toBe('₹10,500.00 at expiry');
    expect(between(html, 'strategy-max-loss')).toBe('₹4,500.00 at expiry');
    expect(between(html, 'strategy-breakevens')).toBe('25,060 at expiry');
    expect(between(html, 'strategy-pnl')).toContain('+₹900.00');
    expect(between(html, 'strategy-margin')).toContain('₹31,000.00');
    expect(html).toContain('not the maximum loss');   // margin is never shown as the loss (T-3811: said once, as the margin's tooltip)
    expect(between(html, 'strategy-max-loss')).not.toContain('31,000');
    expect(t).toMatch(/Delta 31\.2 Gamma 0\.0012 Vega 210\.5 Theta \/ session −?-?380\.25/);
    expect(html).toContain('data-testid="payoff-chart"');
    expect(html).toContain('data-testid="strategy-stress"');
    expect(t).toContain('IV +5 pts');
    expect(html).toContain('data-label="MODELLED"');                             // Greeks are labelled modelled
  });

  it('says an unlimited loss in words, never a number', () => {
    const html = renderToStaticMarkup(<StrategyBody strategy={NAKED} kind="single" />);
    expect(between(html, 'strategy-max-loss')).toContain('Unlimited');
    expect(between(html, 'strategy-max-loss')).not.toMatch(/₹|\d/);
    expect(between(html, 'strategy-net')).toBe('Net credit ₹1,500.00 received at entry');
    expect(between(html, 'strategy-margin')).toContain('Not read');
  });

  it('shows unknown as unknown with its reason, never 0', () => {
    const html = renderToStaticMarkup(<StrategyBody strategy={UNKNOWN_IDEA} kind="confirmed" />);
    const t = text(html);
    expect(t).toContain('Figures unknown: NIFTY26NOV25200CE is closed');
    for (const id of ['strategy-net', 'strategy-max-profit', 'strategy-max-loss', 'strategy-breakevens', 'strategy-pnl']) {
      expect(between(html, id)).toContain('Unknown');
      expect(between(html, id)).not.toMatch(/₹0\.00/);
    }
    expect(between(html, 'strategy-pnl')).toContain('no fill in the tracker');
    expect(t).toMatch(/Delta Unknown Gamma Unknown Vega Unknown Theta \/ session Unknown/);
    expect(t).toContain('Stress: unknown (no underlying price)');
    expect(html).toContain('data-testid="payoff-none"');
    expect(t).toContain("An idea, not your trade");
  });

  it('labels stale and market-closed inputs', () => {
    const stale = renderToStaticMarkup(<StrategyBody strategy={{...SPREAD, math: {...SPREAD.math, mark: {...MARK, quality: 'STALE'}}}} />);
    expect(stale).toContain('data-label="STALE"');
    expect(text(stale)).toContain('Stale prices');
    const closed = renderToStaticMarkup(<StrategyBody strategy={{...SPREAD, math: {...SPREAD.math, mark: {...MARK, quality: 'OFF_MARKET'}}}} />);
    expect(text(closed)).toContain('Market closed: last prices');
  });

  it('has no order controls: only the owner\'s grouping buttons, which say nothing goes to Kite', () => {
    const suggestion = {...SPREAD, suggestion_id: 'suggest:1', strategy_id: undefined, leg_keys: ['PERSONAL_LEG:lc', 'PERSONAL_LEG:sc']};
    const cards = strategyCards({suggestions: [suggestion], strategies: [SPREAD], single_legs: [NAKED]},
      {onConfirm: () => {}, onDissolve: () => {}});
    expect(cards.map(c => [c.id, c.urgency])).toEqual([['suggest:1', 'watch'], ['strat:abc', 'info'], ['one:PERSONAL_LEG:nk', 'info']]);
    const html = cards.map(c => renderToStaticMarkup(c.body)).join('');
    const buttons = [...html.matchAll(/<button[^>]*>(.*?)<\/button>/g)].map(m => text(m[1]));
    // owner 17 Nov 2026: the suggested pair also has its Hide (a view control: it folds the card, nothing more)
    expect(buttons).toEqual(['Hide', 'Group these legs as one strategy', 'Ungroup (legs stay as they are)']);
    expect(buttons.filter(b => /close|exit|square|sell|buy|order/i.test(b))).toEqual([]);   // no button reads as an order
    // every card with any button (the Hide button included) says nothing is sent to Kite
    for (const c of cards) {
      const one = renderToStaticMarkup(c.body);
      if (/<button/.test(one)) expect(text(one)).toContain('nothing is sent to Kite');
    }
    expect(text(html)).toContain('nothing is sent to Kite');
    expect(text(html)).not.toMatch(/\b(place|buy now|sell now|square off|exit now|order)\b/i);
    const plain = renderToStaticMarkup(<StrategyBody strategy={SPREAD} />);       // no handler (not the owner): no button
    expect(plain).not.toContain('<button');
  });

  it('confirms a suggestion with its personal legs and roles', () => {
    expect(confirmBody({suggestion_id: 'suggest:h', family: 'PROTECTIVE_HEDGE', leg_keys: ['PERSONAL_LEG:nf', 'PERSONAL_LEG:npe'],
      roles: {'PERSONAL_LEG:nf': 'BASE', 'PERSONAL_LEG:npe': 'PROTECTION'}})).toEqual({
      legs: [{position_id: 'nf', role: 'BASE'}, {position_id: 'npe', role: 'PROTECTION'}], suggestion_id: 'suggest:h', family: 'PROTECTIVE_HEDGE'});
  });

  it('is a Trades tab with its own states', () => {
    expect(PAGE_TABS.trades.map(t => t.href)).toContain('/trades?tab=strategies');
    expect(renderWithQuery(<StrategiesBoard data={null} error="HTTP 503" />)).toContain('data-testid="strategies-unreadable"');
    expect(renderWithQuery(<StrategiesBoard data={{strategies: [], single_legs: [], suggestions: []}} />)).toContain('data-testid="strategies-empty"');
    const html = renderWithQuery(<StrategiesBoard data={{label: 'x', strategies: [SPREAD], single_legs: [], suggestions: []}} />);
    expect(html).toContain('data-testid="strategy-card"');
  });
});
