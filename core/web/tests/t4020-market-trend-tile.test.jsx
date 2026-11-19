// T-4020 (owner 17 Nov 2026 12:47: "is nifty market trend still up and valid in home?"). Old behaviour: the Market trend
// tile said its source was "this morning's plan" while the read is live, gave no reasons and said nothing when NIFTY was
// 47 points under its day's high. Now it names the index, says the reading is live, and its drawer lists the read time,
// the facts the verdict rests on and the pull-back line, all as the ideas service serves them (nothing computed here).
import {describe, expect, it} from 'vitest';
import {marketTrend} from '../components/dashboard/model.js';
import {dashboardKpis, DASHBOARD_KPI_HELP} from '../components/dashboard/template.js';

const bias = (extra = {}) => ({morning_brief: {bias: {value: 'TREND_UP', as_of: '2026-11-17T07:18:07+00:00', stale: false,
  index: 'NIFTY', live: true, facts: ['Moving averages (20, 50, 200 five-minute bars) point up', 'Supertrend points up',
    'RSI in its rising zone'], pullback: {text: "Pulling back: 47 points under the day's high 25,501 (12:00)"}, ...extra}}});
const tile = plan => dashboardKpis({trend: marketTrend(plan), phase: {id: 'OPEN'}}).find(k => k.id === 'trend');

describe('Market trend tile', () => {
  it('names the live reading, its facts and the pull-back line', () => {
    const k = tile(bias());
    expect(k.value).toBe('Trend up');
    expect(k.change).toBe('Pulling back');
    expect(k.detailLines).toEqual(['NIFTY 50, live reading at 12:48', 'Moving averages (20, 50, 200 five-minute bars) point up',
      'Supertrend points up', 'RSI in its rising zone', "Pulling back: 47 points under the day's high 25,501 (12:00)"]);
    expect(k.source).not.toMatch(/morning/i);
    expect(DASHBOARD_KPI_HELP.trend).not.toMatch(/morning/i);
    for (const s of [k.change, k.source, k.help, ...k.detailLines]) expect(s.length).toBeLessThan(100);
  });
  it('says live without a pull-back, and last reading when not live', () => {
    expect(tile(bias({pullback: null})).change).toBe('NIFTY 50 · live');
    const off = tile(bias({pullback: null, live: false}));
    expect(off.change).toBeUndefined();
    expect(off.detailLines[0]).toBe('NIFTY 50, last reading at 12:48');
  });
  // live 19 Nov 2026: 'NIFTY · live' stayed under every index chip, so under Bank NIFTY it read as Bank NIFTY's trend
  it('follows the chosen index chip: the trend is read on NIFTY 50 only, and under another chip the tile says so', () => {
    const under = chosen => dashboardKpis({trend: marketTrend(bias(), null, chosen), phase: {id: 'OPEN'}}).find(k => k.id === 'trend');
    const nifty = under({symbol: 'NIFTY', label: 'NIFTY 50'});
    expect(nifty.change).toBe('Pulling back');
    expect(nifty.detailLines[0]).toBe('NIFTY 50, live reading at 12:48');
    const bank = under({symbol: 'BANKNIFTY', label: 'Bank NIFTY'});
    expect(bank.value).toBe('Trend up');
    expect(bank.change).toBe('NIFTY 50 only');
    expect(bank.detailLines[0]).toBe('The trend check reads NIFTY 50 only; it is not read for Bank NIFTY.');
    expect(bank.detailLines.join(' ')).not.toContain('Pulling back');   // NIFTY's pull-back is not Bank NIFTY's
    expect(bank.change).not.toBe('NIFTY 50 · live');
  });
  it('a plan without the basis still shows the verdict', () => {
    const k = tile({morning_brief: {bias: {value: 'TREND_UP', as_of: '2026-11-17T07:18:07+00:00', stale: false}}});
    expect(k.value).toBe('Trend up');
    expect(k.detailLines).toEqual(['NIFTY 50, last reading at 12:48', 'This reading stored no reasons.']);   // old: nothing said
  });
});
