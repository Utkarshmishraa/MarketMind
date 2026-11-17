// T-3848 (live 17 Nov 2026: "Check against Kite · match" was one combined check shown alike under A, B and Both, with no
// account named): the card says which accounts the one check covers: two accounts are "one check of A and B
// together" under any choice; one account is named. Fails on the old code (no such line). Fixture values only.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import KiteCheck, {KiteCheckCovers} from '../components/trades/KiteCheck.jsx';

const A = {id: 'primary', letter: 'a', label: 'Account A', role: 'tracked'};
const B = {id: 'second', letter: 'b', label: 'Account B (main)', role: 'book'};
const part = covers => ({state: 'match', word: 'match', kite_total: 100, mm_total: 100, rows: [], covers});

describe('Check against Kite: what it covers', () => {
  it('two accounts: one check of both together', () => {
    const out = renderToStaticMarkup(<KiteCheck part={part([B, A])} />);
    expect(out).toContain('One check of Account B (main) and Account A (tracked) together');
  });
  it('one account: named', () => {
    expect(renderToStaticMarkup(<KiteCheckCovers covers={[B]} />)).toContain('Account B (main) only');
  });
  it('an older answer without covers draws no line', () => {
    expect(renderToStaticMarkup(<KiteCheck part={part(undefined)} />)).not.toContain('kite-check-covers');
  });
});
