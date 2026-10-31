import {timestampAge} from './ist-format';
// Indicator tally (D-008, 6 Oct 2026). Replaces the old "STRONG BUY ... STRONG SELL" rating:
// no additive points, no invented win-rate weights (a missing win rate is NEVER defaulted to 50),
// no confidence number. It only counts which rule-based factors point which way, and says so.
export const TALLY_EVIDENCE_NOTE = 'rule-based, unproven';

function signalAge(date, now) {
  if (typeof date === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(date)) {
    // A session date has no time or source clock. Compare calendar dates in India,
    // using UTC only as a day index (IST has no daylight-saving transitions).
    const signalDay = Date.parse(`${date}T00:00:00Z`);
    if (Number.isFinite(signalDay) && new Date(signalDay).toISOString().slice(0, 10) === date && Number.isFinite(now)) {
      const indiaDate = new Date(now + 330 * 60_000).toISOString().slice(0, 10);
      const days = (Date.parse(`${indiaDate}T00:00:00Z`) - signalDay) / 86_400_000;
      if (days >= 0) return {text: days === 0 ? 'last signal today' : `last signal ${days}d ago`};
    }
    return {text: 'last signal date unknown'};
  }
  const reading = timestampAge(date, now);
  const days = reading.seconds === null ? null : Math.floor(reading.seconds / 86400);
  return {text: reading.title ? 'last signal 0 s ago' : days === null ? 'last signal date unknown' : `last signal ${days}d ago`, title: reading.title};
}

export function computeIndicatorTally(data, holdingRow, now = Date.now()) {
  const { summary = {}, strategies = [] } = data || {};
  const rsi = summary.currentRsi;
  const macdH = summary.currentMacdHist;
  const st = summary.supertrend;
  const lc = summary.lastClose;
  const ema200 = summary.ema200;
  const ema50 = summary.ema50;

  const factors = [];
  const votes = { BUY: 0, SELL: 0, HOLD: 0 };

  for (const strat of strategies) {
    const sigs = strat.signals || [];
    const bt = strat.backtest || {};
    if (!sigs.length) { votes.HOLD++; continue; }
    const lastSig = sigs[sigs.length - 1];
    const reading = signalAge(lastSig.date, now);
    const age = reading.text;
    const stats = bt.winRate == null ? 'no backtest win rate' : `in-sample backtest win rate ${bt.winRate}% (unvalidated)`;
    if (lastSig.signal === 'BUY') {
      votes.BUY++;
      factors.push({ label: strat.name, dir: 'BUY', note: `${age} · ${stats}`, ...(reading.title ? {ageTitle: reading.title} : {}) });
    } else if (lastSig.signal === 'SELL') {
      votes.SELL++;
      factors.push({ label: strat.name, dir: 'SELL', note: `${age} · ${stats}`, ...(reading.title ? {ageTitle: reading.title} : {}) });
    } else {
      votes.HOLD++;
    }
  }

  if (rsi != null) {
    if (rsi < 35) { votes.BUY++; factors.push({ label: 'RSI', dir: 'BUY', note: `${rsi.toFixed(1)} — below 35` }); }
    else if (rsi > 65) { votes.SELL++; factors.push({ label: 'RSI', dir: 'SELL', note: `${rsi.toFixed(1)} — above 65` }); }
    else { votes.HOLD++; factors.push({ label: 'RSI', dir: 'NEUTRAL', note: `${rsi.toFixed(1)} — between 35 and 65` }); }
  }
  if (macdH != null) {
    if (macdH > 0) { votes.BUY++; factors.push({ label: 'MACD', dir: 'BUY', note: `histogram +${macdH.toFixed(2)} (positive)` }); }
    else { votes.SELL++; factors.push({ label: 'MACD', dir: 'SELL', note: `histogram ${macdH.toFixed(2)} (negative)` }); }
  }
  if (st === 'bullish') { votes.BUY++; factors.push({ label: 'Supertrend', dir: 'BUY', note: 'line below price' }); }
  else if (st === 'bearish') { votes.SELL++; factors.push({ label: 'Supertrend', dir: 'SELL', note: 'line above price' }); }
  if (ema200 && lc) {
    if (lc > ema200) { votes.BUY++; factors.push({ label: 'EMA 200', dir: 'BUY', note: `price ₹${lc.toFixed(2)} above EMA200 ₹${ema200.toFixed(2)}` }); }
    else { votes.SELL++; factors.push({ label: 'EMA 200', dir: 'SELL', note: `price ₹${lc.toFixed(2)} below EMA200 ₹${ema200.toFixed(2)}` }); }
  }
  if (ema50 && lc) {
    if (lc > ema50) { votes.BUY++; factors.push({ label: 'EMA 50', dir: 'BUY', note: `price above EMA50 ₹${ema50.toFixed(2)}` }); }
    else { votes.SELL++; factors.push({ label: 'EMA 50', dir: 'SELL', note: `price below EMA50 ₹${ema50.toFixed(2)}` }); }
  }

  const total = votes.BUY + votes.SELL + votes.HOLD;
  const label = total
    ? `Indicator tally: ${votes.BUY} of ${total} bullish, ${votes.SELL} bearish, ${votes.HOLD} neutral (${TALLY_EVIDENCE_NOTE})`
    : `Indicator tally: no indicators available (${TALLY_EVIDENCE_NOTE})`;

  let holdingPnl = null;
  if (holdingRow?.avgCost && lc) {
    const qty = holdingRow.qty || 0;
    const pct = ((lc - holdingRow.avgCost) / holdingRow.avgCost) * 100;
    const abs = (lc - holdingRow.avgCost) * qty;
    holdingPnl = { pct: pct.toFixed(2), abs: abs.toFixed(0), entry: holdingRow.avgCost, current: lc, qty };
  }

  return { rating: label, ratingColor: '#9ab5a7', ratingBg: 'rgba(154,181,167,0.10)', votes, total, factors, holdingPnl };
}
