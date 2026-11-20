// T-4279 (live review 20 Nov 2026): on Charts a click on 'NIFTY Next 50' in the header strip changed the address to
// /charts?symbol=NIFTYNXT50 while the chart stayed Bank NIFTY. The page now opens the chart its address names when that is not the
// one shown, and leaves its own choices alone (a chosen chart writes the very address it shows). Pure; no DOM.
import {describe, expect, it} from 'vitest';
import {selectionFromAddress} from '../components/chart/ChartsPage.jsx';

const BANK = {kind: 'index', symbol: 'BANKNIFTY'};

describe('T-4279 Charts follows its address', () => {
  it('another index in the address is the chart to open', () => {
    expect(selectionFromAddress('?symbol=NIFTYNXT50', BANK)).toEqual({kind: 'index', symbol: 'NIFTYNXT50'});
    expect(selectionFromAddress('?symbol=RELIANCE', BANK)).toEqual({kind: 'stock', symbol: 'RELIANCE'});
  });
  it('the address of the chart already shown changes nothing (a choice writes its own address)', () => {
    expect(selectionFromAddress('?symbol=BANKNIFTY', BANK)).toBeNull();
    expect(selectionFromAddress('?symbol=BANKNIFTY', {...BANK, ideaId: 'I1'})).toBeNull();
  });
  it('an address with no chart in it, or an alert link, leaves the page as it is', () => {
    expect(selectionFromAddress('', BANK)).toBeNull();
    expect(selectionFromAddress('?tf=15', BANK)).toBeNull();
    expect(selectionFromAddress('?symbol=NIFTY&at=1763520000', BANK)).toBeNull();
  });
  it('before any chart is shown the address opens its chart', () => {
    expect(selectionFromAddress('?symbol=NIFTY', null)).toEqual({kind: 'index', symbol: 'NIFTY'});
  });
});
