// T-3571 (review 14 Nov 2026, seen live): an ICICI Bank story ("... Live NSE/BSE Updates") showed under BSE Ltd because
// storiesOn also matched a stock's symbol as a word of the headline. A stock is matched by its tags only (the AI
// service's one name matcher); an index, rarely tagged, still by its names. SIMULATED stories; fails on the old code.
import {describe, expect, it} from 'vitest';
import {storiesOn} from '../lib/story-match.js';
import {mapStory} from '../components/ai/news/model';

const story = (key, title, symbols) => ({key, title, symbols});
const STORIES = [
  story('icici', 'ICICI Bank Share Price Today Live Updates: ICICI Bank Stock Price Live NSE/BSE Updates', ['ICICIBANK']),
  story('bse', 'BSE shares jump 8% after record Q2 profit', ['BSE']),
  story('sbi', 'SBI raises lending rates by 10 basis points', ['SBIN']),
  story('nifty', 'NIFTY 50 slips at the close', []),
];

describe('T-3571 a stock is matched by its tags, never by a word of the headline', () => {
  it('the exchange name in an ICICI Bank headline is not BSE Ltd; a real BSE Ltd story is', () => {
    expect(storiesOn(STORIES, 'BSE').map((s) => s.key)).toEqual(['bse']);
    expect(storiesOn(STORIES, 'ICICIBANK').map((s) => s.key)).toEqual(['icici']);
    expect(storiesOn(STORIES, 'SBIN').map((s) => s.key)).toEqual(['sbi']);
  });
  it('an index is still found by its name in the headline', () => {
    expect(storiesOn(STORIES, 'NIFTY', ['NIFTY 50']).map((s) => s.key)).toEqual(['nifty']);
  });
});
describe('T-3583 the News page card uses the same story-symbol rule', () => {
  it('a story card lists the tags the shared matcher reads, {ticker} tags included', () => {
    const view = mapStory({title: 'Infosys wins deal', tickers: [{ticker: 'INFY'}, 'tcs', {symbol: 'INFY'}, 'not a symbol']});
    expect(view.symbols).toEqual(['INFY', 'TCS']);
  });
});