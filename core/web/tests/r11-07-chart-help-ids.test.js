// R11-07 (T-2702): the chart's help text explains the rule in words and cites no ticket id.
import {describe, expect, it} from 'vitest';
import {whyTexts} from '../components/chart/teaching.js';

describe('R11-07 chart help without ticket ids', () => {
  it('every help string keeps its meaning and has no ticket or rule id', () => {
    const all = Object.values(whyTexts({freezeStart: '15:20', freezeEnd: '15:30', foClose: '15:30'}));
    expect(all.length).toBeGreaterThan(3);
    for (const t of all) expect(t).not.toMatch(/\b(T|R|D|AT|KT)-\d{2,4}\b/);
    const joined = all.join(' ');
    expect(joined).toMatch(/an index has no trades/);
    expect(joined).toMatch(/Kite's index ticks carry none/);
    expect(joined).toMatch(/use closed candles only/);
  });
});
