// T-387 SIMULATED fixtures in the shapes core's Insight data service (:8004) returns (insight_data/api.py, signals_api.py,
// atm_api.py, history_api.py, chain.py). Test data only: not market data, not a recommendation.
import {readFileSync} from 'node:fs';
import path from 'node:path';

// T-1652 / T-1208: the server schedule reader's day answers (core/market_schedule.py over core's real config; exchange
// calendar config, not market data), as the Orchestrator's config/context answer serves them (the generated fixture).
const SESSION_DAYS = JSON.parse(readFileSync(path.resolve(__dirname, 'fixtures/config-context.json'), 'utf8')).insight.session_days;
export const NOW = Date.parse('2026-10-07T10:05:00+05:30');
export const OPEN = { session_state: 'OPEN', is_market_open: true, current_time_ist: '10:05:00', provider: 'KITE' };
export const CLOSED = { session_state: 'CLOSED', is_market_open: false, current_time_ist: '18:00:00', provider: 'KITE' };
const AT = '2026-10-07T10:04:30+05:30';

export const INDICES = {
  source: 'KITE_LIVE', provider: 'KITE',
  indices: [
    { symbol: 'NIFTY', name: 'NIFTY 50', last: 25010.5, change: 60.25, percent_change: 0.24, open: 24960, high: 25040, low: 24940, previous_close: 24950.25 },
    { symbol: 'BANKNIFTY', name: 'NIFTY BANK', last: 56100, change: -120, percent_change: -0.21, high: 56300, low: 56000 },
    { symbol: 'FINNIFTY', name: 'NIFTY FIN SERVICE', last: 26500, change: 10, percent_change: 0.04, high: null, low: null },
    { symbol: 'MIDCPNIFTY', name: 'NIFTY MID SELECT', last: 13000, change: 5, percent_change: 0.04, high: 13010, low: 12990 },
  ],
  vix: { current: 11.2, change: -0.1, percent_change: -0.88 },
  breadth: { advances: 31, declines: 19, ratio: 1.63, constituents_quoted: 50 },
};

export const PROVIDER = { provider: 'KITE', is_configured: true, has_token: true, token_valid: true, last_error: null };

const comp = (strike, ce, pe, extra = {}) => ({ strike, ce_oi: ce, pe_oi: pe, ce_oi_chg: 150000, pe_oi_chg: -75000, ce_ltp: 120, pe_ltp: 95,
  is_atm: false, is_max_pain: false, is_support: false, is_resistance: false, net_bias: 'NEUTRAL', oi_difference: pe - ce, ...extra });

export const OI = {
  symbol: 'NIFTY', spot_price: 25010.5, atm_strike: 25000, pcr: 1.12, pcr_atm_5: 0.94, max_pain: 24950, expiry: '2026-10-13',
  walls: { support_strike: 24900, support_oi: 9500000, support_strength: 'CLEAR', support_margin_pct: 22.5, support_runner_up_strike: 24800,
    resistance_strike: 25200, resistance_oi: 8100000, resistance_strength: 'WEAK', resistance_margin_pct: 6.1, resistance_runner_up_strike: 25100,
    wall_range_pts: 300, caveat: 'There is no evidence that largest OI by strike is support or resistance.' },
  pressure: { call_writer_pressure_pct: 47.2, put_writer_pressure_pct: 52.8, dominant_side: 'BALANCED' },
  straddle: { atm_strike: 25000, combined_premium: 215.4, decay_pct: 3.2, status: 'STABLE' },
  timeline: [
    { time: '09:16', timestamp: '2026-10-07T09:16:00+05:30', spot: 24980, ce_oi: 61000000, pe_oi: 64000000, ce_oi_chg: 900000, pe_oi_chg: 400000, pcr: 1.05 },
    { time: '10:04', timestamp: '2026-10-07T10:04:00+05:30', spot: 25010.5, ce_oi: 62000000, pe_oi: 69440000, ce_oi_chg: 1900000, pe_oi_chg: 5800000, pcr: 1.12 },
  ],
  // T-895: ATM ±10 (21 strikes) so the OI ladder has the window it draws; the largest put OI stays 24900 (runner-up 24800)
  // and the largest call OI 25200 (runner-up 25100), as `walls` says
  strike_comparison: [comp(24500, 900000, 4100000, { ce_oi_chg: 20000, pe_oi_chg: 90000 }), comp(24550, 1000000, 3600000, { ce_oi_chg: -15000, pe_oi_chg: 60000 }), comp(24600, 1200000, 5200000, { ce_oi_chg: 30000, pe_oi_chg: 210000 }), comp(24650, 1300000, 3900000, { ce_oi_chg: 10000, pe_oi_chg: 120000 }),
    comp(24700, 1700000, 6400000, { ce_oi_chg: 45000, pe_oi_chg: 380000 }), comp(24750, 2100000, 5600000, { ce_oi_chg: -30000, pe_oi_chg: 260000 }), comp(24800, 3200000, 9000000, { ce_oi_chg: 60000, pe_oi_chg: 520000 }), comp(24850, 4100000, 7100000, { ce_oi_chg: 90000, pe_oi_chg: 310000 }),
    comp(24900, 6000000, 9500000), comp(24950, 7000000, 8000000, { is_max_pain: true }), comp(25000, 7900000, 8800000, { is_atm: true }),
    comp(25050, 7800000, 5000000), comp(25100, 8000000, 4200000, { ce_oi_chg: 410000, pe_oi_chg: -60000 }), comp(25150, 6900000, 3300000, { ce_oi_chg: 220000, pe_oi_chg: -20000 }), comp(25200, 8100000, 3000000),
    comp(25250, 5600000, 2200000, { ce_oi_chg: 300000, pe_oi_chg: 15000 }), comp(25300, 6200000, 1900000, { ce_oi_chg: 360000, pe_oi_chg: -40000 }), comp(25350, 4300000, 1300000, { ce_oi_chg: 180000, pe_oi_chg: 10000 }), comp(25400, 5100000, 1100000, { ce_oi_chg: 240000, pe_oi_chg: -25000 }),
    comp(25450, 3000000, 800000, { ce_oi_chg: 90000, pe_oi_chg: 5000 }), comp(25500, 3900000, 700000, { ce_oi_chg: 130000, pe_oi_chg: -10000 })],
  source: 'KITE_LIVE', provider: 'KITE', timestamp: AT, oi_change_status: 'READY',
};

const side = (o = {}) => ({ ltp: 120.5, pchange: 4.2, oi: 7900000, oi_formatted: '79.00 L', oi_chg: 150000, oi_chg_formatted: '+1.50 L',
  buildup: 'LONG_BUILDUP', buildup_badge: 'badge-bull', reading: 'Consistent with call buying', iv: 11.8, opt_above_ott: true, opt_distance: 3.25, ott_state: 'BULLISH', ...o });

export const ATM = {
  success: true, provider: 'KITE', computed: true, source: 'KITE_LIVE', status: 'OK', timestamp: AT,
  data: [{
    symbol: 'NIFTY', spot_price: 25010.5, atm_strike: 25000, lot_size: 75, provider: 'KITE', source: 'KITE_LIVE', status: 'OK', snapshot_last: AT, timestamp: AT,
    // T-898: the window of every ΔOI / build-up class here (insight_data/signals.py change_window_label)
    snapshot_first: '2026-10-07T09:15:30+05:30', window_start: '2026-10-07T09:15:30+05:30', change_window: 'since 09:15 today',
    change_basis: 'OI and price change since the first recorded snapshot of the same session day (same expiry); not vs the previous session',
    cutoffs: { rule_score_min: 65, short_buildup_score_min: 55, band_high_at_least: 85, band_medium_at_least: 70, status: 'UNCALIBRATED' },
    technical_indicators: { ott_state: 'BULLISH', ott_value: 24970.4, adx: 23.4, velocity: 'MODERATE', adx_status: 'OK', ott_status: 'OK' },
    atm_corridor_summary: { total_corridor_oi_formatted: '8.10 Cr', total_call_oi_chg_formatted: '+4.00 L', total_put_oi_chg_formatted: '+9.00 L',
      corridor_oi_diff_formatted: '+50.00 L', corridor_oi_chg_diff_formatted: '+5.00 L', corridor_pcr: 1.13, corridor_pcr_window: 'ATM+-2 strikes' },
    pcr_by_window: { 'ATM+-2': { oi: 1.13, volume: 0.98 }, 'ATM+-5': { oi: 0.94, volume: 1.01 }, ALL_RECORDED: { oi: 1.12, volume: 1.0 } },
    strikes_matrix: [
      { strike: 25000, step_tag: 'ATM', dist_from_spot: -10.5, call: side(), put: side({ buildup: null, reading: null, opt_above_ott: false, opt_distance: null }),
        oi_diff_formatted: '+9.00 L', oi_chg_diff_formatted: '-2.25 L', strike_pcr: 1.11, dominant_writer: 'BALANCED OI', dominant_writer_note: 'Strike PCR only',
        signal: { action: 'BUY_CE', tqs_score: 72, strike_score: 72, score_band: 'MEDIUM', conviction: 'MEDIUM', label: 'Rule match (unvalidated)', role: 'BUYER',
          action_label: 'pattern: call-side confluence 72 (UNCALIBRATED) · 25000 CE long build-up', pattern_label: 'pattern: call-side confluence 72 (UNCALIBRATED) · 25000 CE long build-up',
          reason: 'Strike score 72; Consistent with call buying; option above its OTT' } },
      { strike: 25050, step_tag: 'ATM+1', dist_from_spot: 39.5, call: side({ buildup: 'SHORT_BUILDUP' }), put: side({ buildup: 'SHORT_COVERING' }),
        oi_diff_formatted: '-28.00 L', oi_chg_diff_formatted: '+1.00 L', strike_pcr: 0.64, dominant_writer: 'CALL OI SHARE HIGHER',
        signal: { action: 'SELL_CE', tqs_score: 66, score_band: 'LOW', label: 'Rule match (unvalidated)', role: 'SELLER',
          action_label: 'pattern: call-side confluence 66 (UNCALIBRATED) · 25050 CE short build-up', pattern_label: 'pattern: call-side confluence 66 (UNCALIBRATED) · 25050 CE short build-up',
          reason: 'Strike score 34; call writing' } },
      { strike: 24950, step_tag: 'ATM-1', dist_from_spot: -60.5, call: side(), put: side(), oi_diff_formatted: '+1.00 L', oi_chg_diff_formatted: '0',
        strike_pcr: 1.14, dominant_writer: 'BALANCED OI', signal: { action: 'NEUTRAL', tqs_score: 55, score_band: 'NEUTRAL', label: 'No rule match', reason: 'No rule met (strike score 55)' } },
    ],
    best_buyer_trade: { strike: 25000, strike_label: '25000 CE', option_type: 'CE', oi_formatted: '79.00 L', oi_chg_formatted: '+1.50 L', option_ott_confirmed: true,
      rule_match: 'Option price above its OTT line (rule match, unvalidated; not a confirmation)', ltp: 120.5, pattern_label: 'pattern: call-side confluence 72 (UNCALIBRATED) · 25000 CE long build-up', tqs_score: 72 },
    best_seller_trade: { strike: 25050, strike_label: '25050 CE', option_type: 'CE', oi_formatted: '80.00 L', oi_chg_formatted: '+1.50 L', option_ott_confirmed: false,
      rule_match: 'rule match', ltp: 98.2, pattern_label: 'pattern: call-side confluence 66 (UNCALIBRATED) · 25050 CE short build-up', tqs_score: 66 },
    top_recommendation: { role: 'BUYER', strike: '25000 CE', label: 'Highest-scoring rule match (unvalidated; the score is uncalibrated, not a probability)' },
    bot_status: 'NOT_APPLICABLE: signals only, no trading bot in this build', excluded_strikes: [{ strike: 24900, reason: 'needs LTP' }],
  }, { symbol: 'BANKNIFTY', status: 'INSUFFICIENT_DATA', reason: 'needs >= 2 snapshots', strikes_matrix: [], technical_indicators: { ott_state: 'INSUFFICIENT_DATA' },
    atm_corridor_summary: {}, best_buyer_trade: null, best_seller_trade: null, top_recommendation: {} }],
};

export const DECISION = {
  success: true, symbol: 'NIFTY', spot_price: 25010.5, atm_strike: 25000, confluence_score: 62.5, direction: 'BULLISH', operational_state: 'WATCH',
  active_regime: 'SELLER_REGIME', agreement_index: 25, agreement_note: 'Agreement index 0-100 ... NOT a probability, certainty or confidence.',
  market_certainty_pct: 25, market_certainty_pct_is: 'alias of agreement_index (not a probability)',
  regime_title: 'Rule readings (UNCALIBRATED): mixed or low agreement', regime_description: 'Score (UNCALIBRATED) 62.5/100 from 9 of 12 components.',
  lot_size: 75, lot_size_source: 'Kite instrument list', top_recommendation: { mode: null, name: null, reason: 'Score (UNCALIBRATED) 62.5/100' },
  // T-898 (audit M25b): the iron condor and the buyer card were removed in the service; the keys stay empty
  seller_strategy: {}, seller_strategy_status: 'REMOVED (T-898): no strategy suggestion, target, stop or probability on this decision-support page; MarketMind never places, modifies or cancels an order',
  buyer_strategy: {}, buyer_strategy_status: 'REMOVED (T-898): no strategy suggestion, target, stop or probability on this decision-support page; MarketMind never places, modifies or cancels an order',
  cutoffs: { direction_bullish_at_least: 60, direction_bearish_at_most: 40, pcr_bullish_above: 1.2, pcr_bearish_below: 0.8, status: 'UNCALIBRATED' },
  change_window: 'since 09:15 today',
  factors: { positioning_score: 58, price_action_score: 66, wall_proximity_score: null, straddle_decay_score: 66 },
  factor_notes: { scores: '0-100, 50 neutral', weights_pct: { positioning: 35, price_action: 30, wall_proximity: 15, straddle_decay: 20 } },
  provider: 'KITE', source: 'KITE_LIVE', status: 'OK', snapshot_last: AT, timestamp: AT,
};

export const SMART_MONEY = {
  success: true, symbol: 'NIFTY', agreement_index: 40, conviction_score: 40, conviction_score_is: 'alias of agreement_index (not conviction)',
  agreement_note: 'Agreement index 0-100 = split measure', net_flow_cr: 1.25, pe_flow_cr: 2.1, ce_flow_cr: 0.85, bias: 'BULLISH',
  label: 'Bullish OI-change premium flow (ATM+-2, since 09:16)', bullish_flow_cr: 3.0, bearish_flow_cr: 1.75,
  by_class_cr: { LONG_BUILDUP: 0.9, SHORT_BUILDUP: 2.95 }, flow_definition: 'sum over ATM+-N contracts of |OI change| x LTP',
  max_pain: 24950, provider: 'KITE', source: 'KITE_LIVE', status: 'OK', snapshot_last: AT, timestamp: AT,
};

const leg = o => ({ lastPrice: 120.5, pChange: 4.2, openInterest: 7900000, changeinOpenInterest: 150000, totalTradedVolume: 3200000, impliedVolatility: 11.8, buildup: 'LONG_BUILDUP',
  bidprice: 120.4, askPrice: 120.6, ...o });   // bid/ask: best of Kite depth (options.py best, chain.py)
export const CHAIN = {
  symbol: 'NIFTY', spot_price: 25010.5, atm_strike: 25000, strike_step: 50, lot_size: 75, expiry: '2026-10-13', pcr: 1.12, pcr_atm_5: 0.94, max_pain: 24950,
  strikes: [24800, 24850, 24900, 24950, 25000, 25050, 25100, 25150, 25200].map(k => ({ strikePrice: k, CE: leg(), PE: leg({ buildup: k === 25050 ? null : 'SHORT_BUILDUP', lastPrice: 95 }) })),
  source: 'KITE_LIVE', provider: 'KITE', timestamp: AT, oi_change_status: 'READY',
};

export const CONFLUENCE = {
  success: true, symbol: 'NIFTY', spot_price: 25010.5, atm_strike: 25000, strike_step: 50, range: 2, expiry: '2026-10-13',
  strikes: [{ strike: 25000, step_tag: 'ATM', distance_pts: -10.5, moneyness_ce: 'ITM', moneyness_pe: 'OTM',
    ce: { oi: 7900000, oi_formatted: '79.00 L', oi_chg_formatted: '+1.50 L', ltp: 120.5, pchange: 4.2, volume_formatted: '32.00 L', iv: 11.8, buildup: 'LONG_BUILDUP', bias: 'BULLISH', interpretation: 'Consistent with call buying (OI +1.50 L, price +4.2%)', trend: { alphatrend: 'BULLISH', position: 'ABOVE' } },
    pe: { oi: 8800000, oi_formatted: '88.00 L', oi_chg_formatted: '-0.75 L', ltp: 95, pchange: -3.1, volume_formatted: '29.00 L', iv: 12.1, buildup: null, bias: 'NEUTRAL', interpretation: 'No clear build-up over the window', trend: {} },
    oi_diff_formatted: '+9.00 L', pcr: 1.11,
    indicators: { ind1: { name: 'AlphaTrend', state: 'ABOVE', detail: 'ABOVE 24980.0 (BULLISH)' }, ind2: { name: 'TrendDir', state: 'BULLISH', detail: '+0.31', strength: 0.31 },
      ind3: { name: 'MaxPainGravity', state: 'ABOVE', detail: '+50 vs MP 24950' }, ind4: { name: 'CorridorPosition', detail: '33%', per: 33.3 } },
    confluence: { score: 68.5, final_bias: 'BULLISH', bias_class: 'badge-bull', signal: 'Score (uncalibrated): BULLISH; 6 components for, 2 against, 1 neutral', interpretation: 'PCR OI: 1.11' } }],
  excluded_strikes: [], summary: { confluence_score: 62.5, overall_bias: 'BULLISH', overall_bias_class: 'badge-bull',
    indicator_1: { name: 'AlphaTrend', state: 'BULLISH', position: 'ABOVE', value: 24980 }, indicator_2: { name: 'TrendDir', state: 'BULLISH', strength: 0.31 },
    indicator_3: { name: 'MaxPainGravity', state: 'ABOVE' }, indicator_4: { name: 'CorridorPosition', per: 37 },
    strong_support: 24900, strong_resistance: 25200, corridor_pcr: 1.08, corridor_oi_chg_diff_formatted: '+5.00 L',
    ce_positioning: 'Consistent with call buying (Rs 1.20 Cr)', pe_positioning: 'Consistent with put writing (Rs 2.10 Cr)' },
  change_basis: 'OI and price change since the window start', oi_unit: 'units (quantity = contracts x lot size); not a contract count',
  provider: 'KITE', source: 'KITE_LIVE', status: 'OK', snapshot_last: AT, timestamp: AT,
};

export const SMART_OI = {
  symbol: 'NIFTY', trade_date: '2026-10-07', provider: 'KITE', source: 'KITE_LIVE', status: 'OK', snapshot_last: AT, timestamp: AT,
  current_spot: 25010.5, atm_strike: 25000, interval: 5, range_mode: 'ALL', expiries: ['2026-10-13'], available_dates: ['2026-10-07', '2026-10-06'],
  strike_bounds: { low: 24000, high: 26000, label: 'Strikes 24000 - 26000 (41)' }, volume_basis: 'option contracts traded in the candle (CE + PE)',
  change_basis: 'since first snapshot of the session',
  candles: [{ time: '09:15', open: 24980, high: 24995, low: 24970, close: 24990, volume: null, smart_oi: 0 },
    { time: '09:20', open: 24990, high: 25015, low: 24985, close: 25010.5, volume: 120000, smart_oi: 450000 }],
  oi_trend: [{ time: '09:15', call_oi_chg: 0, put_oi_chg: 0, pe_minus_ce: 0 }, { time: '09:20', call_oi_chg: 0.12, put_oi_chg: 0.165, pe_minus_ce: 0.05 }],
  pcr_trend: [{ time: '09:15', oi_pcr: 1.05, vol_pcr: 0.97 }, { time: '09:20', oi_pcr: 1.061, vol_pcr: 0.99 }],
};

const lab = (strike, type, o = {}) => ({ strike, option_type: type, is_atm: strike === 25000, ltp: 110, price_pchange: 6.5, oi: 7900000, oi_chg: 400000,
  oi_pchange: 5.33, volume: 2100000, buildup_type: 'LONG_BUILDUP', sentiment_label: 'Consistent with call buying', ...o });
export const LAB_STRIKES = {
  success: true, symbol: 'NIFTY', trade_date: '2026-10-07', provider: 'KITE', source: 'KITE_LIVE', status: 'OK', snapshot_last: AT, timestamp: AT,
  spot_price: 25010.5, atm_strike: 25000, time: '10:04', expiry: '2026-10-13', range: 5, skipped_contracts: 1,
  strikes: [lab(25000, 'CE'), lab(25000, 'PE', { buildup_type: 'SHORT_BUILDUP', price_pchange: -4, sentiment_label: 'Consistent with put writing' }),
    lab(25050, 'CE', { buildup_type: null, sentiment_label: null, price_pchange: 0.2, oi_pchange: 0.1 })],
  buildup_materiality: { mode: 'median_abs_change', min_price_change_pct: 1.5, min_oi_change_pct: 2.25, source: 'data-driven: median absolute session change' },
};
export const LAB_TIMELINE = { ...LAB_STRIKES, timeline: [{ time: '09:30', spot_price: 24990, atm_strike: 25000, strikes: LAB_STRIKES.strikes }] };

export const PVO = {
  success: true, symbol: 'NIFTY', trade_date: '2026-10-07', provider: 'KITE', source: 'KITE_LIVE', status: 'OK', snapshot_last: AT, timestamp: AT,
  strike: 25000, atm_strike: 25000, spot_price: 25010.5, interval: 1, expiry_dates: ['2026-10-13'], available_dates: ['2026-10-07'],
  available_strikes: [{ strike: 24950, is_atm: false }, { strike: 25000, is_atm: true }],
  series: [{ time: '09:16', ce_price: 110, pe_price: 100, ce_oi: 7500000, pe_oi: 8000000, ce_oi_chg: 0, pe_oi_chg: 0, straddle_price: 210, pcr: 1.067 },
    { time: '09:17', ce_price: 112, pe_price: 98, ce_oi: 7600000, pe_oi: 8300000, ce_oi_chg: 100000, pe_oi_chg: 300000, straddle_price: 210, pcr: 1.092 }],
  latest: { straddle_price: 210, pcr: 1.092 }, change_basis: 'OI change since first snapshot of the session',
};

export const ACTIVE = {
  success: true, symbol: 'NIFTY', spot_price: 25010.5, atm_strike: 25000, strike_step: 50, expiry: '2026-10-13', source: 'KITE_LIVE', provider: 'KITE', timestamp: AT,
  active_contracts: [{ strike: 25000, strike_tag: 'ATM', option_type: 'CE', ltp: 120.5, oi: 7900000, oi_chg: 150000, pChange: 4.2, buildup: 'LONG_BUILDUP', bid: 120.3, ask: 120.7, iv: 11.8 },
    { strike: 25050, strike_tag: 'ATM+1', option_type: 'CE', ltp: 98.2, oi: 8000000, oi_chg: 90000, pChange: 2, buildup: 'SHORT_BUILDUP', bid: 98, ask: 98.4, iv: 11.5 }],
};
export const CANDLES = { success: true, data: { symbol: 'NIFTY', strike: 25000, option_type: 'CE', tradingsymbol: 'NIFTY26O1325000CE', timeframe: '5m',
  candles: [{ time: '09:15', timestamp: '2026-10-07T09:15:00+05:30', open: 110, high: 118, low: 108, close: 116, volume: 50000, oi: 7800000 },
    { time: '09:20', timestamp: '2026-10-07T09:20:00+05:30', open: 116, high: 121, low: 115, close: 120.5, volume: 42000, oi: 7900000 }],
  indicators: {}, signals: [], current_state: {}, source: 'KITE_LIVE', provider: 'KITE' } };


// T-392 / T-1208: the Insight context (the `insight` block of GET /api/ideas/config-context), in its shape
// (tests/t925-shared-schedule.test.js compares it with the generated tests/fixtures/config-context.json). These are
// SIMULATED test values; e2e specs serve them with mockConfigContext (tests/e2e/support/config-context.ts).
export const CONTEXT_CONFIG = {
  stale_after_seconds: 180, stale_source: 'core/config/market_context.yaml stale_after_seconds (shared with the Orchestrator market-context card)',
  live_sources: ['KITE_LIVE'], near_wall_pct: 0.3, atm_strikes_each_side: 2,
  option_quality: { max_bid_ask_spread_percent: 2, min_option_volume: 100, min_option_oi: 500, source: 'core/config/risk.yaml option_quality (UNVALIDATED)' },
  session_days: SESSION_DAYS, holiday_source: 'core/config/session_days.json',
  schedule: { era: 'NSE-CAS-2026-09', index_frozen: ['15:15', '15:35'], fo_continuous: ['09:15', '15:40'], expiry_instant: '15:30', source: 'core/config/session_schedule.yaml' },
  problems: [],
};

// T-2828: GET /api/ideas/contract-facts (the instrument catalogue the Find a contract card reads, T-2562): SIMULATED lots
export const CONTRACT_FACTS = { symbols: { NIFTY: { state: 'FRESH', lot_size: 65 }, BANKNIFTY: { state: 'FRESH', lot_size: 30 } } };

export const q = data => ({ data, error: '', loading: false });
