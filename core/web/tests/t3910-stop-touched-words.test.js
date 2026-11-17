// T-3910 (17 Nov 2026, Trades > Open, NIFTY 17 Nov 25300 CE): "Exit now / the stop is hit" was shown for a stop the
// system itself doubted, with the price back above the stop. The service now says "stop touched" (hit earlier, price back
// past it) or "price doubted" (a price through the stop that is not believed); neither is "Exit now". A believable price
// through the stop keeps "Exit now". Old behaviour: both new words fell through to "Hold". Fixed data, no clock.
import {describe, expect, it} from 'vitest';
import {nextAction} from '../components/trades/trades-extras';
import {wordTone} from '../components/trades/trades-words';

const ROW = {id: 'P1', word: 'hold', stop: 152, now: {price: 160.1}, chips: [], file: {}};

describe('T-3910 stop words on Trades', () => {
  it('a stop touched with the price back past it is said, never "Exit now"', () => {
    const a = nextAction({...ROW, word: 'stop touched'});
    expect(a.word).toBe('Stop touched');
    expect(a.now).toBe(true);
    expect(wordTone('stop touched')).toBe('act');
  });
  it('a doubted price through the stop says so, never "Exit now"', () => {
    const a = nextAction({...ROW, word: 'price doubted', now: {price: 151.75}});
    expect(a.word).toBe('Price doubted');
    expect(a.text).toBe('check it on Kite');
    expect(wordTone('price doubted')).toBe('act');
  });
  it('a believable stop hit is still "Exit now"', () => {
    expect(nextAction({...ROW, word: 'stop hit'}).word).toBe('Exit now');
  });
});
