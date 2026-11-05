import {describe, expect, it} from 'vitest';
import {niceAxis, niceStep, quantile} from '../lib/chart-scale';
import {addCutWords, doiBar, ivCardFact, ivSmileModel} from '../components/market-insight/lib/charts';

// T-1534 / T-1535: the pure models behind the Options charts and the Backtest expectancy chart. Fails on the old code:
// the smile's scale came from the whole chain (one 61 % quote flattened a 10-21 % smile), negative change-in-OI bars grew
// the same way as positive ones, build-up was a glyph code, and the Backtest page had no comparison chart.

const smileChain = () => {
  const strikes = [];
  for (let k = 21000; k <= 23500; k += 50) {
    const d = Math.abs(k - 22600) / 50;
    strikes.push({strikePrice: k, CE: {impliedVolatility: 10 + d * 0.5}, PE: {impliedVolatility: 10.5 + d * 0.5}});
  }
  strikes.find(r => r.strikePrice === 21650).CE.impliedVolatility = 61.3;   // the deep-ITM outlier seen live 23 Oct
  return {atm_strike: 22600, strikes};
};

describe('chart scale', () => {
  it('round steps and an axis with three round ticks that keeps zero when asked', () => {
    expect([niceStep(0.7), niceStep(3), niceStep(2.2), niceStep(265)]).toEqual([1, 5, 2.5, 500]);
    expect(niceAxis(10, 15.5, {ticks: 3})).toMatchObject({lo: 10, hi: 20, ticks: [10, 15, 20]});
    expect(niceAxis(-390, 140, {ticks: 3, zero: true}).ticks).toEqual([-500, 0, 500]);
    expect(niceAxis(-390, -85, {ticks: 3, zero: true}).ticks).toContain(0);
    expect(quantile([1, 2, 3, 4], 0.5)).toBe(2.5);
  });
});

describe('IV smile (T-1534)', () => {
  it('scales to the ATM ±10 smile, not the deep-ITM outlier; 3 y ticks, 3 x labels', () => {
    const m = ivSmileModel(smileChain());
    expect(m.points).toHaveLength(21);
    expect(m.points[0].strike).toBe(22100);
    expect(m.axis.hi).toBeLessThan(30);
    expect(m.axis.ticks.length).toBeGreaterThanOrEqual(3);
    expect(m.axis.ticks.length).toBeLessThanOrEqual(4);
    expect(m.xLabels.map(l => l.strike)).toEqual([22100, 22600, 23100]);
    const ys = m.points.flatMap(p => [p.ce, p.pe]).filter(p => p && !p.clip).map(p => p.y);
    expect(Math.max(...ys) - Math.min(...ys)).toBeGreaterThanOrEqual(60);   // the smile fills at least 60 % of the plot
    expect(m.outsideMax).toMatchObject({v: 61.3, strike: 21650});
  });
  it('an outlier inside the window sits on the edge as a caret', () => {
    const chain = smileChain();
    chain.strikes.find(r => r.strikePrice === 22200).CE.impliedVolatility = 55;
    const m = ivSmileModel(chain);
    expect(m.points.find(p => p.strike === 22200).ce).toMatchObject({v: 55, clip: 'top', y: 100});
    expect(m.clipped).toBe(1);
  });
  it('no model IV is empty', () => expect(ivSmileModel({strikes: [{strikePrice: 1, CE: {}}]})).toEqual({empty: true}));
  // T-2858 (live 5 Nov 09:05: the card showed a contract and a premium, no smile, no reason). Old code: no ivCardFact.
  it('the card says the nearest strike\'s volatility, or why there is none and when it fills', () => {
    expect(ivCardFact(smileChain())).toEqual({value: '10.0%', sub: 'at the nearest strike · 21 strikes drawn in the details'});
    const noIv = {atm_strike: 24400, strikes: [{strikePrice: 24400, CE: {lastPrice: 31.7}, PE: {}}]};
    const pre = ivCardFact(noIv, 'Waiting for traded option prices · Expected from 09:15');
    expect(pre.value).toBe('—');
    expect(pre.sub).toMatch(/^No volatility before the open: .*Expected from 09:15$/);
    expect(ivCardFact(noIv, '').sub).toMatch(/fills when the chain has traded option prices/);
    expect(ivCardFact(null).sub).toBe('Reading the option chain…');
  });
});

describe('change in OI (T-1534)', () => {
  it('added grows away from the strike column, cut grows toward it, on each side', () => {
    expect(doiBar(5, 10, 'CE')).toEqual({dir: 'added', style: {right: '50%', width: '25%'}});
    expect(doiBar(-5, 10, 'CE')).toEqual({dir: 'cut', style: {left: '50%', width: '25%'}});
    expect(doiBar(5, 10, 'PE')).toEqual({dir: 'added', style: {left: '50%', width: '25%'}});
    expect(doiBar(-10, 10, 'PE')).toEqual({dir: 'cut', style: {right: '50%', width: '50%'}});
    expect(doiBar(0, 10, 'PE')).toBeNull();
  });
  it('build-up in words: adding and cutting', () => {
    expect(addCutWords({LONG_BUILDUP: [1, 2], SHORT_BUILDUP: [3, 4], SHORT_COVERING: [5], LONG_UNWINDING: [], UNCLASSIFIED: []})).toBe('4 adding, 1 cutting');
    expect(addCutWords({LONG_BUILDUP: [], SHORT_BUILDUP: [], SHORT_COVERING: [], LONG_UNWINDING: [], UNCLASSIFIED: [9]})).toBe('1 other');
    expect(addCutWords({})).toBe('none');
  });
});
