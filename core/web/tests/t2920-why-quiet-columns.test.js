// T-2920 (follow-up of T-2913; owner 5 Nov 12:40 pasted the Why-no-alert table: INTRADAY_BREAKOUT "37 ideas" beside
// "63 held back" did not add up): the table shows the server's setups found and waiting columns, so each row reads
// setups found = alerted + held back + waiting. Old code: columns Ideas / Alerted / Held back only. Fixture answer, no
// clock, no network.
import {describe, expect, it} from 'vitest';
import {createRequire} from 'node:module';

const require = createRequire(import.meta.url);
const REVIEW = require('../lib/desk-logic/desk-review.js');

const ANSWER = {session: '2026-11-05', as_of: '2026-11-05T12:40:00+05:30', basis: 'notify log + ideas', families: [
  {family: 'INTRADAY_BREAKOUT', ideas: 37, setups: 70, alerted: 5, held: 63, waiting: 2, held_by: {}, verdict: '5 alerted; 63 held back'},
  {family: 'STAGED_BREAKDOWN', ideas: 13, alerted: 0, held: 12, verdict: '12 held back'},   // an older answer: no setups / waiting
]};

describe('T-2920 the Why-no-alert table adds up', () => {
  it('names setups found and waiting for entry, and each row is alerted + held back + waiting', () => {
    const table = REVIEW.quietView(ANSWER, '2026-11-05').blocks[0];
    expect(table.headers).toEqual(['Idea family', 'Setups found', 'Alerted', 'Held back', 'Waiting for entry', 'Backtest gate', 'Why']);
    const [row] = table.rows;
    expect(row.slice(1, 5)).toEqual(['70', '5', '63', '2']);
    expect(Number(row[1])).toBe(Number(row[2]) + Number(row[3]) + Number(row[4]));
  });
  it('an answer without the fields shows a dash, never a made-up sum', () => {
    const [, older] = REVIEW.quietView(ANSWER, '2026-11-05').blocks[0].rows;
    expect([older[1], older[4]]).toEqual(['—', '—']);
  });
});
