// T-3826 (owner 17 Nov 2026: "bse nov 4000 ce no able to find on kite app"): an idea card names its contract the way the
// Kite app lists it, with its segment and expiry date, and its Copy gives the text Kite's search takes (Zerodha Support,
// "How to add instruments to the marketwatch?", retrieved 2026-11-17: symbol, space, strike, CE or PE; lib/kite-find.js).
// Old card: one Copy of the trading code "BSE26NOV4000CE", no segment, no expiry date. Fixed SIMULATED contracts.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {KITE_SEARCH_SOURCE, kiteFind} from '../lib/kite-find';
import {CopyText} from '../components/desk/case/IdeaCase';

describe('finding a card\'s contract on Kite', () => {
  it('a stock monthly moved by a holiday, an index weekly, a stock put and a BSE-exchange weekly', () => {
    expect(kiteFind({tradingsymbol: 'BSE26NOV4000CE', exchange: 'NFO', expiry: '2026-11-23', strike: 4000, optionType: 'CE', underlying: 'BSE'}))
      .toEqual({search: 'BSE 4000 CE', code: 'BSE26NOV4000CE', name: 'BSE NOV 4000 CE', segment: 'NFO', expiry: 'Expiry Mon 23 Nov'});
    expect(kiteFind({tradingsymbol: 'NIFTY26N2425000CE', exchange: 'NFO', expiry: '2026-11-24', strike: 25000, optionType: 'CE', underlying: 'NIFTY'}))
      .toMatchObject({search: 'NIFTY 25000 CE', name: 'NIFTY 24th w NOV 25000 CE', expiry: 'Expiry Tue 24 Nov'});
    expect(kiteFind({tradingsymbol: 'INFY26NOV1500PE', exchange: 'NFO', expiry: '2026-11-24'})).toMatchObject({search: 'INFY 1500 PE', segment: 'NFO'});
    expect(kiteFind({tradingsymbol: 'BFO:SENSEX26N1982400CE', exchange: 'BFO', expiry: '2026-11-19', underlying: 'SENSEX'}))
      .toMatchObject({search: 'SENSEX 82400 CE', code: 'SENSEX26N1982400CE', segment: 'BFO', expiry: 'Expiry Thu 19 Nov'});
    expect(kiteFind({tradingsymbol: 'NIFTY26DECFUT', exchange: 'NFO'})).toMatchObject({search: 'NIFTY26DECFUT'});
    expect(kiteFind({})).toBeNull();
    expect(KITE_SEARCH_SOURCE.url).toMatch(/^https:\/\/support\.zerodha\.com\//);
  });
  it('the card\'s Copy for Kite search button', () => {
    expect(render(<CopyText text="BSE 4000 CE" label="Copy for Kite search" title="t" />)).toContain('Copy for Kite search');
  });
});
