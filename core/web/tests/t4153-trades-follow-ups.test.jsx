// T-4153 (follow-ups of the 19 Nov 2026 trades batch), the two the page owns:
// (1) every Console tradebook import said "Imported —": the card read `imported`, the server answers `inserted`;
// (2) the next action said "Book part at T1" whichever target was reached: it now names the highest target the
//     trade's file records as reached (a planned target or one not reached never counts).
// Fixed SIMULATED rows; behaviour, not layout. Fails on the old code: "Imported —" and "Book part at T1".
import {describe, expect, it} from 'vitest';
import {importCounts} from '../components/trades/TradebookImport.jsx';
import {nextAction} from '../components/trades/trades-extras.js';

const OPEN = {id: 'P1', name: 'NIFTY 25300 CE', word: 'target hit', entry: 120, stop: 101.25, target: 160, chips: [], keep: null,
  file: {time: {}, targets: [{n: 1, price: 130, hit_at: '2026-11-19T04:10:00+00:00'}, {n: 2, price: 140, hit_at: '2026-11-19T04:10:00+00:00'},
    {n: 3, price: 160, hit_at: null}, {n: 4, price: 180, hit_at: null, planned: true}]}};

describe('T-4153 Trades follow-ups', () => {
  it('the import result says how many rows the server stored', () => {
    expect(importCounts({status: 'IMPORTED', inserted: 12, duplicates: 3, rejected: 1})).toBe('Imported 12 · duplicates 3 · rejected 1');
    expect(importCounts({inserted: 0, duplicates: 15, rejected: 0})).toBe('Imported 0 · duplicates 15 · rejected 0');
    expect(importCounts(null)).toBe('Imported — · duplicates — · rejected —');
  });
  it('Book part names the target that was reached', () => {
    expect(nextAction(OPEN)).toMatchObject({key: 'book', word: 'Book part at T2', text: 'T2 is reached', now: true});
    const first = {...OPEN, file: {...OPEN.file, targets: OPEN.file.targets.map(t => (t.n === 2 ? {...t, hit_at: null} : t))}};
    expect(nextAction(first).word).toBe('Book part at T1');
    expect(nextAction({...OPEN, word: 'hold', keep: {word: 'book part'}}).word).toBe('Book part at T2');
    expect(nextAction({...OPEN, file: {time: {}}})).toMatchObject({word: 'Book part', text: 'a target is reached'});   // no recorded hit: no number made up
  });
});
