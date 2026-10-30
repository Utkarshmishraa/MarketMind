// T-2339: fixture-driven Desk and Trades facts live on their pure component/model boundaries.
import {renderToStaticMarkup} from 'react-dom/server';
import {describe, expect, it} from 'vitest';
import {caseCards} from '../components/desk/deskCards.jsx';
import {executionOf, executionPattern} from '../components/personal/execution.js';

describe('T-976 thin exit facts', () => {
  it('renders each available and unavailable exit fact in fixture order', () => {
    const row = {kind: 'idea', hardToExit: true, hardToExitFacts: [
      {key: 'bid', label: 'Best bid', value: '₹99.5', tone: 'calm'},
      {key: 'ask', label: 'Best ask', value: '₹100.5', tone: 'calm'},
      {key: 'spread_pct', label: 'Spread % of premium', value: '1%', tone: 'calm'},
      {key: 'volume_lots', label: 'Day volume', value: '2 lots', tone: 'action'},
      {key: 'oi_lots', label: 'Open interest', value: '900 lots', tone: 'calm'},
      {key: 'minutes_since_last_trade', label: 'Last trade', value: 'UNAVAILABLE: last trade time was not supplied', tone: 'unknown'},
    ]};
    const cards = caseCards(row, {T: null, steps: [], glossary: {}, test: true, isAcked: () => false, aiCore: null});
    const body = cards.find(item => item.card.id === 'exit-liquidity')?.card.body;
    expect(body?.props['data-testid']).toBe('thin-exit-facts');
    const html = renderToStaticMarkup(body);
    expect(html).toContain('Best bid');
    expect(html).toContain('₹99.5');
    expect(html).toContain('Best ask');
    expect(html).toContain('₹100.5');
    expect(html).toContain('Spread % of premium');
    expect(html).toContain('1%');
    expect(html).toContain('2 lots');
    expect(html).toContain('900 lots');
    expect(html).toContain('UNAVAILABLE: last trade time was not supplied');
    expect(html.indexOf('Best bid')).toBeLessThan(html.indexOf('Best ask'));
    expect(html.indexOf('Best ask')).toBeLessThan(html.indexOf('Spread % of premium'));
  });
});

describe('T-977 execution facts', () => {
  it('formats the order history rows, lesson lines, and range pattern from fixed fixture data', () => {
    const execution = executionOf({execution: {
      status: 'AVAILABLE',
      lesson: 'Your sell waited 58 s.',
      entry_lesson: 'Your buy waited 3 min 37 s.',
      basis: 'Read-only Kite order history and recorded quote tape.',
      entries: [{side: 'BUY', order_type: 'LIMIT', placed_at: '2026-10-16T11:18:57+05:30', filled_at: '2026-10-16T11:22:34+05:30', wait_s: 217,
        limit_price: 2.31, book_at_placement: {bid: 2.39, ask: 2.45, recorded_at: '2026-10-16T11:18:40+05:30'},
        vs_touch: {gap: 0.14, words: 'below the best seller'}, cancelled_attempts: [], liquidity: {day_lots: 13, final: true, band: 'THIN'}}],
      exits: [{side: 'SELL', order_type: 'LIMIT', placed_at: '2026-10-16T12:06:58+05:30', filled_at: '2026-10-16T12:07:56+05:30', wait_s: 58,
        limit_price: 2.05, book_at_placement: {bid: 1.99, ask: 2.05, recorded_at: '2026-10-16T12:06:30+05:30'},
        vs_touch: {gap: 0.06, words: 'above the best buyer'},
        cancelled_attempts: [{status: 'CANCELLED', price: 2.08, placed_at: '2026-10-16T12:04:10+05:30'}],
        liquidity: {day_lots: 13, final: true, band: 'THIN'}}],
    }});
    expect(execution.lesson).toBe('Your sell waited 58 s.');
    expect(execution.entryLesson).toBe('Your buy waited 3 min 37 s.');
    expect(execution.rows.map(row => row.role)).toEqual(['Entry', 'Exit']);
    expect(execution.rows[1]).toMatchObject({order: 'SELL LIMIT', wait: '58 s', limit: '₹2.05',
      book: 'bid ₹1.99 / ask ₹2.05 · recorded 12:06:30', touch: '₹0.06 above the best buyer',
      cancelled: 'cancelled ₹2.08 placed 12:04:10', liquidity: '13 lots all day · thin'});
    expect(executionPattern({text: 'Exits that waited more than 30 s: 2 of 4.', cut_basis: 'display count, not a rule'}))
      .toEqual({text: 'Exits that waited more than 30 s: 2 of 4.', title: 'display count, not a rule'});
    expect(executionOf({execution: {status: 'UNAVAILABLE', reason: 'no order record'}})).toMatchObject({available: false, reason: 'no order record'});
  });
});
