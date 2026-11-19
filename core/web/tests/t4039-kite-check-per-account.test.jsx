// T-4039 (live 17 Nov 2026: one combined "Check against Kite · match" shown alike under A, B and Both): the trades service
// now serves each Kite account's own check; under Both the card shows A's and B's side by side, and its heading names
// each account's word. Fails on the old code (no accounts blocks, no heading words). Fixture values only.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import KiteCheck, {kiteCheckWord} from '../components/trades/KiteCheck.jsx';

const A = {id: 'primary', letter: 'a', label: 'Account A', role: 'tracked'};
const B = {id: 'second', letter: 'b', label: 'Account B (main)', role: 'book'};
const block = (account, word, total) => ({account, state: word, word, kite_total: total, mm_total: total, rows: [], covers: [account]});
const both = {state: 'ok', accounts: [block(A, 'differences', 9000), block(B, 'match', 2300)]};

describe('Check against Kite: one check per account', () => {
  it('Both: each account has its own block, never one mixed total', () => {
    const out = renderToStaticMarkup(<KiteCheck part={both} />);
    expect(out.match(/data-testid="kite-check"/g)).toHaveLength(2);
    expect(out).toContain('Account A (tracked) only');
    expect(out).toContain('Account B (main) only');
  });
  it('the heading names each account with its own word', () => {
    expect(kiteCheckWord(both)).toBe('Account A (tracked) differences · Account B (main) match');
  });
  it('one account: the one word, as before', () => {
    expect(kiteCheckWord(block(B, 'match', 1))).toBe('match');
    expect(kiteCheckWord(undefined)).toBe('');
  });
});
