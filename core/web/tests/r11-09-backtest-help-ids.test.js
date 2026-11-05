// R11-09 (T-2704): the Backtest help says the advisory rule in words, never its decision id (D-011).
import {describe, expect, it} from 'vitest';
import {LEARN} from '../components/backtesting/teaching.js';
import {familyKpis, howToRead} from '../components/backtesting/backtest-screens.js';

const ID = /\b(T|R|D|AT|KT)-\d{2,4}\b/;

describe('R11-09 Backtest help without decision ids', () => {
  it('every Learn text keeps its meaning and has no id', () => {
    expect(LEARN.advisory).toMatch(/advisory \(an owner decision\): it is shown on every card and never holds one back/);
    for (const t of Object.values(LEARN)) expect(t).not.toMatch(ID);
  });
  it('the "How to read this" card and the KPI help have no id', () => {
    expect(howToRead({}, {}).lines.join(' ')).not.toMatch(ID);
    const tiles = familyKpis({families: {families: [{family: 'F', expectancy_rs: -10, trades: 40}], run: {}}});
    const lost = tiles.find(t => t.id === 'lost');
    expect(lost.help).toMatch(/advisory \(an owner decision\) and never holds a card/);
    expect(JSON.stringify(tiles)).not.toMatch(ID);
  });
});
