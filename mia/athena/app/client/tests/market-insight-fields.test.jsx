import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import InsightHeader from '../components/market-insight/InsightHeader.jsx';
import TickerBar from '../components/market-insight/TickerBar.jsx';
import AtmSignalsTable from '../components/market-insight/AtmSignalsTable.jsx';
import { ConfluenceView } from '../components/market-insight/OptionConfluenceTab.jsx';
import { IndexChartView } from '../components/market-insight/IndexChartTab.jsx';
import { OptionChartView } from '../components/market-insight/OptionChartTab.jsx';
import { SignalBlock } from '../components/market-insight/SignalRadarTab.jsx';
import { TrackerView } from '../components/market-insight/TradeTrackerTab.jsx';
import { OiSymbolBlock } from '../components/market-insight/OiAnalyticsTab.jsx';
import { StrikeLabView } from '../components/market-insight/StrikeLabTab.jsx';
import { PriceVsOiView } from '../components/market-insight/PriceVsOiTab.jsx';
import { SmartOiView } from '../components/market-insight/SmartOiTab.jsx';
import { ChainView } from '../components/market-insight/OptionChainTab.jsx';
import { SmartMoneyBlock } from '../components/market-insight/SmartMoneyTab.jsx';
import * as F from './market-insight-fixtures.js';
import { MarketInsightV2View } from '../components/market-insight/v2/MarketInsightV2.jsx';
import { FIXTURE_RENDERERS, V2_DATA } from './market-insight-v2-fixtures.jsx';

// T-387 field checklist. Every field the ORIGINAL Insight UI shows (mia/insight-reference/source: index.html, header.js,
// ticker_bar.js and components/*.js), mapped to the label the native page shows it under. [original, native].
// Where the native wording differs it is a T-372 honesty change (agreement index, rule match, consistent-with,
// PCR window) or the service does not provide the value and the page says so ("not available", "n/a").
const noop = () => {};
const base = { session: F.OPEN, now: F.NOW };
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&quot;/g, '"').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');
const R = el => text(renderToStaticMarkup(el));
const atm = F.q(F.ATM);
const labCols = [{ live: F.q(F.LAB_STRIKES), timeline: F.q(F.LAB_TIMELINE) }, { live: F.q(F.LAB_STRIKES), timeline: F.q(F.LAB_TIMELINE) }];

const SCREENS = {
  shell: () => ALL_Q.map(q => renderV2({ q })).join(' '),
  header: () => R(<InsightHeader pair="NIFTY_BANKNIFTY" onPair={noop} session={F.OPEN} provider={F.PROVIDER} dataSource="KITE_LIVE" onRefresh={noop} />),
  ticker: () => R(<TickerBar indices={F.INDICES.indices} vix={F.INDICES.vix} breadth={F.INDICES.breadth} activeSymbols={['NIFTY']} />),
  atm: () => R(<AtmSignalsTable data={F.ATM} loading={false} {...base} />),
  confluence: () => R(<ConfluenceView symbol="NIFTY" range={2} filter="ALL" data={F.CONFLUENCE} loading={false} setSymbol={noop} setRange={noop} setFilter={noop} {...base} />),
  indexChart: () => R(<IndexChartView symbol="NIFTY" setSymbol={noop} interval={5} setInterval={noop} data={F.SMART_OI} loading={false} {...base} />),
  optionChart: () => R(<OptionChartView symbol="NIFTY" setSymbol={noop} optionType="CE" setOptionType={noop} strike={25000} setStrike={noop}
    active={F.q(F.ACTIVE)} candles={F.q(F.CANDLES)} atm={atm} {...base} />),
  radar: () => R(<SignalBlock symbol="NIFTY" sig={F.DECISION} spot={25010.5} loading={false} {...base} />),
  tracker: () => R(<TrackerView dash={F.q(F.TRACKER)} history={F.q(F.TRACKER_HISTORY)} atm={atm} {...base} />),
  oi: () => R(<OiSymbolBlock symbol="NIFTY" data={F.OI} loading={false} {...base} />),
  lab: () => R(<StrikeLabView symbols={['NIFTY', 'BANKNIFTY']} mode="LIVE" setMode={noop} range={5} setRange={noop} filter="ALL" setFilter={noop}
    dates={['2026-10-07']} date="2026-10-07" setDate={noop} cols={labCols} idx={0} setIdx={noop} playing={false} setPlaying={noop} isOpen {...base} />),
  pvo: () => R(<PriceVsOiView symbol="NIFTY" setSymbol={noop} mode="HISTORICAL" setMode={noop} dates={['2026-10-07']} date="2026-10-07" setDate={noop}
    interval={1} setInterval={noop} strike={null} setStrike={noop} data={F.PVO} loading={false} {...base} />),
  smartOi: () => R(<SmartOiView symbol="NIFTY" setSymbol={noop} interval={5} setInterval={noop} mode="HISTORICAL" setMode={noop} dates={['2026-10-07']}
    date="2026-10-07" setDate={noop} range="ALL" setRange={noop} data={F.SMART_OI} loading={false} reload={noop} {...base} />),
  chain: () => R(<ChainView symbols={['NIFTY', 'BANKNIFTY']} active="NIFTY" setActive={noop} chain={F.q(F.CHAIN)} atm={atm} {...base} />),
  smartMoney: () => R(<SmartMoneyBlock symbol="NIFTY" sm={F.SMART_MONEY} oiData={F.OI} loading={false} {...base} />),
};

export const CHECKLIST = {
  shell: [
    ['Tab: LIVE ATM ± 2 SIGNALS & MATRIX', 'Live ATM ± 2 signals & matrix'], ['Tab: OPTION CONFLUENCE (ATM ± 2)', 'Option confluence (ATM ± 2)'],
    ['Tab: INDEX PINESCRIPT CHART', 'Index chart'], ['Tab: OPTION PINESCRIPT CHART', 'Option chart'], ['Tab: SIGNAL RADAR & TRADE GUIDE', 'Signal radar & trade guide'],
    ['Tab: SMART TRADE BOT', 'Smart trade bot'], ['Tab: CALL vs PUT OI ANALYTICS', 'Call vs put OI analytics'], ['Tab: STRIKE BUILDUP LAB', 'Strike buildup lab'],
    ['Tab: PRICE vs OI MATRIX', 'Price vs OI matrix'], ['Tab: SMART OI TRENDS', 'Smart OI trends'], ['Tab: OPTION CHAIN MATRIX', 'Option chain matrix'],
    ['Tab: SMART MONEY & WALLS', 'Smart money & walls'],
  ],
  header: [['Pair: NIFTY & BANKNIFTY', 'NIFTY & BANKNIFTY'], ['Pair: FINNIFTY & MIDCAP', 'FINNIFTY & MIDCAP'], ['Session state', 'OPEN'],
    ['Session time IST', '10:05:00 IST'], ['Kite status and data source', 'KITE ACTIVE · LIVE DATA'], ['Manual refresh', 'Refresh']],
  ticker: [['Index name', 'NIFTY 50'], ['% change badge', '▲ +0.24%'], ['Last price', '25,010.5'], ['Change', '+60.25'], ['Range bar Low / High', 'L 24940.0 · H 25040.0']],
  atm: [['Title CONTINUOUS LIVE ATM ± 2 SIGNALS & STRIKE MATRIX', 'Live ATM ± 2 signals & strike matrix'], ['LIVE UPDATING (N INDICES)', '2 indices'],
    ['INDEX pills', 'MIDCPNIFTY'], ['STRIKE MATRIX (5)', 'Strike matrix (5)'], ['BUY SIGNALS ONLY', 'Long build-up patterns'], ['SELL SIGNALS ONLY', 'Short build-up patterns'],
    ['AI TOP PICKS (4 INDICES)', 'Top rule matches (4 indices)'], ['SPOT & ATM', 'spot & ATM'], ['ATM ± 2 CORRIDOR TOTAL OI', 'ATM ± 2 corridor total OI'],
    ['corridor CE : PE OI change', '+4.00 L CE : +9.00 L PE change'], ['DIFFERENCE IN OI (NET BIAS)', 'Difference in OI (PE - CE)'], ['ΔOI Diff', 'ΔOI diff: +5.00 L'],
    ['CORRIDOR PCR', 'Corridor PCR · ATM ±2 strikes'], ['SPOT PINESCRIPT OTT & ADX', 'Spot OTT & ADX'], ['ADX value', 'ADX 23.4'],
    ['Column STRIKE / TAG', 'Strike / tag'], ['pts from spot', 'pts from spot'], ['Column CALL (CE) CONTRACT & OI', 'Call (CE) contract & OI'],
    ['CE LTP & %', '₹120.5 +4.2%'], ['OI (OI change)', 'OI: 79.00 L (+1.50 L)'], ['Buildup badge', 'Long buildup'], ['Opt > OTT (+₹d)', 'Option above its OTT (+₹3.25)'],
    ['Under OTT', 'Option under its OTT'], ['Column OI DIFFERENCE & PCR', 'OI difference & PCR'], ['Strike PCR', 'Strike PCR: 1.11'], ['Dominant writer (T-898: removed, OI shows no writer)', 'Strike PCR: 1.11'],
    ['Column PUT (PE) CONTRACT & OI', 'Put (PE) contract & OI'], ['Column ACTION SIGNAL (BUY / SELL)', 'Pattern (rule match)'], ['Buy action label (T-898: a pattern)', 'pattern: call-side confluence 72 (UNCALIBRATED) · 25000 CE long build-up'],
    ['T1 / SL (T-898: removed)', 'Patterns are readings, never orders.'], ['Credit / Tgt (T-898: removed)', 'Patterns are readings, never orders.'], ['NEUTRAL + reason', 'No rule met (strike score 55)'],
    ['Column TQS SCORE', 'Score (UNCALIBRATED)'], ['TQS /100', '72 /100'], ['Conviction band', 'band MEDIUM (UNCALIBRATED)'], ['Column 5m CHART (CE 5m / PE 5m)', 'CE 5m'],
  ],
  confluence: [['Title OPTION CONFLUENCE ANALYSIS (ATM ± 2)', 'Option confluence analysis (ATM ± 2)'], ['LIVE STREAMING badge', 'KITE_LIVE'],
    ['INDEX selector', 'BANKNIFTY'], ['CORRIDOR ATM ± 2 (5) / ± 3 (7) / ± 5 (11)', '± 5 (11)'], ['Filter ALL / BULLISH / BEARISH', 'Bearish'],
    ['HIGH CONVICTION filter', 'High score (≥65 or ≤35, UNCALIBRATED)'], ['UNDERLYING SPOT', 'underlying spot'], ['(ATM: x)', '(ATM: 25000)'], ['Step / Scope', 'Step: 50 pts | Scope: ATM ± 2'],
    ['OVERALL CORRIDOR CONFLUENCE', 'Overall corridor confluence'], ['score /100', '62.5'], ['PCR | Net ΔOI', 'Net ΔOI: +5.00 L'], ['KEY ANCHORS Strong Support', 'Largest put OI: 24900'],
    ['Strong Resistance', 'Largest call OI: 25200'], ['CE & PE POSITIONING FLOW', 'CE & PE positioning flow'], ['PRICE BEHAVIOUR INDICATORS', 'Price behaviour indicators'],
    ['AlphaTrend state', 'AlphaTrend: BULLISH'], ['TrendDir strength', 'TrendDir: +0.31'], ['Shonya', 'Shonya / MaxPainGravity: ABOVE'], ['Proximity', 'Proximity / CorridorPosition: 37%'],
    ['STRIKE (ANCHOR) / PRICE / TAG', 'Strike (anchor)'], ['CALL (CE) CONTRACT & POSITIONING', 'Call (CE) contract & positioning'], ['CORRIDOR FLOW', 'Corridor flow'],
    ['PUT (PE) CONTRACT & POSITIONING', 'Put (PE) contract & positioning'], ['PRICE CONFIRMATION (PINESCRIPT)', 'Price confirmation'], ['FINAL CONFLUENCE & VERDICT', 'Final confluence & verdict'],
    ['OI', 'OI'], ['ΔOI', 'ΔOI'], ['LTP', 'LTP'], ['VOL', 'Vol'], ['IV', 'Model IV'], ['FLOW / VIEW', 'Flow / view'], ['ΔDIFF', 'ΔDiff'], ['PCR', 'PCR'], ['ALPHATREND', 'AlphaTrend'],
    ['TRENDDIR', 'TrendDir'], ['SHONYA', 'Shonya'], ['PROXIMITY', 'Proximity'], ['SCORE', 'Score'], ['BIAS', 'Bias'], ['ACTIONABLE SIGNAL & INTERPRETATION', 'Signal & interpretation'],
    ['5M CHART', '5m chart'], ['distance | moneyness', '-10.5 pts | CE:ITM PE:OTM'], ['Interpretation text', 'Consistent with call buying (OI +1.50 L, price +4.2%)'],
  ],
  indexChart: [['Index: selector', 'Index:'], ['Interval 1M/3M/5M/15M', '15M'], ['LIVE CANDLES', 'LIVE CANDLES']],
  optionChart: [['Index:', 'Index:'], ['CALLS (CE) / PUTS (PE)', 'Puts (PE)'], ['5-MIN CANDLES', '5-MIN CANDLES'], ['ATM ± 2 Strikes: pills', 'ATM ± 2 strikes:'],
    ['pill LTP', '₹120.5'], ['pill OTT state', '▲ OTT'], ['Title SYM STRIKE TYPE (5-Min Option Chart)', 'NIFTY 25000 CE (5-min option chart)'],
    ['Trigger badge', 'Option above its OTT (rule reading, unvalidated)'], ['Option Premium (LTP)', 'Option premium (LTP)'], ['PineScript OTT Line', 'OTT line'],
    ['Distance from OTT', 'Distance from OTT'], ['Open Interest (OI)', 'Open interest (OI)'], ['Institutional Buildup', 'Build-up (backend class)'], ['Option ADX Speed', 'Option ADX'],
    ['Legend OTT / MAVG / Buy / Exit markers', 'MAVG line: not available'], ['OPTION PREMIUM ADX & DMI MOMENTUM (5-MIN)', 'Option premium ADX & DMI momentum (5-min)'],
    ['ATM ± 2 table below', 'Live ATM ± 2 signals & strike matrix']],
  radar: [['SIGNAL & TRADE RADAR', 'NIFTY rule readings'], ['SPOT', 'SPOT: 25,010.5'], ['Regime title', 'Rule readings (UNCALIBRATED): mixed or low agreement'],
    ['CERTAINTY: x%', 'Agreement index: 25 / 100'], ['Regime description', 'Score (UNCALIBRATED) 62.5/100'], ['CONFLUENCE SCORE & RADAR', 'Confluence score & radar'],
    ['OUT OF 100', 'score / 100 (UNCALIBRATED)'], ['Direction badge', 'BULLISH ▲'], ['STATE', 'STATE: WATCH'], ['POSITIONING (35%)', 'Positioning (35%)'],
    ['PRICE ACTION (30%)', 'Price action (30%)'], ['WALL PROXIMITY (15%)', 'Largest-OI position (shown, not voted) (15%)'], ['STRADDLE DECAY (20%)', 'Straddle decay (20%)'],
    // T-898 (audit M25b): the strategy tabs and cards (iron condor, POP, targets, stops, buyer card) are removed; each maps to the notice
    ['AI Top Pick', 'Agreement index: 25 / 100'], ['Option Seller (Decay)', 'No strategy suggestion, target, stop or probability is shown here (T-898).'], ['Option Buyer (Momentum)', 'No strategy suggestion, target, stop or probability is shown here (T-898).'], ['LOT: x QTY', 'No strategy suggestion, target, stop or probability is shown here (T-898).'],
    ['Strategy name', 'No strategy suggestion, target, stop or probability is shown here (T-898).'], ['POP', 'No strategy suggestion, target, stop or probability is shown here (T-898).'], ['Action legs', 'No strategy suggestion, target, stop or probability is shown here (T-898).'],
    ['NET CREDIT (MAX PROFIT)', 'No strategy suggestion, target, stop or probability is shown here (T-898).'], ['SAFETY CUSHION', 'No strategy suggestion, target, stop or probability is shown here (T-898).'], ['DAILY THETA DECAY', 'No strategy suggestion, target, stop or probability is shown here (T-898).'], ['MAX RISK (DEFINED)', 'No strategy suggestion, target, stop or probability is shown here (T-898).'],
    ['Target Exit', 'No strategy suggestion, target, stop or probability is shown here (T-898).'], ['Stop Loss', 'No strategy suggestion, target, stop or probability is shown here (T-898).'], ['Seller rationale', 'No strategy suggestion, target, stop or probability is shown here (T-898).'], ['MARKET REGIME', 'Rule readings (UNCALIBRATED)'],
    ['CONFIDENCE / CERTAINTY', 'Agreement index: 25 / 100'], ['EXECUTION TIP', 'Decision support only']],
  tracker: [['INSTITUTIONAL SMART TRADE BOT', 'Smart trade bot (paper trading)'], ['RUNNING / PAUSED / CIRCUIT BREAKER', 'Not applicable'], ['DAY P&L / Limit', 'Day P&L / limit'],
    ['CONCURRENCY', 'Concurrency'], ['NET COMBINED P&L (AFTER BROKERAGE)', 'Net combined P&L (after brokerage)'], ['OVERALL WIN RATE & EXPECTANCY', 'Win rate & expectancy'],
    ['BUYER REGIME PROFIT', 'Buyer rule P&L'], ['SELLER REGIME PROFIT', 'Seller rule P&L'], ['CATEGORY-WISE P&L BY INDEX', 'Category-wise P&L by index'],
    ['TIME-OF-DAY SESSION PERFORMANCE', 'Time-of-day session performance (net P&L)'], ['MORNING (09:15 - 11:30)', 'Morning (09:15 - 11:30)'],
    ['MIDDAY (11:30 - 13:30)', 'Midday (11:30 - 13:30)'], ['AFTERNOON (13:30 - 15:35)', 'Afternoon (13:30 - 15:35)'], ['ACTIVE LIVE POSITIONS', 'Active live positions'],
    ['ADAPTIVE LEARNING & QUALITY GATES', 'Adaptive learning & quality gates'], ['COMPLETED TRADES JOURNAL', 'Completed trades journal'], ['Journal: Symbol … Exit Reason', 'Exit reason'],
    ['Journal: Peak (MFE) / Max DD (MAE)', 'Max DD (MAE)'], ['ATM ± 2 table in the bot tab', 'Live ATM ± 2 signals & strike matrix']],
  oi: [['Symbol + source badge', 'KITE · KITE_LIVE'], ['SPOT', 'SPOT: 25,010.5'], ['PUT / CALL RATIO (PCR)', 'Put / call ratio (PCR) · recorded ATM ±20 window'],
    ['PCR bias text', 'Balanced range (UNCALIBRATED ≥ 1.20 / ≤ 0.80)'], ['WRITER PRESSURE', 'OI share (calls : puts)'], ['x% PE : y% CE', 'calls 47.2 % : puts 52.8 %'],
    ['PUT SUPPORT WALL', 'Largest put OI'], ['Strength: x Contracts', 'OI 95.00 L units'], ['CALL RESISTANCE WALL', 'Largest call OI'],
    ['INTRADAY OI TIMELINE (ATM ± 20 STRIKES)', 'intraday OI timeline (ATM ±20 strikes)'], ['TOTAL / CHANGE / NET DIFF', 'Net diff'], ['HUD time', '🕒 10:04'],
    ['HUD SPOT', 'SPOT: 25010.5'], ['HUD PE OI', 'PE OI: 6.94 Cr'], ['HUD CE OI', 'CE OI: 6.20 Cr'], ['HUD DIFF', 'DIFF (CE - PE)'], ['HUD PCR', 'PCR (recorded ATM ±20 window, per snapshot'],
    ['Legend PUT OI / CALL OI / SPOT PRICE (Secondary Axis)', 'SPOT PRICE (secondary axis)'], ['STRIKE OI (ATM ± N STRIKES)', 'strike OI (ATM ±15 strikes)'],
    ['Change + Total / OI Change / Total OI', 'Change + Total'], ['±10 / ±15 / ±20', '±20'], ['Legend Call OI Increase / Decrease', 'Call OI decrease'],
    ['Legend Put OI Increase / Decrease', 'Put OI increase'], ['Legend ATM', 'ATM: 25000'], ['Legend Max Pain', 'Max Pain: 24950'], ['Legend Spot', 'Spot: 25010.5']],
  lab: [['Pair badge', 'NIFTY & BANKNIFTY'], ['Live / Historical', 'Historical'], ['±5 / ±7 / ±10 Strikes', '±10 strikes'], ['All (CE + PE) / Calls / Puts', 'All (CE + PE)'],
    ['Legend Long Buildup + count', 'Long buildup: 2'], ['Legend Short Buildup', 'Short buildup: 2'], ['Legend Short Covering', 'Short covering: 0'], ['Legend Long Unwinding', 'Long unwinding: 0'],
    ['SYMBOL STRIKE QUADRANT', 'NIFTY strike quadrant'], ['ATM badge', 'ATM: 25000'], ['Spot text', 'Spot: 25,010.5'], ['Axis OI Change %', 'OI change % →'],
    ['Axis Price Change %', 'Price change % →'], ['Quadrant watermarks', 'Short covering'], ['Bubble label', '25000 PE'], ['PLAY', '▶ Play'], ['LIVE', '● LIVE'],
    ['Scrubbed time', '🕒 LIVE'], ['Hover card prompt', 'Hover or tap a bubble']],
  pvo: [['IDX select ‹ ›', '‹'], ['Select Mode', 'Select mode'], ['Date ‹ ›', 'Date 2026-10-07 ‹ ›'], ['Expiry', 'Expiry: 2026-10-13'], ['Timeframe 1m/3m/5m/15m', '15m'],
    ['Select Strike / ATM', 'Select strike · ATM: 25000'], ['Strike row ATM tag', 'ATM'], ['STRIKE MATRIX hero', '25000 strike matrix'], ['Spot ≈', 'Spot: ≈ ₹25,010.5'],
    ['Straddle pill', 'Straddle: ₹210'], ['PCR pill', 'Strike PCR: 1.092'], ['LIVE / MARKET CLOSED', '● LIVE'], ['HUD CE Price', 'CE price ₹112'], ['HUD PE Price', 'PE price ₹98'],
    ['HUD Straddle Premium', 'Straddle premium ₹210'], ['HUD Strike PCR', 'Strike PCR 1.092'], ['HUD CE Open Interest', 'CE open interest 76.00 L'], ['HUD PE Open Interest', 'PE open interest 83.00 L'],
    ['HUD insight', '💡 Since the session'], ['Panel Price (Call vs Put)', '📈 Price (call vs put)'], ['Panel Straddle Price + PCR', 'straddle price + PCR'],
    ['Panel OI (Call vs Put)', '📊 OI (call vs put)'], ['Panel OI Change (Call vs Put)', '📊 OI change (call vs put)'], ['Panel CE - Price vs OI', '25000 CE - price vs OI'],
    ['Panel PE - Price vs OI', '25000 PE - price vs OI']],
  smartOi: [['Symbol select', 'MIDCPNIFTY'], ['Expiry', 'Expiry: 2026-10-13'], ['1m/3m/5m/15m', '3m'], ['Live / Historical', 'Historical'], ['Date select', '2026-10-07'],
    ['Range All / ±10 / ±5', '±5'], ['Strike bounds', 'Strikes 24000 - 26000 (41)'], ['SPOT chip', 'NIFTY SPOT 25,010.5'], ['Refresh', '⚡ Refresh'],
    ['Legend OHLC / Smart OI Flow / Volume', 'OHLC · Smart OI flow · Volume'], ['HUD O H L C', 'H: 25015.0'], ['HUD Smart OI', 'Smart OI: +4,50,000'],
    ['Put OI (Chg Day)', 'Put OI (chg day)'], ['Call OI (Chg Day)', 'Call OI (chg day)'], ['PE-CE (Chg Day)', 'PE-CE (chg day)'], ['OI PCR', 'OI PCR 1.061'],
    ['Vol PCR (Total)', 'Vol PCR (total) 0.990'], ['Neutral: 1.00', 'Neutral: 1.00'], ['Selected Candle footer', 'Selected candle: 2026-10-07 ● 09:20 IST (Index: 2/2)']],
  chain: [['OPTION CHAIN MATRIX', 'Option chain matrix'], ['Symbol switch', 'BANKNIFTY'], ['ATM ± 2 / ±10 / ±15 / ALL', '±15'], ['Centered / Table', 'Centred (compact)'],
    ['SPOT', 'SPOT: 25,010.5'], ['ATM', 'ATM: 25000'], ['PCR', 'PCR (recorded ATM ±20 window): 1.12'], ['MAX PAIN', 'MAX PAIN: 24950'],
    ['ATM ± 2 BUYING / SELLING', '1 long build-up'], ['Source badge', 'KITE · KITE_LIVE'], ['Super header Call / Put', 'Call'], ['Buildup', 'Buildup'], ['Volume', 'Volume'],
    ['OI Chg%', 'OI chg%'], ['OI', 'OI'], ['LTP', 'LTP'], ['Strike', 'Strike'], ['Signal (ATM±2)', 'Signal (ATM±2)'], ['IV', 'model IV (spot, no dividend) (CE / PE)'], ['Max Pain tag', 'Max Pain'],
    ['Buildup short label', 'LB']],
  smartMoney: [['SMART MONEY FLOW', 'OI-change premium flow'], ['LIVE badge', 'KITE · KITE_LIVE'], ['SPOT', 'SPOT: 25,010.5'], ['INSTITUTIONAL CONVICTION', 'Flow agreement index'],
    ['CONVICTION / 100', 'Agreement index / 100'], ['Bias badge', 'BULLISH'], ['Label', 'Bullish OI-change premium flow'], ['NET CAPITAL FLOW (ATM ± 5)', 'Net classed premium flow'],
    ['CR NET', '+₹1.25 Cr net'], ['PE WRITING FLOW', 'PE short-buildup premium (consistent with put writing)'], ['CE WRITING FLOW', 'CE short-buildup premium (consistent with call writing)'],
    ['INST. BIAS', 'Flow bias'], ['DEFENSE WALLS & STRADDLE', 'Largest OI & straddle'], ['RANGE: x PTS', 'RANGE: 300 PTS'], ['PUT SUPPORT FLOOR', 'Largest put OI'],
    ['CALL RESISTANCE', 'Largest call OI'], ['ATM STRADDLE (decay %)', '₹215.4 (3.2%)']],
};

describe('field checklist: every field of the original Insight UI has a place on the native page', () => {
  for (const [screen, rows] of Object.entries(CHECKLIST)) {
    it(`${screen}: ${rows.length} fields`, () => {
      const t = SCREENS[screen]();
      const missing = rows.filter(([, native]) => !t.includes(native)).map(([orig, native]) => `${orig} -> "${native}"`);
      expect(missing).toEqual([]);
    });
  }

  it('no original honesty-breaking wording survives', () => {
    const all = Object.keys(CHECKLIST).map(k => SCREENS[k]()).join(' ');
    for (const bad of [/CERTAINTY:/, /\bAI TOP PICK/i, /INSTITUTIONAL CONVICTION/i, /CONVICTION \/ 100/i, /High Conviction/, /mybullandbear/i, /Pause Bot/, /Square Off/]) {
      expect(all).not.toMatch(bad);
    }
  });
});

// T-392: the same fields in the v2 layout ("context first, then questions"). Every screen of the checklist above has a
// LOCATION: the question it now lives in, and the drawer or Reference fold when it is not on the question itself. The v2
// page is rendered at that location with the same SIMULATED payloads; a regrouping can never silently drop a field.
// Self-fetching panels (drawers, Q4 confluence, the paper bot) are rendered by the page through injectable renderers,
// bound to the same fixture views the T-387 screens use (market-insight-v2-fixtures.jsx).
export const LOCATIONS = {
  shell: { q: 'all', where: 'every question: panels and drawers labelled "from <old tab>"' },
  header: { q: 'q1', where: 'strip (on every question)' },
  ticker: { q: 'q5', where: 'Q5 How is the index moving? · All indices card (T-895: one row per index, the range in its tooltip)' },
  atm: { q: 'ref', drawer: 'matrix', where: 'Rules · Reference (T-895, was Q4) · Full ATM ±2 signals matrix drawer' },
  confluence: { q: 'ref', drawer: 'confluence', where: 'Rules · Reference (T-895, was Q4) · Option confluence drawer (T-608)' },
  indexChart: { q: 'q5', drawer: 'indexChart', where: 'Q5 How is the index moving? · Index chart drawer' },
  optionChart: { q: 'q3', drawer: 'optionChart', where: 'Q3 Is this option liquid? · 5-minute option chart drawer' },
  radar: { q: 'ref', where: 'Reference · Radar score breakdown (collapsed)' },
  tracker: { q: 'ref', where: 'Reference · Smart trade bot (collapsed)' },
  oi: { q: 'q1', drawer: 'oi', where: 'Q1 Where is open interest concentrated? · OI timeline and strike OI drawer' },
  lab: { q: 'q2', drawer: 'lab', where: 'Q2 Who is building positions? · Strike build-up lab drawer' },
  pvo: { q: 'q3', drawer: 'pvo', where: 'Q3 Is this option liquid? · Price vs OI drawer' },
  smartOi: { q: 'q2', drawer: 'smartOi', where: 'Q2 Who is building positions? · Smart OI trends drawer' },
  chain: { q: 'q3', drawer: 'chain', where: 'Q3 Is this option liquid? · Full option chain drawer (T-608)' },
  smartMoney: { q: 'ref', where: 'Rules · Reference · OI-change premium flow fold (T-895: UNSOURCED flow index, out of the main tabs)' },
};

const actions = new Proxy({}, { get: () => noop });
// T-895: provenance ("from <old tab>") and secondary values (a range, a window) moved into tooltips, so a field counts as
// reachable when it is in the visible text or in a title attribute of its location.
const titles = html => [...html.matchAll(/title="([^"]*)"/g)].map(m => m[1].replace(/&amp;/g, '&').replace(/&quot;/g, '"').replace(/&#x27;/g, "'").replace(/&lt;/g, '<').replace(/&gt;/g, '>')).join(' | ');
export function renderV2({ q, drawer = null, ui = {} }) {
  const html = renderToStaticMarkup(<MarketInsightV2View symbol="NIFTY" symbols={['NIFTY', 'BANKNIFTY']} pair="NIFTY_BANKNIFTY" q={q} strike={null} drawer={drawer}
    ui={{ bandWhy: '', aWhy: false, term: '', tour: 0, learn: false, ...ui }} now={F.NOW} actions={actions} renderers={FIXTURE_RENDERERS}
    data={V2_DATA} staleAfter={F.CONTEXT_CONFIG.stale_after_seconds} />);
  return `${text(html)} | ${titles(html)}`;
}
const ALL_Q = ['q1', 'q2', 'q3', 'q5', 'ref'];

describe('field checklist, v2 layout: every field is reachable at its new location', () => {
  it('every checklist screen has a location (none dropped) and the count is unchanged', () => {
    expect(Object.keys(LOCATIONS).sort()).toEqual(Object.keys(CHECKLIST).sort());
    const total = Object.values(CHECKLIST).reduce((n, rows) => n + rows.length, 0);
    expect(total).toBeGreaterThanOrEqual(290);
  });

  for (const [screen, rows] of Object.entries(CHECKLIST)) {
    const loc = LOCATIONS[screen];
    it(`${screen} -> ${loc.where}: ${rows.length} fields`, () => {
    // T-640 keeps the complete matrix on the standalone chain screen; its v2 drawer uses the selectable compact view.
    const t = screen === 'chain' ? SCREENS.chain() : loc.q === 'all' ? ALL_Q.map(q => renderV2({ q })).join(' ') : renderV2(loc);
      const native = screen === 'shell' ? rows.map(([orig, label]) => [orig, `from ${label}`]) : rows;
      const missing = native.filter(([, label]) => !t.includes(label)).map(([orig, label]) => `${orig} -> "${label}"`);
      expect(missing).toEqual([]);
    });
  }

  it('the v2 page carries no honesty-breaking wording either', () => {
    const all = ALL_Q.map(q => renderV2({ q })).join(' ');
    for (const bad of [/CERTAINTY:/, /\bAI TOP PICK/i, /INSTITUTIONAL CONVICTION/i, /CONVICTION \/ 100/i, /High Conviction/, /Pause Bot/, /Square Off/, /all quoted/i, /lean bullish/i]) {
      expect(all).not.toMatch(bad);
    }
  });
});
