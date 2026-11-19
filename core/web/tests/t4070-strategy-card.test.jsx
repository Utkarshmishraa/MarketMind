// T-4070 (owner 17 Nov 2026): a Strategy idea explains itself on the Desk: what it earns and loses on, why now, the payoff
// picture, the legs, the money (an uncapped loss said in words), what could go wrong, the exit plan, the evidence and one
// button "Add to my basket" (a saved plan: no order path, no button on a read-only screen). Fixed SIMULATED sections shaped
// like the service's card.sections; behaviour, not layout. Each case fails on the old code (no such component).
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';

vi.mock('next/navigation', () => ({usePathname: () => '/ideas', useRouter: () => ({push: () => {}}),
  useSearchParams: () => new URLSearchParams('')}));
const {default: StrategyIdeaCard, capText, legText, moneyLines} = await import('../components/desk/StrategyIdeaCard.jsx');
const {BASKET_PATH} = await import('../components/desk/desk-view-model');
const {caseCards} = await import('../components/desk/DeskView.jsx');

const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ').trim();
const SECTIONS = {
  name: 'NIFTY iron condor', label: 'Strategy idea, not certified', what_it_is: 'Sell an out-of-the-money put and call, buy ones further out.',
  earns_loses: 'Earns if NIFTY stays between 25,100 and 25,700 until 25 Nov; loses outside them.',
  why_now: "Proposed because it suits a market that stays in a range. Read: NIFTY ₹24,000, today's trend up, prices as of 10:00:00 IST.",
  payoff: {spot: 24000, breakevens: [23800, 24200], max_profit: 5000, max_loss: 3000,
    points: [{spot: 23500, pnl: -3000}, {spot: 23800, pnl: 0}, {spot: 24000, pnl: 5000}, {spot: 24200, pnl: 0}, {spot: 24500, pnl: -3000}]},
  legs: [{side: 'Buy', lots: 1, quantity: 75, strike: 23500, type: 'PE', price: 12.5, quoted_at: '10:00:02', name: 'NIFTY26NOV23500PE'},
    {side: 'Sell', lots: 1, quantity: 75, strike: 23800, type: 'PE', price: 40, quoted_at: '10:00:02', name: 'NIFTY26NOV23800PE'}],
  money: {net: 'credit', net_rupees: 2000, max_loss: 3000, max_profit: 2000, loss_capped: true, margin: 110000, share_of_room_pct: 15},
  risks: ['If NIFTY ends outside the breakevens at expiry, you lose up to the max loss.'],
  exit_plan: ['Stop: received ₹2,000, exit if it costs ₹4,000 to close (a loss of ₹2,000)', 'Time limit: 5 sessions, or expiry on 26 Nov, whichever is first.'],
  evidence: {words: 'Not certified: research on 12 past units, modelled prices only'},
  never_an_order: 'MarketMind never places an order: the basket is a saved plan for you to enter in Kite yourself.',
};

describe('T-4070 the Strategy idea card explains itself', () => {
  it('draws every section in the order asked, with no internal codes', () => {
    const html = renderToStaticMarkup(<StrategyIdeaCard strategy={SECTIONS} alertId="a1" readOnly={false} />);
    const words = text(html);
    const order = ['NIFTY iron condor', 'Earns if NIFTY stays between 25,100', 'Why now', 'What it pays at expiry', 'The legs', 'The money',
      'What could go wrong', 'Exit plan', 'Evidence', 'MarketMind never places an order'];
    let at = -1;
    for (const part of order) { const i = words.indexOf(part); expect(i, part).toBeGreaterThan(at); at = i; }
    expect(html).toContain('data-testid="payoff-chart"');
    expect(words).not.toMatch(/[A-Z]+_[A-Z]+|T-\d{3,}/);
    expect(words).toContain('Buy 1 lot (75) 23,500 Put at ₹12.50 · quoted 10:00:02');
  });
  it('says an uncapped loss in words, never a blank or a number', () => {
    expect(capText('not capped')).toBe('not capped');
    expect(capText(3000)).toBe('₹3,000');
    const lines = moneyLines({...SECTIONS.money, max_loss: 'not capped', loss_capped: false, share_of_room_pct: null});
    expect(lines).toContain('Most you can lose: not capped');
    expect(lines.join(' ')).not.toMatch(/room left/);
    expect(moneyLines({...SECTIONS.money, margin: null, margin_note: 'not read: Kite is logged out'})).toContain('Margin: not read: Kite is logged out');
    expect(legText({side: 'Sell', lots: 2, quantity: 150, strike: 25000, type: 'CE', price: 80})).toBe('Sell 2 lots (150) 25,000 Call at ₹80.00');
  });
  it('shows the basket button only to a screen that may write, and only for a saved alert', () => {
    expect(renderToStaticMarkup(<StrategyIdeaCard strategy={SECTIONS} alertId="a1" readOnly={false} />)).toContain('Add to my basket');
    expect(renderToStaticMarkup(<StrategyIdeaCard strategy={SECTIONS} alertId="a1" readOnly />)).not.toContain('Add to my basket');
    expect(renderToStaticMarkup(<StrategyIdeaCard strategy={SECTIONS} alertId={null} readOnly={false} />)).not.toContain('Add to my basket');
    expect(BASKET_PATH).toBe('/api/ideas/strategy-basket');
    expect(BASKET_PATH).not.toMatch(/order|place|execute/);
  });
  it('a Strategy row gets the card in place of the bare legs list', () => {
    const row = {key: 'alert:a1', kind: 'strategy', band: 'watch', label: 'Strategy idea · NIFTY iron condor', status: 'Not certified',
      lines: [], legs: ['Buy 1 lot'], facts: [], case: {why: [], levels: []}, strategy: SECTIONS, alert_id: 'a1'};
    const ids = caseCards(row).map(c => c.id);
    expect(ids).toContain('row-strategy');
    expect(ids).not.toContain('row-legs');
    expect(caseCards({...row, strategy: null}).map(c => c.id)).not.toContain('row-strategy');
  });
});
