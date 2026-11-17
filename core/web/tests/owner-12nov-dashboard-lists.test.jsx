// Owner 12 Nov 2026 (second pass on Home pick lists): the "how the last list did" card is back (what worked and
// what did not), every pick list is a grid of compact tiles (name and side chip, numbers as chips, one short line; the
// long sentences in the card's detail popup), and the list built in session for the next one is always a card of its
// own, saying why it is empty. SIMULATED /premarket-plan answers; behaviour and structure, never pixels.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {watchlistCards} from '../components/dashboard/pickCards';

const PICK = (symbol, close, prev, side, level) => ({symbol, close, previous_close: prev,
  plain: {direction: side === 'PE' ? 'PE, bearish' : 'CE, bullish', why: `A long sentence about why ${symbol} was picked.`,
    trigger: `Option buy if it goes past ${level}.`, record: 'Past-data test: 120 trades made ₹46 each after costs.'},
  live: {state: 'WAITING', at: 'Wed 11 Nov close', triggers: [{level, side}]}});
const RESULTS = {state: 'READY', note: 'No result yet: this list is for Thu 12 Nov, and that session has not opened.',
  title: "How Wed 11 Nov's list did", as_of: 'At the close of Wed 11 Nov', source: 'Recorded day candles',
  summary: {text: 'Wed 11 Nov list: 1 of 2 worked.'},
  picks: [{symbol: 'BANKBARODA', verdict: 'WORKED', verdict_word: 'Worked', verdict_text: 'Went above 260.01 and closed above it. It opened past the level.',
    move: {call: 'CE, bullish', pct: 5.23, word: 'with the call', since: 'since Mon close', at: 'Wed 11 Nov close'}, also: [], metrics: []},
  {symbol: 'SBIN', verdict: 'FADED', verdict_word: 'Did not hold', verdict_text: 'Went above 800.00 but closed back below it.',
    move: {call: 'CE, bullish', pct: -0.8, word: 'against the call', since: 'since Mon close', at: 'Wed 11 Nov close'}, also: [], metrics: []}]};
const BLOCK = {state: 'UPCOMING', desk_visible: true, label: 'RESEARCH', heading: "For Thu 12 Nov, from Wed 11 Nov's close: 2 picks",
  target_session: '2026-11-12', picks: [PICK('INFY', 1500, 1480, 'CE', 1530), PICK('PNB', 120, 121, 'PE', 118)], results: RESULTS};
const viewOf = (block, extra = {}) => ({desk: {count: 0}, plan: block ? {tomorrow_watchlist: block} : null, readFailures: {}, ...extra});
const byId = (cards, id) => cards.find(c => c.id === id);

describe('owner 12 Nov: how the last list did is back on Home', () => {
  it('is a card of its own when the plan has results, each share a tile with a toned verdict chip', () => {
    const card = byId(watchlistCards(viewOf(BLOCK)), 'watchlist-results');
    expect(card).toBeTruthy();
    expect(card.title).toBe("How Wed 11 Nov's list did");
    const html = render(card.body);
    expect(html).toContain('Wed 11 Nov list: 1 of 2 worked.');
    expect(html.match(/data-testid="watchlist-result"/g)).toHaveLength(2);
    expect(html).toMatch(/data-testid="result-verdict" data-tone="ok">Worked</);
    expect(html).toMatch(/data-testid="result-verdict" data-tone="crit">Did not hold</);
    expect(html).toMatch(/data-testid="result-move" data-move="gain"[^>]*>\+5\.23 %</);
    expect(html).toContain('>Went above 260.01 and closed above it.</div>');   // one short line; the rest in the popup
    expect(render(card.detail)).toContain('It opened past the level.');
  });
});

describe('owner 12 Nov: every pick list is a grid of compact tiles', () => {
  it('the watchlist draws grid items with chips, not paragraphs of reasons', () => {
    const card = byId(watchlistCards(viewOf(BLOCK)), 'watchlist');
    const html = render(card.body);
    expect(html).toContain('data-testid="pick-grid"');
    const tiles = html.match(/<li[^>]*data-testid="pick-row"[\s\S]*?<\/li>/g);
    expect(tiles).toHaveLength(2);
    for (const tile of tiles) {
      expect(tile).not.toContain('<p');
      expect(tile.match(/class="ui-chip"/g).length).toBeGreaterThanOrEqual(3);   // side, price, change / distance
    }
    expect(tiles[0]).toMatch(/data-testid="pick-levels"[^>]*>Up pick</);   // UI WP-2 (spec H4): no option word on a stock list
    expect(tiles[1]).toMatch(/data-testid="pick-change" data-move="loss"/);
    expect(html).not.toContain('was picked');                // the long sentences sit in the popup
    expect(render(card.detail)).toContain('A long sentence about why INFY was picked.');
    expect(card.w).toBe(2);                                    // two grid columns where the grid has them
  });
});

describe('owner 12 Nov: the list built in session is always a card', () => {
  it('says why it is empty when there is no list yet today, and while the plan is read', () => {
    const empty = byId(watchlistCards(viewOf(BLOCK)), 'provisional');
    expect(render(empty.body)).toContain('Built before the close');   // T-4026: no build time served -> no time claimed
    expect(byId(watchlistCards(viewOf(null)), 'provisional')).toBeTruthy();
    expect(render(byId(watchlistCards(viewOf(null, {planLoading: true})), 'provisional').body)).toContain('aria-busy');
  });
  it('shows the provisional list as tiles in its own card, never twice', () => {
    const block = {...BLOCK, provisional: true, heading: 'Provisional · for tomorrow · built 15:10: 2 picks', results: null,
      picks: BLOCK.picks.map(p => ({...p, plain: {...p.plain, day_move: 'Up 2.1 % today so far', hold: 'Hold 2-3 sessions'}}))};
    const cards = watchlistCards(viewOf(block));
    expect(byId(cards, 'watchlist')).toBeUndefined();
    const html = render(byId(cards, 'provisional').body);
    expect(html.match(/data-testid="pick-row"/g)).toHaveLength(2);
    expect(html).toContain('Up 2.1 % today so far · Hold 2-3 sessions');
    expect(render(byId(cards, 'watchlist-results').body)).toContain('No result yet');
  });
});
