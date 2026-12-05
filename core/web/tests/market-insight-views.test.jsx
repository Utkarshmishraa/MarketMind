import { describe, expect, it } from 'vitest';
import {renderWithQuery as renderToStaticMarkup} from './support/render-query';
import { SOURCE_PANELS } from '../components/market-insight/source-panels.js';
import AtmSignalsTable, { filterMatrix } from '../components/market-insight/AtmSignalsTable.jsx';
import { OiSymbolBlock, sessionPoints, timelineSeries, visibleStrikes } from '../components/market-insight/OiAnalyticsTab.jsx';
import { SignalBlock } from '../components/market-insight/SignalRadarTab.jsx';
import { ConfluenceView, filterConfluence } from '../components/market-insight/OptionConfluenceTab.jsx';
import { ChainView, atmSignalIndex, chainWindow } from '../components/market-insight/OptionChainTab.jsx';
import { SmartMoneyBlock } from '../components/market-insight/SmartMoneyTab.jsx';
import { StrikeLabView, countBuildups } from '../components/market-insight/StrikeLabTab.jsx';
import { PriceVsOiView, pointReading } from '../components/market-insight/PriceVsOiTab.jsx';
import { SmartOiView } from '../components/market-insight/SmartOiTab.jsx';
import { OptionChartView, ottFor, optionCandles } from '../components/market-insight/OptionChartTab.jsx';
import { StaleAfterContext } from '../components/market-insight/ui.jsx';
import * as F from './market-insight-fixtures.js';

// T-387 native Market Insight views, rendered from SIMULATED payloads in the service's shapes.
export const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&quot;/g, '"').replace(/&#x27;/g, "'")
  .replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/\s+/g, ' ');
const R = el => text(renderToStaticMarkup(el));
const noop = () => {};
const base = { session: F.OPEN, now: F.NOW };

describe('source panel catalog', () => {
  it('keeps provenance labels for every panel represented in the consolidated screen (T-2507 L: the index chart lives on Charts)', () => {
    expect(SOURCE_PANELS.map(x => x[0])).toEqual(['atm-signals', 'option-confluence', 'option-chart', 'signals',
      'oi-analytics', 'strike-lab', 'price-vs-oi', 'smart-oi', 'chain', 'smart-money']);
  });

  // T-1402: the Insight header is retired (pair: the Options tools card; source: a card chip; Refresh: the app header).
});

describe('ATM ± 2 signals', () => {
  it('maps corridor, matrix and top picks with rule-match wording, score bands and PCR windows', () => {
    const t = R(<AtmSignalsTable data={F.ATM} loading={false} {...base} />);
    // T-898: was 'BUY CE 25000', 'T1: ₹150.6 | SL: ₹90.4', 'SELL CE 25050', 'Credit: ₹98.2 | Tgt: ₹29.5' (advice verbs, targets, stops)
    for (const part of ['8.10 Cr', '(+4.00 L CE : +9.00 L PE change)', 'Corridor PCR · ATM ±2 strikes', '1.13', 'OTT Bullish', 'ADX 23.4',
      'PCR by window', 'ATM ±5 strikes: 0.94 / 1.01', 'CE long build-up pattern', 'pattern: call-side confluence 72 (not yet tested on past data) · 25000 CE long build-up',
      'CE short build-up pattern', 'pattern: call-side confluence 66 (not yet tested on past data) · 25050 CE short build-up', 'Balanced range (cut-offs ≥ 1.20 / ≤ 0.80, not yet tested on past data)',
      'band MEDIUM', 'Rule match (unvalidated)', 'Unclassified', 'Long buildup', 'Left out: 24900', 'Score of 100 (not yet tested on past data)', '-10.5 pts from spot',
      'ΔOI since 09:15 today', 'score 65 / 55, band 85 / 70) are not yet tested on past data']) expect(t).toContain(part);
    expect(t).not.toMatch(/\b(BUY|SELL)\b (CE|PE)|T1:|SL:|Credit:|Tgt:/);
    expect(filterMatrix(F.ATM.data[0].strikes_matrix, 'BUYER').map(r => r.strike)).toEqual([25000]);
    expect(filterMatrix(F.ATM.data[0].strikes_matrix, 'SELLER').map(r => r.strike)).toEqual([25050]);
  });

  it('labels empty and unavailable states', () => {
    expect(R(<AtmSignalsTable data={null} error="core Insight data service (:8004) unavailable" loading={false} {...base} />))
      .toMatch(/Unavailable core Insight data service \(:8004\) unavailable.*Waiting for the ATM ± 2 option chain/);
  });
});

describe('OI analytics', () => {
  it('maps KPIs with the PCR window, wall strength and caveat, and both charts', () => {
    // The screen provides the config stale limit (market_context.yaml); a panel without it is never called Live.
    const t = R(<StaleAfterContext.Provider value={180}><OiSymbolBlock symbol="NIFTY" data={F.OI} loading={false} {...base} /></StaleAfterContext.Provider>);
    expect(R(<OiSymbolBlock symbol="NIFTY" data={F.OI} loading={false} {...base} />)).toContain('stale limit not loaded');
    for (const part of ['Puts vs calls · all recorded strikes', '1.12', 'more puts · nearest ±5 strikes: 0.94',   // T-3813: the page's one vocabulary
      'Share of open positions', 'calls 47.2 % : puts 52.8 %', 'Most put positions at', '24900', 'clear lead, 22.5 % more than 24800', 'Most call positions at', '25200', 'weak lead', 'not support or resistance',
      'NIFTY 50 intraday OI timeline (moving ATM ±20 window)', 'PCR (recorded ATM ±20 window, per snapshot): 1.12',
      'NIFTY 50 strike OI (ATM ±15 strikes)', 'Max Pain: 24950', 'ATM: 25000', 'Spot: 25,010.5', 'Live']) expect(t).toContain(part);
    expect(sessionPoints(F.OI.timeline)).toHaveLength(2);
    expect(timelineSeries([{ ce_oi: null, pe_oi: 5 }], 'diff')).toEqual([[null]]);
    expect(visibleStrikes(F.OI.strike_comparison, 25000, 1).map(r => r.strike)).toEqual([24950, 25000, 25050]);
  });

  it('says insufficient / unavailable instead of inventing PCR 1.0 or 50% pressure', () => {
    const t = R(<OiSymbolBlock symbol="NIFTY" data={null} error="Kite session expired" loading={false} {...base} />);
    expect(t).toContain('Unavailable Kite session expired');
    expect(t).not.toMatch(/\b1\.00\b|50% PE/);
    expect(t).toContain('Waiting for intraday snapshots');
  });
});

describe('signal radar', () => {
  it('shows the agreement index, never a certainty, and no strategy card (T-898)', () => {
    const t = R(<SignalBlock symbol="NIFTY" sig={F.DECISION} spot={25010.5} loading={false} {...base} />);
    for (const part of ['Agreement index: 25 / 100', 'NOT a probability', 'Positioning (35%)', '58 / 100', 'Straddle decay (20%)', 'STATE: WATCH',
      'Rule readings (not yet tested on past data): mixed or low agreement', 'Direction cut-offs ≥ 60 / ≤ 40: not yet tested on past data', 'not scored',
      'No strategy suggestion, target, stop or probability is shown here.', 'Decision support only']) expect(t).toContain(part);
    expect(t).not.toMatch(/CERTAINTY:|certainty\s*\d|\d\s*%\s*certain|conviction/i);   // the service note may say "NOT a ... certainty"
    // T-898: was the iron condor, 'Model POP (risk-neutral): 61.4%', 'Exit at 50% of the credit decayed' and the buyer card
    expect(t).not.toMatch(/iron condor|Model POP|Target 1|Stop loss|\b(Sell|Buy) \d/i);
  });

  it('a stale service that still sends a strategy card renders none of it', () => {
    const sig = { ...F.DECISION, seller_strategy: { name: 'Iron condor 24700/24900 PE - 25200/25400 CE', action: 'Sell 24900 PE and 25200 CE; buy 24700 PE' }, seller_strategy_status: 'OK' };
    expect(R(<SignalBlock symbol="NIFTY" sig={sig} loading={false} {...base} />)).not.toMatch(/Iron condor|Sell 24900/);
  });
});

describe('option confluence', () => {
  it('maps summary and the 23-column table, with backend build-up', () => {
    const t = R(<ConfluenceView symbol="NIFTY" range={2} filter="ALL" data={F.CONFLUENCE} loading={false} setSymbol={noop} setRange={noop} setFilter={noop} {...base} />);
    // UI WP-2 (spec OC3): plain words, the service's indicator names in the tooltips
    for (const part of ['₹25,010.5', 'step 50 pts', 'Puts vs calls, near the price (2 strikes each side): 1.08', 'Change in open puts minus calls: +5.00 L', 'Puts: 24900',
      'Calls: Consistent with call buying', 'Price against max pain: Above', 'Between the largest put and call strikes: 37%', '79.00 L', '+1.50 L', '₹120.5', '(+4.2%)', '32.00 L',
      '11.8', 'Unclassified', 'ABOVE 24980.0 (BULLISH)', '+0.31', '+50 vs MP 24950', '33%', '68.5', '-10.5 pts | CE:ITM PE:OTM']) expect(t).toContain(part);
    expect(filterConfluence(F.CONFLUENCE.strikes, 'BEARISH')).toHaveLength(0);
    expect(filterConfluence(F.CONFLUENCE.strikes, 'HIGH_SCORE')).toHaveLength(1);
  });

  // T-3669: the Flow / view cell wrapped 4-5 lines ("Consistent with call writing (...) Option AlphaTrend Bullish ABOVE"),
  // making each strike row ~90 px tall. Now a short chip + view word; the full sentence lives in the titles only.
  it('shows flow / view as a short chip and view word, the full sentence only in the tooltip and row detail, never AlphaTrend', () => {
    const sentence = 'Consistent with call writing (OI +2.66L, price -27.6%)';
    const row = { ...F.CONFLUENCE.strikes[0], ce: { ...F.CONFLUENCE.strikes[0].ce, buildup: 'SHORT_BUILDUP', interpretation: sentence, trend: { alphatrend: 'BULLISH', position: 'ABOVE' } } };
    const t = renderToStaticMarkup(<ConfluenceView symbol="NIFTY" range={2} filter="ALL" data={{ ...F.CONFLUENCE, strikes: [row] }} loading={false} setSymbol={noop} setRange={noop} setFilter={noop} {...base} />);
    const cell = t.match(/<td[^>]*data-flow-view="CE"[^>]*>([\s\S]*?)<\/td>/);
    expect(cell).not.toBeNull();
    const text = cell[1].replace(/<[^>]+>/g, '').trim();
    expect(text).toBe('Short buildup Bullish above');
    const full = `${sentence}. Option trend Bullish, price above its trend line`;
    expect(cell[1]).toContain(`title="${full}"`);
    expect(t).toMatch(new RegExp(`<tr[^>]*title="25000 · CE: ${full.replace(/[()+.]/g, '\\$&')} · PE: `));
    expect(t).not.toMatch(/alpha\s*trend/i);
  });
});

describe('option chain', () => {
  it('uses the backend build-up and the service ATM ± 2 signals, never a client-side guess', () => {
    const t = R(<ChainView symbols={['NIFTY', 'BANKNIFTY']} active="NIFTY" setActive={noop} chain={F.q(F.CHAIN)} atm={F.q(F.ATM)} {...base} />);
    for (const part of ['SPOT: 25,010.5', 'ATM: 25000', 'PCR (recorded ATM ±20 window): 1.12', 'PCR (ATM ±5 strikes): 0.94', 'MAX PAIN: 24950',
      '1 long build-up', '1 short build-up', 'CE long build-up pattern', 'CE short build-up pattern', 'Max Pain', '79.00 L', '+2%', 'Signal (ATM±2)',
      'model IV (spot, no dividend) (CE / PE)']) expect(t).toContain(part);
    expect(t).not.toMatch(/\b(BUY|SELL)\b (CE|PE)/);   // T-898: was 'BUY CE 25000', 'SELL CE 25050'
    const sig = atmSignalIndex(F.ATM, 'NIFTY');
    expect([sig.buying, sig.selling]).toEqual([1, 1]);
    expect(atmSignalIndex(F.ATM, 'FINNIFTY').available).toBe(false);
    expect(chainWindow(F.CHAIN.strikes, 25000, 2).map(r => r.strikePrice)).toEqual([24900, 24950, 25000, 25050, 25100]);
  });
});

describe('smart money', () => {
  it('shows the agreement index and consistent-with flow labels, no conviction or institution claim', () => {
    const t = R(<SmartMoneyBlock symbol="NIFTY" sm={F.SMART_MONEY} oiData={F.OI} loading={false} {...base} />);
    for (const part of ['Agreement index / 100', '40', 'Bullish', '+₹1.25 Cr net', 'consistent with put writing', '+₹2.10 Cr', '+₹0.85 Cr',
      'Range: 300 pts', '24900 PE', '25200 CE', '₹215.40 (3.2%)', 'Stable', 'Max pain (descriptive only): 24950']) expect(t).toContain(part);
    expect(t).not.toMatch(/conviction|institutional/i);
    const ins = R(<SmartMoneyBlock symbol="NIFTY" sm={{ status: 'INSUFFICIENT_DATA', reason: 'needs >= 2 recorded snapshots of the session', bias: 'INSUFFICIENT_DATA' }} loading={false} {...base} />);
    expect(ins).toContain('Insufficient data needs >= 2 recorded snapshots of the session');
  });
});

describe('strike buildup lab', () => {
  const cols = [{ live: F.q(F.LAB_STRIKES), timeline: F.q(F.LAB_TIMELINE) }, { live: F.q(null), timeline: F.q(null) }];
  const props = { symbols: ['NIFTY', 'BANKNIFTY'], setMode: noop, range: 5, setRange: noop, filter: 'ALL', setFilter: noop, dates: ['2026-10-07'],
    date: '2026-10-07', setDate: noop, cols, idx: 0, setIdx: noop, playing: false, setPlaying: noop, ...base };
  it('counts classes as the backend gave them and shows materiality, quadrants and playback', () => {
    const t = R(<StrikeLabView {...props} mode="LIVE" isOpen />);
    for (const part of ['Long buildup: 1', 'Short buildup: 1', 'Unclassified: 1', 'Class threshold: price change ≥ 1.50% and OI change ≥ 2.25%',
      'NIFTY strike quadrant', 'ATM: 25000 · Spot: 25,010.5', 'OI change % →', 'Price change % →', '25000 CE', '1 contracts left out', '● LIVE', 'Play', 'LIVE',
      '±7 strikes', 'Calls (CE)']) expect(t).toContain(part);
    expect(countBuildups(F.LAB_STRIKES.strikes)).toEqual({ LONG_BUILDUP: 1, SHORT_BUILDUP: 1, SHORT_COVERING: 0, LONG_UNWINDING: 0, UNCLASSIFIED: 1 });
  });
  it('T-4310 item 4: a zero floor is said as no floor, not as "price change >= 0.00%"', () => {
    const live = F.q({ ...F.LAB_STRIKES, buildup_materiality: { min_price_change_pct: 0, min_oi_change_pct: 0, source: 'settings' } });
    const t = R(<StrikeLabView {...props} cols={[{ live, timeline: F.q(F.LAB_TIMELINE) }, cols[1]]} mode="LIVE" isOpen />);
    expect(t).toContain('No floor: any price or open-interest move');
    expect(t).not.toContain('≥ 0.00%');
  });
  it('historical mode shows the scrubbed time and a no-data message per symbol', () => {
    const t = R(<StrikeLabView {...props} mode="HISTORICAL" isOpen={false} />);
    expect(t).toContain('Wed 7 Oct 09:30');   // the clock glyph is the shared Icon (owner 16 Nov 2026)
    expect(t).toContain('MARKET CLOSED');
    expect(t).toContain('No recorded strike snapshots for Wed 7 Oct');
  });
});

describe('price vs OI', () => {
  it('maps the settings rail, top bar, hover card and six panels; the reading makes no writer claim', () => {
    const t = R(<PriceVsOiView symbol="NIFTY" setSymbol={noop} mode="HISTORICAL" setMode={noop} dates={['2026-10-07']} date="2026-10-07" setDate={noop}
      interval={1} setInterval={noop} strike={null} setStrike={noop} data={F.PVO} loading={false} {...base} />);
    for (const part of ['Expiry: Tue 13 Oct', 'ATM: 25000', 'Straddle: ₹210', 'Strike PCR: 1.092', '25000 strike matrix', 'Spot: ≈ ₹25,010.5',
      'CE price ₹112', 'PE price ₹98', 'Straddle premium ₹210', 'CE open interest 76.00 L (+1.00 L)', 'Price (call vs put)', '25000 - straddle price + PCR',
      'OI (call vs put)', 'OI change (call vs put)', '25000 CE - price vs OI', '25000 PE - price vs OI']) expect(t).toContain(part);
    expect(pointReading(F.PVO.series[1])).toMatch(/put OI rose more than call OI.*does not show who traded/);
  });
});

describe('smart OI', () => {
  it('maps toolbar, HUD, pills and footer', () => {
    const t = R(<SmartOiView symbol="NIFTY" setSymbol={noop} interval={5} setInterval={noop} mode="LIVE" setMode={noop} dates={[]} date={null} setDate={noop}
      range="ALL" setRange={noop} data={F.SMART_OI} loading={false} reload={noop} {...base} />);
    for (const part of ['NIFTY 50 spot 25,010.5', 'Expiry: Tue 13 Oct', 'Strikes 24000 - 26000 (41)', 'O: 24,990.0', 'C: 25,010.5', 'Smart OI: +4,50,000',
      'Put OI (chg day) 0.17 Cr', 'Call OI (chg day) 0.12 Cr', 'PE-CE (chg day) 0.05 Cr', 'OI PCR 1.061', 'Vol PCR (total) 0.990', 'Neutral: 1.00',
      'Selected candle: 2026-10-07 ● 09:20 IST (Index: 2/2)', 'Window: recorded ATM ±20 window']) expect(t).toContain(part);
  });
});

describe('option charts', () => {   // T-2507 L: the index chart is Charts' (the Options copy and its test retired)
  it('option chart shows pills, status and says which original overlays the service does not provide', () => {
    const atm = F.q(F.ATM);
    const t = R(<OptionChartView symbol="NIFTY" setSymbol={noop} optionType="CE" setOptionType={noop} strike={25000} setStrike={noop}
      active={F.q(F.ACTIVE)} candles={F.q(F.CANDLES)} atm={atm} {...base} />);
    for (const part of ['25000', 'ATM', '₹120.5', '▲ OTT', 'NIFTY 50 25000 CE (5-min option chart)', 'Distance from OTT', '+3.25 pts', 'Long buildup',
      'OTT line: not drawn (the service sends its reading, not the line)', 'Above its OTT', 'Option ADX', 'ADX not available per option', 'NIFTY 50 25000 CE · 5-minute candles']) expect(t).toContain(part);
    expect(ottFor(F.ATM, 'NIFTY', 25000, 'PE').opt_above_ott).toBe(false);
    expect(optionCandles(F.CANDLES)).toHaveLength(2);
    // T-1510: the option is never shown alone: its index sits on top in the one paired chart
    const html = renderToStaticMarkup(<OptionChartView symbol="NIFTY" setSymbol={noop} optionType="CE" setOptionType={noop} strike={25000} setStrike={noop}
      active={F.q(F.ACTIVE)} candles={F.q(F.CANDLES)} atm={atm} {...base} />);
    expect(html).toMatch(/data-testid="paired-chart"[^>]*data-mode="pair"/);
    expect(html).toMatch(/data-testid="paired-chart-underlying"[^>]*data-symbol="NIFTY"/);
    expect(html).toMatch(/data-testid="paired-chart-contract"[^>]*data-symbol="NIFTY26O1325000CE"/);
  });
});

