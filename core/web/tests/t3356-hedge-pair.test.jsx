// T-3356 (P0, board review 12 Nov 2026): the owner's hedged pairs (a long future with its protective long put) showed as
// two trades: each put said "Exit now" on its own premium stop and the BANKNIFTY pair (+48k net) read as a red -23.6k row.
// Now the trades service marks the put "protection" (judged by the pair's stop) and serves the pair as one group with its
// net P&L and worst cases (part open.groups). Old behaviour: no protection word (the put's row said Exit now) and no
// group card. Fixed SIMULATED data, no clock, no pixels.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {nextAction, openPositions, planLine} from '../components/trades/trades-extras';
import {priceLadder} from '../components/trades/price-ladder';
import {HedgeGroup, OpenRow, openOrder} from '../components/trades/TradesList';

const CODE = /\bT-\d|\b[A-Z][A-Z0-9]*_[A-Z0-9_]+\b/;
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');
const PUT = {id: 'bpe', name: 'BANKNIFTY JAN 60000 PE', word: 'protection', stop: 56000, stop_of: 'pair', target: null,
  chips: [], keep: null, file: {time: {}}, now: {price: 852}, pnl: -23584};
const GROUP = {id: 'hedge:BANKNIFTY:LONG', label: 'BANKNIFTY protective put', like: 'behaves like a bought call: the loss is limited, the gain is not', what: 'long BANKNIFTY JAN FUT protected by BANKNIFTY JAN 60000 PE',
  pnl: 48068, stop: 56000, stop_of: 'BANKNIFTY JAN FUT stop', at_stop: -23000, floor: -18424,
  legs: ['bf', 'bpe'], base_ids: ['bf'], breakeven: 58526.4, covered_at: 60000, covered_side: 'below',
  premium_paid: 53424, protection_now: 29820, base_now: 59047.2, pair_entry: 58526.4, pair_now: 59899.2};
const FUT = {id: 'bf', name: 'BANKNIFTY JAN FUT', word: 'hold', pnl: 71652, now: {price: 59047.2}};

describe('Trades: a hedged pair is one position', () => {
  it('a protection leg is kept, never an exit on its own stop', () => {
    expect(nextAction(PUT)).toMatchObject({key: 'hedge', word: 'Keep as protection', text: 'pair stop 56,000.00', now: false});
    expect(planLine({open: [PUT], riskDay: null}).text).toBe('Daily limit not known · 1 open: hold');
    const html = render(<OpenRow row={PUT} now={0} selected={false} onSelect={() => {}} />);
    expect(text(html)).toMatch(/Next: Keep as protection/);
    expect(text(html)).not.toMatch(/Exit/);
  });
  it('the pair card shows the net, the pair stop and the worst cases in plain words', () => {
    const html = render(<HedgeGroup group={GROUP} />);
    expect(html).toContain('data-testid="hedge-group"');
    const words = text(html);
    expect(words).toMatch(/BANKNIFTY protective put/);   // owner 17 Nov 2026: the market's name, not 'hedged pair'
    expect(words).toMatch(/behaves like a bought call/);
    expect(words).toMatch(/Pair stop 56,000\.00/);
    expect(words).toMatch(/At the stop/);
    expect(words).toMatch(/Most it can lose/);
    expect(words).not.toMatch(CODE);
  });
  // owner 12 Nov 2026: "6 cards as holding while i can not click two": one combined card per pair, clickable, legs inside
  it('a pair is one clickable card with its legs inside, and the list counts positions, not legs', () => {
    const solo = {id: 'x', name: 'SBIN NOV FUT', word: 'hold', pnl: 10};
    const {pairs, alone} = openPositions([GROUP], [FUT, PUT, solo]);
    expect(pairs).toHaveLength(1);
    expect(pairs[0].legs.map(r => r.id)).toEqual(['bf', 'bpe']);
    // owner 17 Nov 2026: "hedged pair must be kept at bottom its blocking my trades": single positions first, pairs last
    expect(openOrder({pairs, alone}).map(x => x.kind === 'pair' ? x.pair.group.id : x.row.id)).toEqual(['x', 'hedge:BANKNIFTY:LONG']);
    expect(alone.map(r => r.id)).toEqual(['x']);
    expect(openPositions([GROUP], [solo]).pairs).toEqual([]);   // every leg filtered out: no empty pair
    const picked = [];
    const html = render(<HedgeGroup group={GROUP} legs={pairs[0].legs} onSelect={id => picked.push(id)} />);
    expect(html).toContain('data-testid="hedge-open"');
    expect((html.match(/data-testid="hedge-leg"/g) || []).length).toBe(2);
    const words = text(html);
    expect(words).toMatch(/Pair entry 58,526\.40/);
    expect(words).toMatch(/Pair now 59,899\.20/);
    expect(words).toMatch(/Break-even 58,526\.40/);
    expect(words).toMatch(/Covered below 60,000\.00/);
    expect(words).toMatch(/Protection paid .* worth/);
    expect(words).toMatch(/Protection · Bank NIFTY Jan 60000 Put/);   // T-3939: the page's one short contract name
    expect(words).toMatch(/long Bank NIFTY Jan future protected by Bank NIFTY Jan 60000 Put/);
    expect(words).not.toMatch(CODE);
  });
  // owner 12 Nov 2026 ("values in card are not matching"): the put's ladder priced the pair stop 24,810 (a future's
  // price) as the put's own: +15.8 lakh at the stop. The pair stop is a line on the future, never a rung with money.
  it("the protection leg's price ladder never prices the pair stop as the option", () => {
    const put = {...PUT, entry: 483.6, quantity: 65, lot_size: 65, side: 'BUY', now: {price: 372.5}, stop: 24810};
    const stop = priceLadder(put).rungs.find(r => r.key === 'stop');
    expect(stop).toMatchObject({label: 'Pair stop', missing: true, price: null, rupees: null, perLot: null});
    expect(stop.note).toMatch(/24810\.00 on the protected future/);
  });
});
