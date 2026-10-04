import { describe, expect, it } from 'vitest';
import { readFocusedTicker, updateFocusedTickerHref } from '../lib/ticker-query.js';


describe('ticker URL focus', () => {
  it('reads and normalizes the alert-selected symbol', () => {
    expect(readFocusedTicker('?q=infy')).toBe('INFY');
  });

  it('keeps unrelated parameters while updating or clearing focus', () => {
    expect(updateFocusedTickerHref('http://localhost/tickers?q=INFY&view=all', 'SBIN'))
      .toBe('/tickers?q=SBIN&view=all');
    expect(updateFocusedTickerHref('http://localhost/tickers?q=INFY&view=all', ''))
      .toBe('/tickers?view=all');
  });
});
