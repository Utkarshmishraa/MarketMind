// T-3932 (17 Nov 2026 click audit, Trades > Open): "Open 2" (two hedged pairs) beside "1 of 4 open needs action now";
// under Both "Open 6" beside "4 of 8 open need action now". Root cause: the list's Open count is in positions (a hedged
// pair is one), the plan line counted legs. Now both use positions: a pair is one position and needs you when one of its
// legs does. Fixed SIMULATED rows (the trades service's open part: rows and groups), no clock. Fails on the old code:
// the plan line says "of 4".
import {describe, expect, it} from 'vitest';
import {openPositions, planLine} from '../components/trades/trades-extras';

const row = (id, word = 'hold', extra = {}) => ({id, name: id, word, stop: 90, target: 120, ...extra});
const ROWS = [row('nf'), row('npe', 'protection'), row('bf', 'hold', {keep: {word: 'trail', stop: 59636.6}}), row('bpe', 'protection')];
const GROUPS = [{id: 'hedge:NIFTY:LONG', legs: ['nf', 'npe']}, {id: 'hedge:BANKNIFTY:LONG', legs: ['bf', 'bpe']}];
const listCount = (groups, rows) => { const p = openPositions(groups, rows); return p.pairs.length + p.alone.length; };

describe('T-3932 the Open count and the plan line use one unit: positions', () => {
  it('two hedged pairs are 2 open, one of them needing you: never "of 4"', () => {
    expect(listCount(GROUPS, ROWS)).toBe(2);
    expect(planLine({open: ROWS, groups: GROUPS, riskDay: null}).text).toBe('Daily limit not known · 1 of 2 open needs action now');
  });
  it('pairs and positions on their own add up as the list shows them', () => {
    const rows = [...ROWS, row('c1', 'stop hit'), row('c2', 'no stop', {stop: null}), row('c3'), row('c4', 'target hit')];
    expect(listCount(GROUPS, rows)).toBe(6);
    expect(planLine({open: rows, groups: GROUPS, riskDay: null}).text).toBe('Daily limit not known · 4 of 6 open need action now');
  });
  it('a pair with no leg needing you is one position on hold; with no pairs the count is the rows', () => {
    const calm = ROWS.map(r => ({...r, keep: null}));
    expect(planLine({open: calm, groups: GROUPS, riskDay: null}).text).toBe('Daily limit not known · 2 open: hold');
    expect(planLine({open: calm, riskDay: null}).text).toBe('Daily limit not known · 4 open: hold');
  });
});
