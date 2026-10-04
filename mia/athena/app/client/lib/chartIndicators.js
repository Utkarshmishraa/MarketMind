// Shared chart overlays (T-174). The set matches Orchestrator's option charts (orchestrator/option_charts.py):
// EMA 7 / 9 / 20 / 50 / 100 and Supertrend (7, 3). Computed in the browser from the candles shown, so every
// chart uses identical definitions. Candles: [{ time, open, high, low, close }], oldest first.

export const OVERLAYS = [
  { id: 'ema7', label: 'EMA 7', kind: 'ema', period: 7, color: '#e879f9' },
  { id: 'ema9', label: 'EMA 9', kind: 'ema', period: 9, color: '#f472b6' },
  { id: 'ema20', label: 'EMA 20', kind: 'ema', period: 20, color: '#f39c12' },
  { id: 'ema50', label: 'EMA 50', kind: 'ema', period: 50, color: '#3498db' },
  { id: 'ema100', label: 'EMA 100', kind: 'ema', period: 100, color: '#a3e635' },
  { id: 'supertrend', label: 'Supertrend 7,3', kind: 'supertrend', period: 7, multiplier: 3, color: '#94a3b8' },
];

export const DEFAULT_ON = Object.fromEntries(OVERLAYS.map(o => [o.id, true]));

// Exponential moving average: smoothing 2/(n+1), seeded with the simple average of the first n closes.
export function ema(candles, period) {
  const out = [];
  if (!Array.isArray(candles) || candles.length < period) return out;
  const k = 2 / (period + 1);
  let value = candles.slice(0, period).reduce((s, c) => s + c.close, 0) / period;
  out.push({ time: candles[period - 1].time, value });
  for (let i = period; i < candles.length; i += 1) {
    value = candles[i].close * k + value * (1 - k);
    out.push({ time: candles[i].time, value });
  }
  return out;
}

// Supertrend with Wilder's ATR. Returns line points coloured by trend (green below price = up, red above = down).
export function supertrend(candles, period = 7, multiplier = 3) {
  const out = [];
  if (!Array.isArray(candles) || candles.length <= period) return out;
  const tr = candles.map((c, i) => (i === 0 ? c.high - c.low
    : Math.max(c.high - c.low, Math.abs(c.high - candles[i - 1].close), Math.abs(c.low - candles[i - 1].close))));
  let atr = tr.slice(1, period + 1).reduce((s, v) => s + v, 0) / period;
  let upper = 0;
  let lower = 0;
  let trendUp = true;
  for (let i = period; i < candles.length; i += 1) {
    if (i > period) atr = (atr * (period - 1) + tr[i]) / period;
    const c = candles[i];
    const mid = (c.high + c.low) / 2;
    const basicUpper = mid + multiplier * atr;
    const basicLower = mid - multiplier * atr;
    const prevClose = candles[i - 1].close;
    upper = i === period || basicUpper < upper || prevClose > upper ? basicUpper : upper;
    lower = i === period || basicLower > lower || prevClose < lower ? basicLower : lower;
    if (trendUp && c.close < lower) trendUp = false;
    else if (!trendUp && c.close > upper) trendUp = true;
    out.push({ time: c.time, value: trendUp ? lower : upper, color: trendUp ? '#22c55e' : '#ef4444' });
  }
  return out;
}

export function overlayData(overlay, candles) {
  return overlay.kind === 'ema' ? ema(candles, overlay.period) : supertrend(candles, overlay.period, overlay.multiplier);
}

// Axis labels in IST. lightweight-charts shows UTC on the time axis unless told otherwise (the crosshair was already IST).
const IST = 'Asia/Kolkata';
export function istTickFormatter(time, tickType) {
  const d = new Date(Number(time) * 1000);
  if (tickType === 0) return d.toLocaleString('en-IN', { timeZone: IST, year: 'numeric' });
  if (tickType === 1) return d.toLocaleString('en-IN', { timeZone: IST, month: 'short' });
  if (tickType === 2) return d.toLocaleString('en-IN', { timeZone: IST, day: 'numeric', month: 'short' });
  return d.toLocaleString('en-IN', { timeZone: IST, hour: '2-digit', minute: '2-digit', hour12: false });
}
