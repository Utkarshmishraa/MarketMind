// Owner 16 Nov 2026 ("On the Home page we have no option to select other indices; the only selector is on the heatmap
// card") and spec row H9 ("Every index" repeats the index strip): ONE page-level index choice on Home (?index=, this
// viewer's stored choice, default NIFTY) that every index-specific card follows, the heatmap without a selector of its
// own, and an "Every index" card that earns its place (the day change, against yesterday's high / low, today's range, the
// options lane's state). Fails on the old code: the heatmap had its own select, nothing read ?index= and the card only
// repeated the strip's move. SIMULATED rows; fixed clock.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {ALL, ALL_HEAT, HOME_INDEX_DEFAULT, HOME_INDEX_KEY, heatProvider, homeIndexChoices, indexLinks, knownIndex, readHomeIndex,
  resolveHomeIndex, searchWithIndex, writeHomeIndex} from '../components/dashboard/home-index.js';
import {againstYesterday, everyIndexRows, laneStates, laneWords, todaysRange} from '../components/dashboard/model.js';
import {HeatControls} from '../components/dashboard/parts.jsx';
import {EveryIndexBody, HomeIndexBar, phaseScope} from '../components/dashboard/Dashboard.jsx';
import {INDEX_ROOTS} from '../lib/indices.js';

const ROW = (symbol, over = {}) => ({symbol, last: 24100, change: 120, percent_change: 0.5, high: 24150, low: 23950, previous_close: 23980,
  timestamp: '2026-11-16T05:00:00Z', ...over});
const PLAN = {backdrop: {indices: {NIFTY: {pdh: 24050, pdl: 23800}, BANKNIFTY: {pdh: 52000, pdl: 51000}}}};

describe('the one Home index choice', () => {
  it('every recorded index and All; an unknown ?index= falls back to the default; the URL wins over the stored choice', () => {
    expect(homeIndexChoices().map(c => c.id)).toEqual([ALL, ...INDEX_ROOTS]);
    expect(resolveHomeIndex('', null)).toBe(HOME_INDEX_DEFAULT);
    expect(resolveHomeIndex('?index=banknifty', 'SENSEX')).toBe('BANKNIFTY');
    expect(resolveHomeIndex('?index=NOPE', null)).toBe('NIFTY');
    expect(resolveHomeIndex('?index=NOPE', 'SENSEX')).toBe('SENSEX');
    expect(resolveHomeIndex('?index=all')).toBe(ALL);
    expect(knownIndex('NIFTY 50')).toBe('NIFTY');   // an alias reads as its root
  });
  it('the choice persists for this viewer and survives a blocked storage', () => {
    const m = new Map();
    const store = {getItem: k => m.get(k) ?? null, setItem: (k, v) => m.set(k, v)};
    writeHomeIndex(store, 'FINNIFTY');
    expect(m.get(HOME_INDEX_KEY)).toBe('FINNIFTY');
    expect(resolveHomeIndex('', readHomeIndex(store))).toBe('FINNIFTY');
    const blocked = {getItem() { throw new Error('blocked'); }, setItem() { throw new Error('blocked'); }};
    expect(() => writeHomeIndex(blocked, 'NIFTY')).not.toThrow();
    expect(readHomeIndex(blocked)).toBeNull();
    expect(searchWithIndex('?heatmap=TCS', 'SENSEX')).toBe('?heatmap=TCS&index=SENSEX');
  });
  it('the heatmap reads the choice (All = NIFTY 500) and has no selector of its own', () => {
    expect(heatProvider('NIFTY')).toBe('NSE:NIFTY 50');
    expect(heatProvider('SENSEX')).toBe('BSE:SENSEX');
    expect(heatProvider(ALL)).toBe(ALL_HEAT);
    const html = renderToStaticMarkup(<HeatControls mode="sector" onMode={() => {}} />);
    expect(html).not.toMatch(/<select/);
    expect(html).not.toMatch(/Heatmap index/);
  });
  it('the switcher marks the choice and links Charts and Option chain to the same index', () => {
    const html = renderToStaticMarkup(<HomeIndexBar value="BANKNIFTY" onChoose={() => {}} />);
    expect(html).toMatch(/aria-pressed="true"[^>]*>Bank NIFTY/);
    expect(indexLinks('BANKNIFTY').map(l => l.href)).toEqual(['/charts?symbol=BANKNIFTY', '/option-chain?index=BANKNIFTY']);
    expect(html).toContain('href="/option-chain?index=BANKNIFTY"');
  });
});

describe('Every index earns its place (spec row H9)', () => {
  it('against yesterday, today\'s range, the lane state; the chosen index comes first', () => {
    expect(againstYesterday(ROW('NIFTY'), PLAN, 'NIFTY')).toBe("Above yesterday's high by 50.00");
    expect(againstYesterday(ROW('NIFTY', {last: 23900}), PLAN, 'NIFTY')).toMatch(/^Inside yesterday's range \(23,?800\.00 to 24,?050\.00\)$/);
    expect(againstYesterday(ROW('FINNIFTY'), PLAN, 'FINNIFTY')).toBe("Yesterday's high and low not known");
    expect(todaysRange(ROW('NIFTY'))).toBe("Today's range 200.00 points, now mid-range (75%)");
    expect(laneWords({paper: 2})).toBe('Options lane: on paper (2 today), measured before it alerts');
    const monitor = {alerts: [{idea_id: 'i2'}], queue: {items: [
      {payload: {option_lane: {symbol: 'NIFTY', mode: 'paper'}, idea_id: 'i1'}, paper_only: {label: 'Paper'}},
      {payload: {option_lane: {symbol: 'BANKNIFTY'}, idea_id: 'i2'}},
      {payload: {option_lane: {symbol: 'FINNIFTY'}, idea_id: 'i3'}}]}};
    const lanes = laneStates(monitor);
    expect(lanes).toMatchObject({NIFTY: {paper: 1}, BANKNIFTY: {alerted: 1}, FINNIFTY: {watching: 1}});
    const nifty = everyIndexRows([ROW('NIFTY'), ROW('BANKNIFTY')], {plan: PLAN, lanes, chosen: 'BANKNIFTY'});
    expect(nifty[0].symbol).toBe('BANKNIFTY');
    expect(nifty.find(r => r.symbol === 'NIFTY')).toMatchObject({lane: 'Options lane: on paper (1 today), measured before it alerts'});
    // nothing the strip shows beyond the name and the last price: the card never prints the last price
    const html = renderToStaticMarkup(<EveryIndexBody rows={nifty} chosen="BANKNIFTY" />);
    expect(html).toContain('data-chosen="true"');
    expect(html).not.toContain('24100');
    expect(html).toContain('not recorded');   // an index with no price says so, never an empty row
  });
  it('choosing an index changes the card\'s model', () => {
    const a = everyIndexRows([ROW('NIFTY'), ROW('SENSEX')], {chosen: 'NIFTY'});
    const b = everyIndexRows([ROW('NIFTY'), ROW('SENSEX')], {chosen: 'SENSEX'});
    expect(a[0].symbol).toBe('NIFTY');
    expect(b[0].symbol).toBe('SENSEX');
  });
});

describe('a card without per-index data says so', () => {
  it('the recap names what it covers when another index is chosen', () => {
    expect(phaseScope('NIFTY')).toBe('This covers NIFTY 50 and the market as a whole.');
    expect(phaseScope('SENSEX')).toMatch(/no recap of this index alone\.$/);
  });
});
