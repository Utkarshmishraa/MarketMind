// T-3356 (P0, board review 12 Nov 2026): the owner's hedged pairs (a long future with its protective long put) showed as
// two trades: each put said "Exit now" on its own premium stop and the BANKNIFTY pair (+48k net) read as a red -23.6k row.
// Now the trades service marks the put "protection" (judged by the pair's stop) and serves the pair as one group with its
// net P&L and worst cases (part open.groups). Old behaviour: no protection word (the put's row said Exit now) and no
// group card. Fixed SIMULATED data, no clock, no pixels.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {nextAction, planLine} from '../components/trades/trades-extras';
import {HedgeGroup, OpenRow} from '../components/trades/TradesList';

const CODE = /\bT-\d|\b[A-Z][A-Z0-9]*_[A-Z0-9_]+\b/;
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');
const PUT = {id: 'bpe', name: 'BANKNIFTY JAN 60000 PE', word: 'protection', stop: 56000, stop_of: 'pair', target: null,
  chips: [], keep: null, file: {time: {}}, now: {price: 852}, pnl: -23584};
const GROUP = {id: 'hedge:BANKNIFTY:LONG', label: 'BANKNIFTY hedged pair', what: 'long BANKNIFTY JAN FUT protected by BANKNIFTY JAN 60000 PE',
  pnl: 48068, stop: 56000, stop_of: 'BANKNIFTY JAN FUT stop', at_stop: -23000, floor: -18424};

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
    expect(words).toMatch(/BANKNIFTY hedged pair/);
    expect(words).toMatch(/Pair stop 56,000\.00/);
    expect(words).toMatch(/At the stop/);
    expect(words).toMatch(/Most it can lose/);
    expect(words).not.toMatch(CODE);
  });
});
