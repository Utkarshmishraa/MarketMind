// T-398 teaching layer, built for THIS page (review must-fix 7). Facts come from the repo's verified sources only:
// indicator definitions from Athena's chart_history_service.py / wilder_indicators.py (C-003), the freeze from
// config/session_schedule.yaml (NSE/CMTR/73362 section 6.5, RV-003), index volume from T-364 (D-002), legs from
// trade_tracker/fills_basis.py (FILLS_FIFO_V1). Session times are passed in from the schedule, never written here.
const NOT_SIGNAL = 'A line, not a signal.';

/** `t` = {freezeStart, freezeEnd, foClose} as "HH:MM" strings from the schedule era (or "?" when unknown). */
export function whyTexts(t = {}) {
  const fs = t.freezeStart || '?', fe = t.freezeEnd || '?', fo = t.foClose || '?';
  return {
    ema: `Exponential moving average of the closes: seeded with the simple average of the first n candles, then each close weighs 2/(n+1). Drawn on closed candles only. This page uses EMA 9/20/50/200 (your choice, 8 Oct). ${NOT_SIGNAL}`,
    supertrend: `Supertrend (ATR 7, multiplier 3, the same settings the Orchestrator uses): a band 3 average true ranges from the candle midpoint, (high + low) / 2. The band only tightens toward price and moves to the other side when a close crosses it. Green under price, red over price. Drawn on closed candles only. ${NOT_SIGNAL}`,
    vwap: `Volume-weighted average price: the typical price (high + low + close) / 3 weighted by traded volume, restarted every IST session, so it exists on intraday candles only. An index has no traded volume (Kite's index ticks carry none, T-364), so VWAP is UNAVAILABLE for NIFTY, Bank NIFTY and Fin NIFTY, also in an index option's underlying view. ${NOT_SIGNAL}`,
    bb: `Bollinger bands: the 20-candle simple average of the close, plus and minus 2 standard deviations (population) of those 20 closes. ${NOT_SIGNAL}`,
    volume: `Traded quantity per candle with its 20-candle average. Not shown for an index: an index has no trades (T-364). ${NOT_SIGNAL}`,
    rsi14: `Relative strength index (Wilder, 14): the average gain against the average loss over 14 closed candles, on a 0–100 scale. ${NOT_SIGNAL}`,
    atr14: `Average true range (Wilder, 14): the typical candle range in price points, counting gaps from the previous close. Spot-based ATR is stale during the closing auction (${fs}–${fe}). ${NOT_SIGNAL}`,
    adx14: `Average directional index (Wilder, 14): how strong a trend is, not which way, on a 0–100 scale. ${NOT_SIGNAL}`,
    forming: `The forming candle is the one Kite is still building: its high, low and close keep changing until its time ends. It is not drawn and no indicator uses it (closed candles only, T-361). The last price and its age are shown separately. ${NOT_SIGNAL}`,
    frozen: `From ${fs} stocks with derivatives (CM_CAS) go into the closing auction until ${fe}. The index is computed from their continuous prices, so it freezes too (NSE/CMTR/73362 section 6.5). Candles from ${fs} are marked frozen; the official close is known at ${fe}. Options keep trading to ${fo}. ${NOT_SIGNAL}`,
    average: `Open average: the weighted price of the lots still open, matched first in, first out from your Kite fills (FILLS_FIFO_V1). First entry: the price of the leg's first fill; it anchors the stop and targets, so adding size never moves them. A carried leg's price is derived from Kite's blended net average. ${NOT_SIGNAL}`,
    weekly: `Weekly candles are built in the browser from day candles (Monday to Friday, IST); Kite's weekly interval is not used. Indicators are drawn on 1D only. ${NOT_SIGNAL}`,
    levels: `Previous day high / low / close, the opening range (first 15 minutes), swing highs and lows, 20-day and 52-week high / low: price levels computed from Kite candles. ${NOT_SIGNAL}`,
  };
}
