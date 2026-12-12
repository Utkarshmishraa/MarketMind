// T-3760: the "Your record by kind" card on Trades > History says the trades service's read
// (core/trades/record_by_kind.py) in plain words: each kind's trades, won and lost, net after charges, average; a kind
// under the minimum says "not enough trades yet to read a rate" and never shows a rate; from the minimum the rate shows
// with its interval; with Both each account is its own table, named; the label says it is your own record, not advice.
// Old behaviour: no such card on History. Fixed answer, no network, no pixels.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {RecordByKindBody, rateWords} from '../components/trades/RecordByKind';
import {tradesCards} from '../components/trades/TradesPage';

const CODE = /\bT-\d|\b[A-Z][A-Z0-9]*_[A-Z0-9_]+\b|instrument=|contract=/;
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');

const group = (kind, words, extra = {}) => ({kind, words, trades: 4, n: 4, unknown_net: 0, wins: 3, losses: 1,
  net_total: 1200, avg_net: 300, median_net: 250, avg_hold_min: 42, worst_loss: -400, min_n: 30, enough: false,
  note: 'Not enough trades yet to read a rate (4 of 30 trades).', as_of: '2026-11-18T06:30:00+00:00', ...extra});
const BIG = {trades: 36, n: 36, wins: 15, losses: 21, enough: true, win_rate: 0.4167, win_rate_interval: [0.27, 0.58],
  avg_net: -690, avg_net_interval: [-1100, -250], note: undefined};

const block = (id, letter, label, rows) => ({account: {id, letter, label, role: 'book'}, trades: rows[0]?.trades || 0,
  as_of: '2026-11-18T06:30:00+00:00', rows});
const ROWS = [
  {...group('', 'All your closed trades', BIG), parts: []},
  {...group('instrument=index,contract=call,direction=bought', 'Index calls bought'),
    parts: [{...group('instrument=index,contract=call,direction=bought,entry=late', 'entered from 13:00'), by: 'entry'},
      {...group('instrument=index,contract=call,direction=bought,hold=under_30m', 'held under 30 min'), by: 'hold'}]},
];
const READ = {as_of: '2026-11-18T06:30:00+00:00', min_n: 30, source: 'PERSONAL',
  label: 'Your own record: what your closed trades did, after charges. Not advice and not a prediction.',
  help: 'A rate is shown only for a kind with at least 30 trades.', accounts: [block('second', 'b', 'Account B', ROWS)]};

describe('Trades > History: Your record by kind', () => {
  it('says each kind in plain words with its figures after charges, labelled as your own record', () => {
    const words = text(render(<RecordByKindBody data={READ} />));
    expect(words).toMatch(/Your own record: what your closed trades did, after charges\. Not advice and not a prediction\./);
    expect(words).toMatch(/Index calls bought/);
    expect(words).toMatch(/4 · 3 won · 1 lost/);
    expect(words).toMatch(/Index calls bought: by entry time, days to expiry and hold/);
    expect(words).toMatch(/entered from 13:00/);
    expect(words).toMatch(/As of/);
    expect(words).not.toMatch(CODE);                      // no kind keys or internal codes on screen
    expect(words).not.toMatch(/you should|…/i);           // never advice, never a cut-off text
  });
  it('a kind under the minimum shows no rate; from the minimum the rate carries its interval', () => {
    const small = group('k', 'Index calls bought');
    expect(rateWords(small)).toBe('not enough trades yet to read a rate');
    expect(rateWords({...small, win_rate: 0.75})).toBe('not enough trades yet to read a rate');   // never shown under n 30
    expect(rateWords(group('k', 'All', BIG))).toBe('42% won (likely 27% to 58%)');
    const html = render(<RecordByKindBody data={READ} />);
    const rates = [...html.matchAll(/data-testid="record-rate">([^<]*)</g)].map(m => m[1]);
    expect(rates[0]).toBe('42% won (likely 27% to 58%)');
    expect(rates.slice(1).every(r => r === 'not enough trades yet to read a rate')).toBe(true);
  });
  it('with Both each account is its own table, named; an account with no trade says so', () => {
    const both = {...READ, accounts: [block('primary', 'a', 'Account A', []), block('second', 'b', 'Account B', ROWS)]};
    const html = render(<RecordByKindBody data={both} />);
    expect([...html.matchAll(/data-account="(\w)"/g)].map(m => m[1])).toEqual(['a', 'b']);
    const words = text(html);
    expect(words).toMatch(/Account A No closed trade recorded yet in this account\./);
    expect(words).toMatch(/Account B/);
  });
  it('says loading and an unreadable read in words', () => {
    expect(text(render(<RecordByKindBody data={null} />))).toMatch(/Reading your record/);
    expect(text(render(<RecordByKindBody data={null} error="trades did not answer" />)))
      .toMatch(/Your record could not be read: trades did not answer/);
  });
  it('sits on History right after the last 30 days', () => {
    const cards = tradesCards({view: {parts: {}}, selected: null, now: 0, tab: 'history'});
    const ids = cards.map(c => c.id);
    expect(ids.slice(0, 2)).toEqual(['results', 'record-by-kind']);
    expect(cards[1].w).toBe(3);
  });
});
