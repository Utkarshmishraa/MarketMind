// @ts-nocheck
// The one-line help behind each "?" of the Charts page (owner 8 Nov 2026: explanation only behind ?, one short clear
// line, no codes). Facts from the repo's verified sources: the indicator rules of shared/contracts/indicators.py, the
// closing auction from config/session_schedule.yaml, index volume (Kite sends none). Session times come from the
// schedule, never written here.
const NOT_SIGNAL = 'A line, not a signal.';

/** `t` = {freezeStart, freezeEnd, foClose} as "HH:MM" strings from the schedule era (or "?" when unknown). */
export function whyTexts(t = {}) {
  const fs = t.freezeStart || '?', fe = t.freezeEnd || '?', fo = t.foClose || '?';
  const as = t.auctionStart || fs, ae = t.auctionEnd || fe;   // the stocks' closing auction (CM_CAS), the index's frozen spell
  return {
    ema: `Average of the closes that weighs recent candles more (9, 20, 50, 200 candles); indicators use closed candles only. ${NOT_SIGNAL}`,
    supertrend: `A band 3 average ranges (7 candles) from price that flips side when a close crosses it. ${NOT_SIGNAL}`,
    vwap: `Average price weighted by volume, restarted each session; an index has no trades (Kite's index ticks carry none), so none for an index. ${NOT_SIGNAL}`,
    bb: `20-candle average of the close, plus and minus 2 standard deviations. ${NOT_SIGNAL}`,
    volume: `Traded quantity per candle and its 20-candle average; an index has no trades. ${NOT_SIGNAL}`,
    rsi14: `Average gain against average loss over 14 closed candles, 0 to 100. ${NOT_SIGNAL}`,
    atr14: `The usual candle range in points over 14 candles; stale in the closing auction ${fs}–${fe}. ${NOT_SIGNAL}`,
    adx14: `How strong a trend is over 14 candles, not which way, 0 to 100. ${NOT_SIGNAL}`,
    forming: `The last candle moves with live ticks until it closes; lines use closed candles only. ${NOT_SIGNAL}`,
    // T-3993: a stock trades only in its closing auction ${as}–${ae} (no continuous trades, so no candle from ${as}); the index is
    // built from those continuous prices, so it keeps its last value from ${fs} (a flat candle) until its closing value is printed, a little before ${fe} (live 19 Nov 2026, NIFTY 1-minute: flat 15:15 to 15:27, the close printed in the 15:28 candle; NSE/CMTR/73362 sec. 6.5.2 and the era comment of config/session_schedule.yaml)
    frozen: `Stocks trade only in the closing auction ${as}–${ae}: no stock candle then. The index stays flat until its close prints. Options trade to ${fo}. ${NOT_SIGNAL}`,
    average: `Open average: the price of the lots still open, first in first out from your fills; first entry anchors stop and targets. ${NOT_SIGNAL}`,
    weekly: `Week candles are built from day candles, Monday to Friday; indicators show on day candles only. ${NOT_SIGNAL}`,
    levels: `Previous day, opening range, swings, 20-day and 52-week high and low, from the candles. ${NOT_SIGNAL}`,
  };
}

/**
 * T-4225 (live 19 Nov 2026: RELIANCE 15m has no 15:15 candle while NIFTY has one): the footer under the chart. A stock
 * trades only in the closing auction (CM_CAS, the schedule's own times), so it has NO candle from the auction's start;
 * the index keeps its last value and draws flat (hatched) candles. `inZone` = how many drawn candles fall in the zone: a
 * stock chart that has some keeps the plain footer. -> the line, from the zone's own times.
 */
export function freezeFooter(z, inZone = 0) {
  if (!z) return '';
  if (z.kind === 'cas' && !inZone) return z.endsAtNow ? `No stock candle from ${z.startText}: stocks trade only in the closing auction, until ${z.endText}`
    : `No stock candle ${z.startText}–${z.endText}: stocks trade only in the closing auction`;
  return z.endsAtNow ? `Frozen ${z.startText}–now: closing auction` : `Closing auction ${z.startText}–${z.endText}: hatched candles`;
}
