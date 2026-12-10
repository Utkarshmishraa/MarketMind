// T-3549 Part 4 (owner 14 Nov 2026: "look forward"): the Strategies card shows what lies ahead of an open strategy (the
// trades service's forward view) and what it does not check. Fixed SIMULATED answer, static render, no pixels. Fails on
// the old code: the card had no "Ahead" block.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';

const {Ahead, aheadLines} = await import('../components/trades/strategies/StrategyCard.jsx');
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;|&#39;/g, "'").replace(/\s+/g, ' ').trim();

describe('T-3549 Strategies card: Ahead', () => {
  it('lists the forward lines and what is not checked', () => {
    const forward = {lines: ['SBIN: enters the 4-session delivery-margin window on Tue 17 Nov (physical settlement on Mon 23 Nov)',
      'Expires in 5 sessions (Mon 23 Nov)', 'F&O ban list: not read for this view'],
    not_covered: 'Not checked here: company results and board meetings; index rebalances'};
    const html = renderToStaticMarkup(<Ahead forward={forward} />);
    expect(html).toContain('data-testid="strategy-ahead"');
    const words = text(html);
    expect(words).toContain('Ahead');
    expect(words).toContain('enters the 4-session delivery-margin window on Tue 17 Nov');
    expect(words).toContain('Not checked here: company results');
  });

  it('shows nothing for an ended strategy and says when the view could not be built', () => {
    expect(renderToStaticMarkup(<Ahead forward={null} />)).toBe('');
    expect(text(renderToStaticMarkup(<Ahead forward={{lines: [], error: 'the forward view could not be built: OSError'}} />)))
      .toContain('could not be built');
  });

  it('names the strategy on a countdown line, so Coming up says which contract expires', () => {
    const leg = (key, expiry) => ({leg_key: key, transaction_side: 'BUY', instrument_type: 'OPTION', option_right: 'CE', strike: 26300, expiry, underlying: 'NIFTY'});
    const one = {legs: [leg('a', '2026-12-15')], underlying: 'NIFTY', forward: {lines: ['Expires in 4 sessions (Tue 15 Dec)', 'Market closed Fri 25 Dec (exchange holiday)']}};
    const two = {legs: [leg('b', '2027-01-25')], underlying: 'BANKNIFTY', forward: {lines: ['Expires in 32 sessions (Mon 25 Jan)', 'Market closed Fri 25 Dec (exchange holiday)']}};
    const lines = aheadLines({single_legs: [one, two]}).lines;
    expect(lines.filter(l => /expires in/.test(l))).toHaveLength(2);
    expect(lines.every(l => !/^Expires/.test(l))).toBe(true);
    expect(lines.filter(l => /^Market closed/.test(l))).toHaveLength(1);   // shared lines still appear once
  });
});
