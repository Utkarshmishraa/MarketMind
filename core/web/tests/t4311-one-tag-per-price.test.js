// T-4311 (live 10 Dec 2026): the option view's underlying pane tagged 'DAY L 25,832.65' and 'ORL 25,832.65' apart.
import {describe, expect, it} from 'vitest';
import {oneTagPerPrice} from '../components/market-insight/CandlesChart';

describe('one axis tag per price', () => {
  it('lines at one price share a tag that names them all; other prices keep their own', () => {
    const out = oneTagPerPrice([{title: 'DAY L 25,832.65', price: 25832.65}, {title: 'ORL 25,832.65', price: 25832.65},
      {title: 'PDL 25,840.2', price: 25840.2}]);
    expect(out.map(l => [l.tagged, l.title])).toEqual([[true, 'ORL · DAY L 25,832.65'], [false, ''], [true, 'PDL 25,840.2']]);
  });
});
