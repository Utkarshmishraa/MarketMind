// T-3813 (owner 17 Nov 2026: "verify content on ui ... weird wording and data seems incorrect"; the lead's pass before the
// open): the Option chain page said "NIFTY NEXT 50: No reading · not read: Not tracked for this index" while its footer
// listed it as recorded; SENSEX / BANKEX / FPI 150 showed the NIFTY & BANKNIFTY pair; one index had up to four names
// ("BANK NIFTY", "Bank NIFTY", "Bank Nifty", raw "NIFTYNXT50"). Fails on the old code: no service coverage, pairOf fell back
// to NIFTY_BANKNIFTY, no one display / short name. Every payload is SIMULATED; no clock is read.
import {describe, expect, it} from 'vitest';
import {coverageLine, withServiceCoverage} from '../components/market-insight/lib/index-list.js';
import {pairOf, pairSymbols} from '../components/market-insight/lib/labels.js';
import {directionMeters} from '../components/market-insight/direction-meter.js';
import {dataState} from '../components/market-insight/lib/labels.js';
import {oiChangeWords} from '../components/market-insight/page-words.js';
import {indexName, indexShortName} from '../lib/indices.js';
import {shortIndexName} from '../components/shell/market-panel.js';

const LIST = [
  {symbol: 'NIFTY', label: 'NIFTY 50', exchange: 'NSE', recorded: true},
  {symbol: 'NIFTYNXT50', label: 'NIFTY NEXT 50', exchange: 'NSE', recorded: true},
  {symbol: 'SENSEX50', label: 'BSE SENSEX 50', exchange: 'BSE', recorded: true},
];
const NOT_TRACKED = {data: null, error: 'Not tracked for this index', loading: false};

describe('T-3813 Option chain: an index market-data does not track is not shown as recorded', () => {
  it('a "Not tracked" read marks the index not recorded; the meters and the coverage line agree', () => {
    const reads = {NIFTY: {data: null, error: '', loading: true}, NIFTYNXT50: NOT_TRACKED, SENSEX50: {...NOT_TRACKED, error: new Error('Not tracked for this index')}};
    const served = withServiceCoverage(LIST, reads);
    expect(served.map(i => i.recorded)).toEqual([true, false, false]);
    expect(coverageLine(served)).toBe('Option positions: indices only, no stocks. Recorded: NIFTY 50. Not recorded: NIFTY Next 50, SENSEX 50.');
    const meters = directionMeters(reads, served);
    expect(meters.map(m => [m.name, m.word])).toEqual([['NIFTY 50', 'Loading'], ['NIFTY Next 50', 'Not recorded'], ['SENSEX 50', 'Not recorded']]);
    expect(JSON.stringify(meters)).not.toMatch(/Not tracked/);
    // another error leaves the list as the config says
    expect(withServiceCoverage(LIST, {NIFTYNXT50: {error: 'HTTP 503'}})).toBe(LIST);
  });
});

describe('T-3813 Option chain: an index in no pair is its own group', () => {
  it('SENSEX, BANKEX and FPI 150 show themselves, never the NIFTY & BANKNIFTY pair', () => {
    expect(pairSymbols('NIFTY')).toEqual(['NIFTY', 'BANKNIFTY']);
    expect(pairSymbols('MIDCPNIFTY')).toEqual(['FINNIFTY', 'MIDCPNIFTY']);
    for (const s of ['SENSEX', 'BANKEX', 'NIFTYFPI']) {
      expect(pairSymbols(s)).toEqual([s]);
      expect(pairOf(s)).toBe(s);
    }
  });
});

describe('T-3813 one display name and one short name per index', () => {
  it('every alias gives the same display name; the short name is spelled as the display name', () => {
    for (const alias of ['BANKNIFTY', 'NIFTY BANK', 'NSE:NIFTY BANK']) expect(indexName(alias)).toBe('Bank NIFTY');
    expect(indexName('SNSX50')).toBe('SENSEX 50');
    expect(indexName('NIFTYNXT50')).toBe('NIFTY Next 50');
    expect(indexName('INFY')).toBe('INFY');
    expect(indexName('INFY', 'Infosys')).toBe('Infosys');
    expect(['NIFTY', 'BANKNIFTY', 'MIDCPNIFTY', 'SENSEX', 'SENSEX50'].map(s => indexShortName(s))).toEqual(['NIFTY', 'Bank NIFTY', 'Midcap NIFTY', 'SENSEX', 'SENSEX 50']);
    // the header strip takes the same short names; a symbol outside the list keeps its own
    expect(shortIndexName('BANKNIFTY', 'Bank NIFTY')).toBe('Bank NIFTY');
    expect(shortIndexName('INDIAVIX', 'India VIX')).toBe('VIX');
  });
});

describe('T-3813 closed-market words', () => {
  it('a closed read with no time says it shows the last session\'s values, never "time n/a"', () => {
    expect(dataState({data: {timestamp: null}, session: {is_market_open: false}}).label).toBe('closed · last session’s values');
    expect(oiChangeWords('LOADING (previous-session OI is being fetched)', {is_market_open: false}).text)
      .toBe('Change in open interest: shown from the open; these are the last session’s figures');
  });
});
