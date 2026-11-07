// T-2561 (owner 31 Oct): while the Options page's first OI read is pending every card shows its title and its loading
// state (the ladder's own, the ATM ±2 cards' reserved skeletons, the shared Loading), never a blank box. The page passed
// NO card until OI answered (optionsScreen cards=[]), so the first paint was an empty grid. Fails on the old code: no
// card is drawn. Pending query fixture (OI, ATM ±2 and quotes all waiting), fixed clock, the first render.
import {describe, expect, it} from 'vitest';
import {renderWithQuery} from './support/render-query';
import {FIXTURE_RENDERERS, SCREEN_DATA} from './market-insight-screen-fixtures.jsx';
import {InsightScreenView, optionsScreen} from '../components/market-insight/InsightScreen.jsx';
import * as F from './market-insight-fixtures.js';
import {expectPendingCards, gridCards} from './support/card-skeleton.js';

const actions = new Proxy({}, {get: () => () => {}});
const UI = {bandWhy: '', aWhy: false, term: '', tour: 0, learn: false};
const WAIT = {data: null, error: '', loading: true};

const render = data => renderWithQuery(<InsightScreenView symbol="NIFTY" symbols={['NIFTY', 'BANKNIFTY']} pair="NIFTY_BANKNIFTY" q="q1" strike={null} drawer={null}
  now={F.NOW} actions={actions} renderers={FIXTURE_RENDERERS} staleAfter={F.CONTEXT_CONFIG.stale_after_seconds} ui={UI} data={{...SCREEN_DATA, ...data}} />);

describe('T-2561 Options cards while the OI read is pending', () => {
  it('every card is drawn with its title; each card fed by a read shows a loading state (no empty body)', () => {
    const html = render({oi: WAIT, atm: WAIT, chain: WAIT});
    const ids = gridCards(html).map(c => c.id);
    expect(ids).toEqual(expect.arrayContaining(['ladder', 'change', 'signals', 'means', 'iv', 'find']));
    // Find a contract is the search and its tools (no read), drawn whole; every other card is loading
    const reading = ids.filter(id => id === 'ladder' || id === 'change' || id === 'signals' || id === 'means' || id === 'iv');
    const cards = gridCards(html);
    expectPendingCards(cards.filter(c => reading.includes(c.id)).map(c => `<article data-card="${c.id}"><h3 class="ui-card-title">${c.title}</h3><div data-card-body="">${c.body}</div></article>`).join(''), reading);
    expect(cards.find(c => c.id === 'ladder').title).toBe('Positions by strike');
    expect(cards.find(c => c.id === 'find').body).toContain('data-testid="mi-tools"');
  });

  it('before OI answers the ATM ±2 cards say loading in their reserved boxes, never "no near-price rows"', () => {
    // the ATM ±2 read has not answered either (no data, no error, not flagged loading by its caller yet)
    const html = render({oi: WAIT, atm: {data: null, error: '', loading: false}});
    const signals = gridCards(html).find(c => c.id === 'signals');
    expect(signals.body).toMatch(/data-reserved-lines="3"/);   // T-3218: the one lead line's box
    expect(signals.body).toContain('role="status"');
    expect(signals.body).not.toContain('near-price-pending');
  });

  // T-2561 (1 Nov, after the revert): nothing moves when the reads land. The ladder's skeleton is the answer's shape (head,
  // columns, its 21 rows, legend) so its card keeps its height at every width; What this means keeps one box; the ladder's
  // chips wait for OI (their words changed width); Find a contract keeps its urgency until the settings and the catalogue
  // have both answered.
  it('draws the ladder as its 21-row skeleton, keeps What this means in its box, and no ladder chip yet', () => {
    const cards = gridCards(render({oi: WAIT, atm: WAIT, chain: WAIT}));
    const ladder = cards.find(c => c.id === 'ladder').body;
    expect((ladder.match(/data-skeleton=""/g) || []).length).toBe(21);
    expect(ladder).toMatch(/role="status"/);
    expect(cards.find(c => c.id === 'means').body).toMatch(/data-reserved-lines="3"/);
    const placed = gridCards(render({}));
    expect(placed.find(c => c.id === 'means').body).toMatch(/data-reserved-lines="3"/);   // the same box once answered
    const pending = optionsScreen({symbol: 'NIFTY', symbols: ['NIFTY'], pair: 'NIFTY_BANKNIFTY', q: 'q1', ui: UI, now: F.NOW, actions,
      renderers: FIXTURE_RENDERERS, data: {...SCREEN_DATA, oi: WAIT}});
    expect(pending.cards.find(c => c.id === 'ladder').chip).toBeNull();
  });

  it('Find a contract keeps its urgency until both the settings and the catalogue have answered', () => {
    const screen = data => optionsScreen({symbol: 'NIFTY', symbols: ['NIFTY'], pair: 'NIFTY_BANKNIFTY', q: 'q1', ui: UI, now: F.NOW, actions,
      renderers: FIXTURE_RENDERERS, data: {...SCREEN_DATA, ...data}}).cards.find(c => c.id === 'find').urgency;
    const broken = {data: null, error: '', loading: false};   // the settings answered with nothing usable (cfg null)
    expect(screen({config: broken, catalogue: WAIT})).toBe('info');   // the catalogue still pending: held
    expect(screen({config: broken, catalogue: {data: {items: []}, error: '', loading: false}})).toBe('act');
  });

  it('the live page inserts the pending cards one frame after it mounts (never in the placeholder frame)', () => {
    const first = optionsScreen({symbol: 'NIFTY', symbols: ['NIFTY'], pair: 'NIFTY_BANKNIFTY', q: 'q1', ui: UI, now: F.NOW, actions,
      renderers: FIXTURE_RENDERERS, data: {...SCREEN_DATA, oi: WAIT}, drawPending: false});
    expect(first.cards).toEqual([]);
  });
});
