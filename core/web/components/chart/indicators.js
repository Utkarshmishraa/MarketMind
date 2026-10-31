// T-398 (review must-fix 4/5): indicators computed in the browser on CLOSED candles only (T-361), with the same
// definitions as the server's chart_history_service.py / wilder_indicators.py (C-003): EMA SMA-seeded alpha 2/(n+1);
// Bollinger 20, 2 population sd; RSI / ATR / ADX Wilder 14; session VWAP on the typical price, reset per IST date.
// Arrays are aligned to the input candles; null = undefined (not drawn). Display only: nothing here is a signal.

// Supertrend parameters: core/config/indicators.yaml SUPERTREND (atr_period 7, multiplier 3.0), as the Orchestrator uses.
export const SUPERTREND = { period: 7, multiplier: 3 };

const IST_OFFSET = 5.5 * 3600;
const istDate = t => new Date((t + IST_OFFSET) * 1000).toISOString().slice(0, 10);

export function sma(values, n) {
  const out = values.map(() => null);
  let sum = 0;
  for (let i = 0; i < values.length; i += 1) {
    sum += values[i];
    if (i >= n) sum -= values[i - n];
    if (i >= n - 1) out[i] = sum / n;
  }
  return out;
}

export function ema(values, n) {
  const out = values.map(() => null);
  if (values.length < n) return out;
  const a = 2 / (n + 1);
  let cur = values.slice(0, n).reduce((s, v) => s + v, 0) / n;
  out[n - 1] = cur;
  for (let i = n; i < values.length; i += 1) { cur += a * (values[i] - cur); out[i] = cur; }
  return out;
}

export function bollinger(values, n = 20, k = 2) {
  const mid = values.map(() => null), up = mid.slice(), lo = mid.slice();
  for (let i = n - 1; i < values.length; i += 1) {
    const w = values.slice(i - n + 1, i + 1);
    const m = w.reduce((s, v) => s + v, 0) / n;
    const sd = Math.sqrt(w.reduce((s, v) => s + (v - m) ** 2, 0) / n);
    mid[i] = m; up[i] = m + k * sd; lo[i] = m - k * sd;
  }
  return { mid, up, lo };
}

/** Typical-price VWAP cumulated within each IST session date; null while the session volume is 0. */
export function sessionVwap(candles) {
  const out = [];
  let key = null, pv = 0, vol = 0;
  for (const c of candles) {
    const d = istDate(c.time);
    if (d !== key) { key = d; pv = 0; vol = 0; }
    const v = Number(c.volume) || 0;
    pv += ((c.high + c.low + c.close) / 3) * v;
    vol += v;
    out.push(vol > 0 ? pv / vol : null);
  }
  return out;
}

export function rsi(close, n = 14) {
  const out = close.map(() => null);
  if (close.length <= n) return out;
  const g = [], s = [];
  for (let i = 1; i < close.length; i += 1) { const d = close[i] - close[i - 1]; g.push(d > 0 ? d : 0); s.push(d < 0 ? -d : 0); }
  let ag = g.slice(0, n).reduce((a, b) => a + b, 0) / n, al = s.slice(0, n).reduce((a, b) => a + b, 0) / n;
  // T-2495: average loss 0 -> 100, a flat window included (the server's one flat-price rule, T-958; was null here)
  const val = () => (al === 0 ? 100 : 100 - 100 / (1 + ag / al));
  out[n] = val();
  for (let i = n + 1; i < close.length; i += 1) {
    ag = (ag * (n - 1) + g[i - 1]) / n; al = (al * (n - 1) + s[i - 1]) / n;
    out[i] = val();
  }
  return out;
}

function trueRange(h, l, c) {
  return c.map((_, i) => (i === 0 ? h[0] - l[0] : Math.max(h[i] - l[i], Math.abs(h[i] - c[i - 1]), Math.abs(l[i] - c[i - 1]))));
}

export function atr(h, l, c, n = 14) {
  const tr = trueRange(h, l, c);
  const out = tr.map(() => null);
  if (tr.length < n) return out;
  let cur = tr.slice(0, n).reduce((a, b) => a + b, 0) / n;
  out[n - 1] = cur;
  for (let i = n; i < tr.length; i += 1) { cur = (cur * (n - 1) + tr[i]) / n; out[i] = cur; }
  return out;
}

export function adx(h, l, c, n = 14) {
  const len = c.length;
  const out = c.map(() => null);
  if (len < 2 * n) return out;   // T-2495: first ADX at index 2n-1 (TA-Lib lookback), as the server
  const tr = [], pdm = [], mdm = [];
  for (let i = 1; i < len; i += 1) {
    const up = h[i] - h[i - 1], dn = l[i - 1] - l[i];
    pdm.push(up > dn && up > 0 ? up : 0); mdm.push(dn > up && dn > 0 ? dn : 0);
    tr.push(Math.max(h[i] - l[i], Math.abs(h[i] - c[i - 1]), Math.abs(l[i] - c[i - 1])));
  }
  let st = tr.slice(0, n).reduce((a, b) => a + b, 0), sp = pdm.slice(0, n).reduce((a, b) => a + b, 0), sm = mdm.slice(0, n).reduce((a, b) => a + b, 0);
  const dx = [];
  for (let k = n - 1; k < tr.length; k += 1) {
    if (k > n - 1) { st = st - st / n + tr[k]; sp = sp - sp / n + pdm[k]; sm = sm - sm / n + mdm[k]; }
    const pdi = st ? (100 * sp) / st : 0, mdi = st ? (100 * sm) / st : 0;
    dx.push([k + 1, pdi + mdi ? (100 * Math.abs(pdi - mdi)) / (pdi + mdi) : 0]);
  }
  let a = dx.slice(0, n).reduce((s, [, v]) => s + v, 0) / n;
  out[dx[n - 1][0]] = a;
  for (const [i, v] of dx.slice(n)) { a = (a * (n - 1) + v) / n; out[i] = a; }
  return out;
}

/**
 * Supertrend (ATR period n, multiplier m), the same definition as the Orchestrator's indicators.py supertrend_series
 * (C-003): Wilder ATR; basic bands hl2 +/- m x ATR seeded at the first ATR candle; the upper band only narrows while
 * the previous close stays at or under it, the lower band only rises while the previous close stays at or above it;
 * the direction flips when a close crosses the CURRENT final band (T-875: Seban / TradingView); values exposed from candle 2n.
 * Returns {value, dir} aligned to the candles (dir 1 = line under price, -1 = line over price, null = not drawn).
 */
export function supertrend(h, l, c, n = 7, m = 3) {
  const len = c.length;
  const value = c.map(() => null), dir = c.map(() => null);
  const first = n - 1, valid = n * 2;
  if (len <= valid) return { value, dir };
  const a = atr(h, l, c, n);
  if (a[first] === null) return { value, dir };
  const fu = new Array(len).fill(0), fl = new Array(len).fill(0), d = new Array(len).fill(0);
  const hl2 = i => (h[i] + l[i]) / 2;
  fu[first] = hl2(first) + m * a[first];
  fl[first] = hl2(first) - m * a[first];
  d[first] = c[first] >= fl[first] ? 1 : -1;
  for (let i = first + 1; i < len; i += 1) {
    if (a[i] === null) { d[i] = d[i - 1]; fu[i] = fu[i - 1]; fl[i] = fl[i - 1]; continue; }
    const bu = hl2(i) + m * a[i], bl = hl2(i) - m * a[i];
    fu[i] = c[i - 1] <= fu[i - 1] ? Math.min(bu, fu[i - 1]) : bu;
    fl[i] = c[i - 1] >= fl[i - 1] ? Math.max(bl, fl[i - 1]) : bl;
    // T-875: flip on the CURRENT final band (Seban / TradingView ta.supertrend), as the server does
    if (d[i - 1] === -1 && c[i] > fu[i]) d[i] = 1;
    else if (d[i - 1] === 1 && c[i] < fl[i]) d[i] = -1;
    else d[i] = d[i - 1];
    if (i >= valid) { value[i] = d[i] === 1 ? fl[i] : fu[i]; dir[i] = d[i]; }
  }
  return { value, dir };
}

/**
 * Every indicator for the CLOSED candles passed in (the caller drops the forming candle first).
 * `index`: an index series has no traded volume, so VWAP and the volume average are null (T-364 / D-002).
 * `intraday`: VWAP exists only on intraday candles (it resets each IST session).
 */
export function computeIndicators(closed, { index = false, intraday = true } = {}) {
  const c = (closed || []).map(x => x.close), h = (closed || []).map(x => x.high), l = (closed || []).map(x => x.low);
  const v = (closed || []).map(x => Number(x.volume) || 0);
  const bb = bollinger(c, 20, 2);
  const st = supertrend(h, l, c, SUPERTREND.period, SUPERTREND.multiplier);
  return {
    ema9: ema(c, 9), ema20: ema(c, 20), ema50: ema(c, 50), ema200: ema(c, 200),
    supertrend: st.value, supertrend_dir: st.dir,
    bb_mid: bb.mid, bb_upper: bb.up, bb_lower: bb.lo,
    rsi14: rsi(c, 14), atr14: atr(h, l, c, 14), adx14: adx(h, l, c, 14),
    vol_sma20: index ? null : sma(v, 20),
    vwap: index || !intraday ? null : sessionVwap(closed || []),
    count: c.length,
  };
}
