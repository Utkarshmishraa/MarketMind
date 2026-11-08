// R11-08 (T-2703): the market strip's "why?" texts cite the NSE circular (the primary source), never an internal rule id.
import {describe, expect, it} from 'vitest';
import {auctionWhy, phaseWhy, WHY} from '../components/shell/teaching.js';

const ID = /\b(T|R|D|AT|KT)-\d{2,4}\b/;
const times = {auction: ['15:20', '15:30'], indexCloseKnown: '15:35', foCont: ['09:15', '15:30']};

describe('R11-08 market-strip help without rule ids', () => {
  it('the closing-auction text keeps the NSE circular and the broker square-off, with no rule id', () => {
    const text = auctionWhy({times}, {facts: {misFo: '15:20'}});
    expect(text).toMatch(/NSE\/CMTR\/73362 section 6\.5/);
    expect(text).toMatch(/squares off F&O MIS at about 15:20/);
    expect(text).not.toMatch(/\.ya?ml|\.json/);   // T-3268: no file name on screen
    expect(text).not.toMatch(ID);
  });
  it('every phase text and fixed help text has no rule id', () => {
    for (const id of ['EARLY', 'PREOPEN', 'SESSION', 'AUCTION', 'HOLIDAY', 'CLOSED', 'OTHER']) {
      expect(phaseWhy({id, times}, {facts: {misFo: '15:20'}})).not.toMatch(ID);
    }
    for (const t of Object.values(WHY)) if (typeof t === 'string') expect(t).not.toMatch(ID);
  });
});
