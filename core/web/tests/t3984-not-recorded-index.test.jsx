// T-3984 (live 17 Nov 2026): NIFTY Next 50 / SENSEX 50 are not recorded: one quiet line, no red Retry cards.
// SIMULATED fixtures, fixed clock.
import {describe, expect, it} from 'vitest';
import {renderWithQuery} from './support/render-query';
import {optionsScreen} from '../components/market-insight/InsightScreen.jsx';
import * as F from './market-insight-fixtures.js';

const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/\s+/g, ' ');

describe('T-3984: an index market-data does not record gets one quiet line, no red Retry cards', () => {
  const notTracked = {data: null, error: 'Not tracked for this index', loading: false, reload: () => {}};
  const screen = oi => optionsScreen({symbol: 'NIFTYNXT50', symbols: ['NIFTYNXT50'], pair: null, q: 'q1', strike: null, now: F.NOW, placed: true,
    ui: {bandWhy: '', aWhy: false, term: '', learn: false}, actions: {}, data: {oi, atm: notTracked, chain: notTracked, decision: notTracked, config: F.q(F.CONTEXT_CONFIG)}});
  it('a 404 "Not tracked" is said once, info, with no Retry (old code: four act cards "Could not read option positions")', () => {
    const {cards, untracked} = screen(notTracked);
    expect(untracked).toBe(true);
    expect(cards.map(c => c.id)).toEqual(['notrecorded']);
    expect(cards[0].urgency).toBe('info');
    const html = renderWithQuery(<>{cards.map(c => <div key={c.id}>{c.body}</div>)}</>);
    expect(text(html)).toContain('Option positions are not recorded for NIFTY Next 50');
    expect(html).not.toMatch(/Retry|Could not read/);
  });
  it('a real failure still asks to retry', () => {
    const {cards, untracked} = screen({data: null, error: 'HTTP 503', loading: false, reload: () => {}});
    expect(untracked).toBe(false);
    expect(cards.find(c => c.id === 'ladder').urgency).toBe('act');
  });
});
