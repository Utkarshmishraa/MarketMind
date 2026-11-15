// T-3611 step 6 (owner 14 Nov 2026, market intelligence): the Strategies card shows the trades service's event risk
// lines (scheduled events with a modelled gap, past same-type moves, linked news, what the market already moved) and
// says when the event check could not be read. Fixed SIMULATED answer, static render, no pixels. Fails on the old
// code: the card had no Events block (EventRisk did not exist).
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';

const {EventRisk} = await import('../components/trades/strategies/StrategyCard.jsx');
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;|&#39;/g, "'").replace(/\s+/g, ' ').trim();

describe('T-3611 Strategies card: Events', () => {
  it('lists the event risk lines and the note', () => {
    const risk = {state: 'ok', unread: ['news: not set up'], note: 'Gap numbers are modelled. Information only.',
      lines: ['RBI MPC policy decision 20 Nov: a 1% gap = −₹2,100 down, −₹1,800 up on this strategy (median of 4 past)',
        'Official: RBI press release on liquidity (seen 13 Nov 10:00)']};
    const html = renderToStaticMarkup(<EventRisk risk={risk} />);
    expect(html).toContain('data-testid="strategy-event-risk"');
    const words = text(html);
    expect(words).toContain('Events');
    expect(words).toContain('a 1% gap = −₹2,100 down');
    expect(words).toContain('Not read: news: not set up.');
    expect(words).toContain('Gap numbers are modelled');
  });

  it('says when the event check is unavailable and shows nothing without one', () => {
    expect(renderToStaticMarkup(<EventRisk risk={null} />)).toBe('');
    expect(text(renderToStaticMarkup(<EventRisk risk={{state: 'unavailable', reason: 'the event read could not be reached', lines: []}} />)))
      .toContain('Event check unavailable: the event read could not be reached.');
  });
});
