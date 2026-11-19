// T-3728 reopened (live 19 Nov 2026): SENSEX 50 positioning read 'balanced' and NIFTY FPI 150 'leans down' with no
// put-call ratio, open-interest or wall data. The service now gives such a part no reading and a reason (status not OK);
// the page must draw no lean word for it, only the service's reason, and the positioning rows only from a part that has
// walls. Fails on the old code for a served status that is not OK beside a number. Fixed data, no pixels.
import {describe, expect, it} from 'vitest';
import {partRows, positioningRows} from '../components/mood/mood-model.js';

const mood = parts => ({parts});
const noOi = {key: 'positioning', name: 'Option positioning', reading: null, status: 'UNAVAILABLE',
  reason: 'the served option chain holds no open positions on either side, so there is no option positioning to read',
  facts: {call_oi: 0, put_oi: 0, calls_traded: 0, puts_traded: 0}};

describe('a mood part the service could not read', () => {
  it('draws No data and the service reason, never a lean word', () => {
    const [row] = partRows(mood([noOi]));
    expect(row).toMatchObject({key: 'positioning', value: 'No data', tone: 'info'});
    expect(row.sentence).toContain('holds no open positions on either side');
    expect(row.sentence).not.toMatch(/balanced|leans/);
  });

  it('draws no lean word even when an older answer still carries a number beside a status that is not OK', () => {
    const [row] = partRows(mood([{...noOi, reading: -1, reason: 'put-call ratio 0.776 leans down'}]));
    expect(row.value).toBe('No data');   // old code: '-1 bearish'
    expect(row.tone).toBe('info');
  });

  it('a part that was read keeps its word, and a part with no walls draws no positioning rows', () => {
    const [row] = partRows(mood([{key: 'positioning', name: 'Option positioning', reading: 0, status: 'OK', reason: 'option positioning is balanced'}]));
    expect(row.value).toBe('0 neutral');
    expect(positioningRows(mood([noOi]))).toEqual([]);
  });
});
