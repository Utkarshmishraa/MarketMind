"use strict";

// The Desk and Personal Trades use one freshness rule for the Tracker's `live` price-state word.
const LIVE_WORD_MAX_S = 5;
const num = v => typeof v === 'number' && Number.isFinite(v);

function trackerPriceWord(position, now = Date.now()) {
  const block = position?.price && typeof position.price === 'object' ? position.price : {};
  const word = String(position?.price_state || block.state || '');
  if (word !== 'live') return word;
  const answered = num(position?.price_answered_at) ? position.price_answered_at : Date.parse(position?.price_at || block.price_at || '');
  return Number.isFinite(answered) && Number.isFinite(now) && (now - answered) / 1000 <= LIVE_WORD_MAX_S ? 'live' : 'last trade';
}

module.exports = {LIVE_WORD_MAX_S, trackerPriceWord};
