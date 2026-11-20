// T-4271 (live review 20 Nov 2026): "Margin now 33,840" (Kite at the market price now) beside a card margin of 30,761.75 (the
// premium paid) read as two different margins for the same legs. Both are Kite's calculation; each now says its price basis.
// Fixed values (SIMULATED); no clock, no pixels. Fails on the old code: the card note did not say entry prices.
import {describe, expect, it} from 'vitest';
import {marginWords} from '../components/trades/strategies/strategy-words';
import {strategyKpis} from '../components/trades/strategies/StrategiesView';

describe('the two margins say their price basis', () => {
  it('a card margin says each leg is priced at its entry price', () => {
    const w = marginWords({state: 'ok', final: 30761.75});
    expect(w.note).toContain("Kite's margin calculation with each leg at its entry price");
  });
  it('the top Margin now says it is the market price now and how the card differs', () => {
    const risk = {margin: {b: {state: 'ok', margin: 33840, account: {label: 'Account B (main)'}}}};
    const tile = strategyKpis({strategies: [], suggestions: [], single_legs: []}, risk).find(k => k.id === 'margin');
    expect(tile.help).toContain('market price now');
    expect(tile.help).toContain('entry price');
  });
  it('a margin not read stays not read, never a figure', () => {
    expect(marginWords({state: 'not_read', reason: 'market-data did not answer'})).toEqual({value: 'Not read', note: 'market-data did not answer'});
    const tile = strategyKpis(null, {margin: {b: {state: 'reading', word: 'being read'}}}).find(k => k.id === 'margin');
    expect(tile.value).toBeNull();
  });
});
