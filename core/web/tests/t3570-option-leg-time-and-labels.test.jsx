// Review 14 Nov 2026, two honesty fixes on the Options page (SIMULATED fixture payloads, fixed clock F.NOW):
//  - a chain leg's quick view priced the leg at the whole chain's snapshot time; it now carries the leg's own quote time
//    (timestamp, else lastTradeTime), keeps the chain time apart, and says "Time unknown" when the leg has neither;
//  - "Expected move by expiry" was the nearest-strike call + put price: it is named the straddle premium at the nearest strike (ATM) with its
//    meaning (approximate breakeven distance at expiry before costs); the puts-vs-calls tile names its strike window
//    (all recorded strikes, and the nearest ±5 strikes when read; no market codes on a tile face), and the 0-100 direction score says "untested" beside it.
// Fails on the old code: ltpAt was the chain time, the tile read "Expected move by expiry" / "near price", no ATM ±5
// figure, and the score had no "untested" word next to it.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {chainLegContract} from '../components/market-insight/OptionChainTab.jsx';
import {optionsKpis} from '../components/market-insight/options-model.js';
import {checkNow} from '../components/market-insight/check-now.js';
import {directionMeter} from '../components/market-insight/direction-meter.js';
import {DirectionDetail, DirectionMeters} from '../components/market-insight/DirectionMeters.jsx';
import {quickContract} from '../components/chart/quick-contract.js';
import {ltpFreshness, quickLtp} from '../components/chart/quick-view-model.js';
import * as F from './market-insight-fixtures.js';

vi.setSystemTime(F.NOW);
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ').trim();
const CHAIN = {symbol: 'NIFTY', expiry: '2026-10-13', timestamp: '2026-10-07T10:05:00+05:30'};
const LEG = {tradingsymbol: 'NIFTY26O1325000CE', lastPrice: 120.5};

describe('a chain leg is priced at its own quote time', () => {
  it('uses the leg timestamp, never the chain snapshot time, and keeps the chain time apart', () => {
    const f = chainLegContract(CHAIN, 25000, {...LEG, timestamp: '2026-10-07T09:58:12+05:30'}, 'CE').facts;
    expect(f.ltpAt).toBe('2026-10-07T09:58:12+05:30');
    expect(f.snapshotAt).toBe(CHAIN.timestamp);
    expect(quickContract(chainLegContract(CHAIN, 25000, {...LEG, timestamp: '2026-10-07T09:58:12+05:30'}, 'CE')).facts.ltpAt)
      .toBe(Date.parse('2026-10-07T09:58:12+05:30'));
  });
  it('falls back to the leg last trade time', () => {
    expect(chainLegContract(CHAIN, 25000, {...LEG, lastTradeTime: '2026-10-07T09:40:00+05:30'}, 'CE').facts.ltpAt).toBe('2026-10-07T09:40:00+05:30');
  });
  it('a leg with no time of its own says "Time unknown", not the chain time', () => {
    const c = quickContract(chainLegContract(CHAIN, 25000, LEG, 'CE'));
    expect(c.facts.ltpAt).toBeNull();
    const ltp = quickLtp({position: null, facts: c.facts});
    expect(ltpFreshness(ltp, {nowMs: F.NOW}).chip).toBe('Time unknown');
  });
});

describe('option labels say what the number is', () => {
  const kpis = optionsKpis({symbol: 'NIFTY', oiQuery: {data: F.OI, error: '', loading: false}});
  const tile = id => kpis.find(k => k.id === id);

  it('the straddle tile is the straddle premium at the nearest strike in points, with its breakeven meaning', () => {
    const t = tile('straddle');
    expect(t.label).toBe('Straddle premium · nearest strike');
    expect(t.value).toBe('215.4');
    expect(t.unit).toBe('pts');
    expect(t.detail).toMatch(/^Approximate breakeven distance at expiry before costs/);
    expect(JSON.stringify(kpis)).not.toMatch(/expected move/i);
  });
  it('the puts-vs-calls tile names its window and shows ATM ±5 beside it when read', () => {
    const t = tile('pcr');
    expect(t.label).toBe('Puts vs calls · all recorded strikes');
    expect(t.value).toBe('1.12');
    expect(t.change).toContain('nearest ±5 strikes: 0.94');
    expect(t.detail).toBe('all recorded strikes: 1.12 · nearest ±5 strikes: 0.94');
    const without = optionsKpis({symbol: 'NIFTY', oiQuery: {data: {...F.OI, pcr_atm_5: null}, error: '', loading: false}});
    expect(without.find(k => k.id === 'pcr').change).not.toMatch(/±5/);
  });
  it('What to check now uses the same words', () => {
    const meter = directionMeter('NIFTY', {data: {...F.DECISION, direction: 'BULLISH', confluence_score: 66}, error: '', loading: false});
    const out = checkNow({name: 'NIFTY', meter, oi: F.OI, spot: 25010.5, expiry: null, iv: ''});
    const line = id => out.lines.find(l => l.id === id).text;
    expect(line('buying')).toContain('Straddle premium at the nearest strike · 215.4 pts: approximate breakeven distance at expiry before costs');
    expect(line('buying')).not.toMatch(/expected move/i);
    expect(line('lean')).toMatch(/direction score 66 of 100 \(50 = neutral\), untested;/);
    expect(line('strength')).toContain('puts vs calls 1.12 over all recorded strikes');
  });
});

describe('the 0-100 direction score is marked untested (UI WP-2 OC9: one footnote, the row tooltip)', () => {
  const meter = directionMeter('NIFTY', {data: {...F.DECISION, direction: 'BULLISH', confluence_score: 66}, error: '', loading: false});
  it('on the meter row and in its drawer', () => {
    const row = renderToStaticMarkup(<DirectionMeters meters={[meter]} />);
    expect(row.match(/data-untested/g)).toHaveLength(1);   // once, in the footnote, not on every row
    expect(row).toMatch(/data-testid="direction-note"><span data-untested="true">Untested<\/span>: every score here\./);
    expect(row).toMatch(/title="Score 66 of 100 \(50 = neutral\)[^"]*, untested\./);
    expect(text(renderToStaticMarkup(<DirectionDetail meters={[meter]} />))).toMatch(/score 66 of 100 \(50 = neutral\)[^·]*, untested/);
  });
  it('no score, no untested word on the row', () => {
    const none = directionMeter('NIFTY', {data: null, error: 'down', loading: false});
    expect(renderToStaticMarkup(<DirectionMeters meters={[none]} />)).not.toMatch(/data-untested/);
  });
});
