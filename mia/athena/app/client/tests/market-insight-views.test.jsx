import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { SOURCE_PANELS } from '../components/market-insight/source-panels.js';
import TickerBar, { rangePosition } from '../components/market-insight/TickerBar.jsx';
import InsightHeader from '../components/market-insight/InsightHeader.jsx';
import AtmSignalsTable, { filterMatrix } from '../components/market-insight/AtmSignalsTable.jsx';
import { OiSymbolBlock, sessionPoints, timelineSeries, visibleStrikes } from '../components/market-insight/OiAnalyticsTab.jsx';
import { SignalBlock } from '../components/market-insight/SignalRadarTab.jsx';
import { ConfluenceView, filterConfluence } from '../components/market-insight/OptionConfluenceTab.jsx';
import { ChainView, atmSignalIndex, chainWindow } from '../components/market-insight/OptionChainTab.jsx';
import { SmartMoneyBlock } from '../components/market-insight/SmartMoneyTab.jsx';
import { StrikeLabView, countBuildups } from '../components/market-insight/StrikeLabTab.jsx';
import { PriceVsOiView, pointReading } from '../components/market-insight/PriceVsOiTab.jsx';
import { SmartOiView } from '../components/market-insight/SmartOiTab.jsx';
import { IndexChartView, indexCandles } from '../components/market-insight/IndexChartTab.jsx';
import { OptionChartView, ottFor, optionCandles } from '../components/market-insight/OptionChartTab.jsx';
import { TrackerView } from '../components/market-insight/TradeTrackerTab.jsx';
import * as F from './market-insight-fixtures.js';

// T-387 native Market Insight views, rendered from SIMULATED payloads in the service's shapes.
export const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&quot;/g, '"').replace(/&#x27;/g, "'")
  .replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/\s+/g, ' ');
const R = el => text(renderToStaticMarkup(el));
const noop = () => {};
const base = { session: F.OPEN, now: F.NOW };

describe('source panel catalog', () => {
  it('keeps provenance labels for all twelve panels represented in the consolidated screen', () => {
    expect(SOURCE_PANELS.map(x => x[0])).toEqual(['atm-signals', 'option-confluence', 'index-chart', 'option-chart', 'signals', 'trade-tracker',
      'oi-analytics', 'strike-lab', 'price-vs-oi', 'smart-oi', 'chain', 'smart-money']);
  });

  it('header: pair selector, session, source badge, broker state linked to Settings (no credential form)', () => {
    const html = renderToStaticMarkup(<InsightHeader pair="NIFTY_BANKNIFTY" onPair={noop} session={F.OPEN} provider={F.PROVIDER} dataSource="KITE_LIVE" onRefresh={noop} />);
    const t = text(html);
    for (const part of ['NIFTY & BANKNIFTY', 'FINNIFTY & MIDCAP', 'OPEN · 10:05:00 IST', 'KITE ACTIVE · LIVE DATA', 'Refresh']) expect(t).toContain(part);
    expect(html).toContain('href="/settings"');
    expect(html).not.toMatch(/<input|password|api_secret|access_token/i);
  });
});

describe('ticker bar', () => {
  it('maps index rows and never invents a range or a fallback list', () => {
    const t = R(<TickerBar indices={F.INDICES.indices} vix={F.INDICES.vix} breadth={F.INDICES.breadth} activeSymbols={['NIFTY', 'BANKNIFTY']} />);
    for (const part of ['NIFTY 50', '25,010.5', '+60.25', '▲ +0.24%', '▼ -0.21%', 'India VIX 11.20', '31 advancing / 19 declining']) expect(t).toContain(part);
    expect(rangePosition(F.INDICES.indices[2])).toBeNull();          // FINNIFTY sent no high/low: no bar
    expect(rangePosition(F.INDICES.indices[0])).toBeCloseTo(70.5, 0);
    expect(R(<TickerBar indices={[]} error="HTTP 502" />)).toContain('Index levels unavailable: HTTP 502');
    expect(R(<TickerBar indices={[]} />)).not.toContain('23,240');   // the original's hard-coded default list
  });
});

describe('ATM ± 2 signals', () => {
  it('maps corridor, matrix and top picks with rule-match wording, score bands and PCR windows', () => {
    const t = R(<AtmSignalsTable data={F.ATM} loading={false} {...base} />);
    // T-898: was 'BUY CE 25000', 'T1: ₹150.6 | SL: ₹90.4', 'SELL CE 25050', 'Credit: ₹98.2 | Tgt: ₹29.5' (advice verbs, targets, stops)
    for (const part of ['8.10 Cr', '(+4.00 L CE : +9.00 L PE change)', 'Corridor PCR · ATM ±2 strikes', '1.13', 'OTT BULLISH', 'ADX 23.4',
      'PCR by window', 'ATM ±5 strikes: 0.94 / 1.01', 'CE long build-up pattern', 'pattern: call-side confluence 72 (UNCALIBRATED) · 25000 CE long build-up',
      'CE short build-up pattern', 'pattern: call-side confluence 66 (UNCALIBRATED) · 25050 CE short build-up', 'Balanced range (UNCALIBRATED ≥ 1.20 / ≤ 0.80)',
      'band MEDIUM (UNCALIBRATED)', 'Rule match (unvalidated)', 'Unclassified', 'Long buildup', 'Left out: 24900', 'Score (UNCALIBRATED)', '-10.5 pts from spot',
      'ΔOI since 09:15 today', 'score 65 / 55, band 85 / 70) are UNCALIBRATED']) expect(t).toContain(part);
    expect(t).not.toMatch(/\b(BUY|SELL)\b (CE|PE)|T1:|SL:|Credit:|Tgt:/);
    expect(filterMatrix(F.ATM.data[0].strikes_matrix, 'BUYER').map(r => r.strike)).toEqual([25000]);
    expect(filterMatrix(F.ATM.data[0].strikes_matrix, 'SELLER').map(r => r.strike)).toEqual([25050]);
  });

  it('labels empty and unavailable states', () => {
    expect(R(<AtmSignalsTable data={null} error="MIA Insight data service (:8004) unavailable" loading={false} {...base} />))
      .toMatch(/Unavailable MIA Insight data service \(:8004\) unavailable.*Waiting for the ATM ± 2 option chain/);
  });
});

describe('OI analytics', () => {
  it('maps KPIs with the PCR window, wall strength and caveat, and both charts', () => {
    const t = R(<OiSymbolBlock symbol="NIFTY" data={F.OI} loading={false} {...base} />);
    for (const part of ['Put / call ratio (PCR) · recorded ATM ±20 window', '1.12', 'ATM ±5 PCR 0.94 (ATM ±5 strikes)',
      'OI share (calls : puts)', 'calls 47.2 % : puts 52.8 %', 'Largest put OI', '24900 PE', 'CLEAR (margin 22.5% to runner-up 24800)', '25200 CE', 'WEAK', 'no evidence',
      'NIFTY intraday OI timeline (ATM ±20 strikes)', 'PCR (recorded ATM ±20 window, per snapshot): 1.12',
      'NIFTY strike OI (ATM ±15 strikes)', 'Max Pain: 24950', 'ATM: 25000', 'Spot: 25010.5', 'Live']) expect(t).toContain(part);
    expect(sessionPoints(F.OI.timeline)).toHaveLength(2);
    expect(timelineSeries([{ ce_oi: null, pe_oi: 5 }], 'diff')).toEqual([[null]]);
    expect(visibleStrikes(F.OI.strike_comparison, 25000, 1).map(r => r.strike)).toEqual([24950, 25000, 25050]);
  });

  it('says insufficient / unavailable instead of inventing PCR 1.0 or 50% pressure', () => {
    const t = R(<OiSymbolBlock symbol="NIFTY" data={null} error="Kite session expired" loading={false} {...base} />);
    expect(t).toContain('Unavailable Kite session expired');
    expect(t).not.toMatch(/\b1\.00\b|50% PE/);
    expect(t).toContain('Awaiting intraday snapshots');
  });
});

describe('signal radar', () => {
  it('shows the agreement index, never a certainty, and no strategy card (T-898)', () => {
    const t = R(<SignalBlock symbol="NIFTY" sig={F.DECISION} spot={25010.5} loading={false} {...base} />);
    for (const part of ['Agreement index: 25 / 100', 'NOT a probability', 'Positioning (35%)', '58 / 100', 'Straddle decay (20%)', 'STATE: WATCH',
      'Rule readings (UNCALIBRATED): mixed or low agreement', 'Direction cut-offs ≥ 60 / ≤ 40: UNCALIBRATED', 'not scored',
      'No strategy suggestion, target, stop or probability is shown here (T-898).', 'Decision support only']) expect(t).toContain(part);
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
    for (const part of ['₹25,010.5', 'Step: 50 pts | Scope: ATM ± 2', 'Corridor PCR (ATM ± 2 strikes): 1.08', 'Net ΔOI: +5.00 L', 'Largest put OI: 24900',
      'CE: Consistent with call buying', 'Shonya / MaxPainGravity: ABOVE', 'Proximity / CorridorPosition: 37%', '79.00 L', '+1.50 L', '₹120.5', '(+4.2%)', '32.00 L',
      '11.8', 'Unclassified', 'ABOVE 24980.0 (BULLISH)', '+0.31', '+50 vs MP 24950', '33%', '68.5', '-10.5 pts | CE:ITM PE:OTM']) expect(t).toContain(part);
    expect(filterConfluence(F.CONFLUENCE.strikes, 'BEARISH')).toHaveLength(0);
    expect(filterConfluence(F.CONFLUENCE.strikes, 'HIGH_SCORE')).toHaveLength(1);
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
    for (const part of ['Agreement index / 100', '40', 'BULLISH', '+₹1.25 Cr net', 'consistent with put writing', '+₹2.10 Cr', '+₹0.85 Cr',
      'RANGE: 300 PTS', '24900 PE', '25200 CE', '₹215.4 (3.2%)', 'STABLE', 'Max pain (descriptive only): 24950']) expect(t).toContain(part);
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
      'NIFTY strike quadrant', 'ATM: 25000 · Spot: 25,010.5', 'OI change % →', 'Price change % →', '25000 CE', '1 contracts left out', '● LIVE', '🕒 LIVE',
      '±7 strikes', 'Calls (CE)']) expect(t).toContain(part);
    expect(countBuildups(F.LAB_STRIKES.strikes)).toEqual({ LONG_BUILDUP: 1, SHORT_BUILDUP: 1, SHORT_COVERING: 0, LONG_UNWINDING: 0, UNCLASSIFIED: 1 });
  });
  it('historical mode shows the scrubbed time and a no-data message per symbol', () => {
    const t = R(<StrikeLabView {...props} mode="HISTORICAL" isOpen={false} />);
    expect(t).toContain('🕒 2026-10-07 09:30');
    expect(t).toContain('MARKET CLOSED');
    expect(t).toContain('No recorded strike snapshots for 2026-10-07');
  });
});

describe('price vs OI', () => {
  it('maps the settings rail, top bar, hover card and six panels; the reading makes no writer claim', () => {
    const t = R(<PriceVsOiView symbol="NIFTY" setSymbol={noop} mode="HISTORICAL" setMode={noop} dates={['2026-10-07']} date="2026-10-07" setDate={noop}
      interval={1} setInterval={noop} strike={null} setStrike={noop} data={F.PVO} loading={false} {...base} />);
    for (const part of ['Expiry: 2026-10-13', 'ATM: 25000', 'Straddle: ₹210', 'Strike PCR: 1.092', '25000 strike matrix', 'Spot: ≈ ₹25,010.5',
      'CE price ₹112', 'PE price ₹98', 'Straddle premium ₹210', 'CE open interest 76.00 L (+1.00 L)', '📈 Price (call vs put)', '25000 - straddle price + PCR',
      '📊 OI (call vs put)', '📊 OI change (call vs put)', '25000 CE - price vs OI', '25000 PE - price vs OI']) expect(t).toContain(part);
    expect(pointReading(F.PVO.series[1])).toMatch(/put OI rose more than call OI.*does not show who wrote/);
  });
});

describe('smart OI', () => {
  it('maps toolbar, HUD, pills and footer', () => {
    const t = R(<SmartOiView symbol="NIFTY" setSymbol={noop} interval={5} setInterval={noop} mode="LIVE" setMode={noop} dates={[]} date={null} setDate={noop}
      range="ALL" setRange={noop} data={F.SMART_OI} loading={false} reload={noop} {...base} />);
    for (const part of ['NIFTY SPOT 25,010.5', 'Expiry: 2026-10-13', 'Strikes 24000 - 26000 (41)', 'O: 24990.0', 'C: 25010.5', 'Smart OI: +4,50,000',
      'Put OI (chg day) 0.17 Cr', 'Call OI (chg day) 0.12 Cr', 'PE-CE (chg day) 0.05 Cr', 'OI PCR 1.061', 'Vol PCR (total) 0.990', 'Neutral: 1.00',
      'Selected candle: 2026-10-07 ● 09:20 IST (Index: 2/2)', 'Window: recorded ATM ±20 window']) expect(t).toContain(part);
  });
});

describe('index and option charts', () => {
  it('index candles come from the service `candles`, labelled as built from snapshots', () => {
    expect(indexCandles(F.SMART_OI)).toHaveLength(2);
    const t = R(<IndexChartView symbol="NIFTY" setSymbol={noop} interval={5} setInterval={noop} data={F.SMART_OI} loading={false} {...base} />);
    expect(t).toContain('not exchange OHLC bars');
    expect(t).toContain('C 25010.5');
  });
  it('option chart shows pills, status and says which original overlays the service does not provide', () => {
    const atm = F.q(F.ATM);
    const t = R(<OptionChartView symbol="NIFTY" setSymbol={noop} optionType="CE" setOptionType={noop} strike={25000} setStrike={noop}
      active={F.q(F.ACTIVE)} candles={F.q(F.CANDLES)} atm={atm} {...base} />);
    for (const part of ['25000', 'ATM', '₹120.5', '▲ OTT', 'NIFTY 25000 CE (5-min option chart)', 'Distance from OTT', '+3.25 pts', 'Long buildup',
      'OTT line: not available', 'Option ADX', 'Not available: MIA', 'Contract NIFTY26O1325000CE']) expect(t).toContain(part);
    expect(ottFor(F.ATM, 'NIFTY', 25000, 'PE').opt_above_ott).toBe(false);
    expect(optionCandles(F.CANDLES)).toHaveLength(2);
  });
});

describe('trade tracker', () => {
  it('shows NOT APPLICABLE with the reason, no bot controls and no invented P&L', () => {
    const html = renderToStaticMarkup(<TrackerView dash={F.q(F.TRACKER)} history={F.q(F.TRACKER_HISTORY)} atm={F.q(F.ATM)} {...base} />);
    const t = text(html);
    expect(t).toContain('NOT APPLICABLE');
    expect(t).toContain('Insight never trades');
    expect(t).not.toMatch(/Pause Bot|Enable Bot|Square Off|₹0/);
    expect(t).toContain('Peak (MFE)');
  });
});
