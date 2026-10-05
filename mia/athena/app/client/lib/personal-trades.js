// Personal trades (user, 5 Oct 2026): the user's own Kite positions and closed trades, tracked by the Trade Tracker.
// Read-only towards the broker: the browser only talks to MIA services through the same-origin proxy, never to Kite,
// and nothing here places, modifies or cancels an order. Unknown values render as "—", never 0.
import { athenaBaseUrl, trackerBaseUrl } from './backend-transport';

export const PERSONAL_LABEL = 'Personal trade';
export const LEVELS_LABEL = 'MIA rule levels — decision support, not advice';
export const DASH = '—';

export const isNum = v => v !== null && v !== undefined && v !== '' && Number.isFinite(Number(v));
const num = v => (isNum(v) ? Number(v) : null);

const IN = (v, digits = 2) => Number(v).toLocaleString('en-IN', { minimumFractionDigits: digits, maximumFractionDigits: digits });
const sign = v => (v > 0 ? '+' : v < 0 ? '−' : '');

export function fmtPrice(v) { return isNum(v) ? IN(v) : DASH; }
export function fmtRupees(v, { signed = true } = {}) {
  if (!isNum(v)) return DASH;
  const n = Number(v);
  return `${signed ? sign(n) : n < 0 ? '−' : ''}₹${IN(Math.abs(n))}`;
}
export function fmtPct(v) { return isNum(v) ? `${sign(Number(v))}${IN(Math.abs(Number(v)))}%` : DASH; }
export function fmtR(v) { return isNum(v) ? `${sign(Number(v))}${IN(Math.abs(Number(v)))}R` : DASH; }
export function fmtInt(v) { return isNum(v) ? Number(v).toLocaleString('en-IN') : DASH; }
export function toneOf(v) { return !isNum(v) ? undefined : Number(v) > 0 ? 'up' : Number(v) < 0 ? 'down' : undefined; }

const IST = { timeZone: 'Asia/Kolkata' };
export function fmtTime(v) {
  if (!v) return DASH;
  const d = new Date(v);
  return Number.isNaN(d.getTime()) ? DASH : d.toLocaleTimeString('en-IN', { ...IST, hour: '2-digit', minute: '2-digit', hour12: false });
}
export function fmtDateTime(v) {
  if (!v) return DASH;
  const d = new Date(v);
  if (Number.isNaN(d.getTime())) return DASH;
  return `${d.toLocaleDateString('en-IN', { ...IST, day: '2-digit', month: 'short' })} ${fmtTime(v)}`;
}
export function fmtHold(minutes) {
  if (!isNum(minutes)) return DASH;
  const m = Math.max(0, Math.round(Number(minutes)));
  if (m < 60) return `${m}m`;
  const days = Math.floor(m / 1440), h = Math.floor((m % 1440) / 60), r = m % 60;
  return days ? `${days}d ${h}h` : `${h}h ${String(r).padStart(2, '0')}m`;
}

// IST calendar date (YYYY-MM-DD) `daysBack` days before `now`.
export function istDate(now = Date.now(), daysBack = 0) {
  return new Date(Number(now) + 5.5 * 3600 * 1000 - daysBack * 86400 * 1000).toISOString().slice(0, 10);
}
export function defaultRange(now = Date.now()) { return { from: istDate(now, 30), to: istDate(now, 0) }; }

// Zerodha Kite names (user, 5 Oct 2026): show contracts the way Kite does and copy the exact Kite tradingsymbol.
// Same rules as market_contracts/kite_names.py::kite_display_name (Python); tests/personal-trades.test.js checks the
// same cases as orchestrator/tests/test_kite_names.py. Weekly: NIFTY26O0622400CE -> "NIFTY 6th w OCT 22400 CE";
// monthly: NIFTY26OCT22400CE -> "NIFTY OCT 22400 CE"; future: NIFTY26OCTFUT -> "NIFTY OCT FUT"; equity unchanged.
const KITE_MONTHS = ['JAN', 'FEB', 'MAR', 'APR', 'MAY', 'JUN', 'JUL', 'AUG', 'SEP', 'OCT', 'NOV', 'DEC'];
const KITE_WEEKLY_CODES = { O: 10, N: 11, D: 12 };
const KITE_WEEKLY = String.raw`(\d{2})([1-9OND])(\d{2})(\d+(?:\.\d+)?)(CE|PE)$`;
const KITE_MONTHLY = String.raw`(\d{2})([A-Z]{3})(\d+(?:\.\d+)?)(CE|PE)$`;
const KITE_FUTURE = String.raw`(\d{2})([A-Z]{3})FUT$`;

export function ordinal(day) {
  const d = Number(day);
  const suffix = d % 100 >= 11 && d % 100 <= 13 ? 'th' : ({ 1: 'st', 2: 'nd', 3: 'rd' }[d % 10] || 'th');
  return `${d}${suffix}`;
}

export function formatStrike(strike) {
  const v = Number(strike);
  return Number.isInteger(v) ? String(v) : v.toFixed(2).replace(/0+$/, '').replace(/\.$/, '');
}

const isoParts = expiry => {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(expiry || ''));
  return m ? { month: Number(m[2]), day: Number(m[3]) } : null;
};

// "2026-10-06" -> "6th Oct"; anything else -> null.
export function kiteExpiryLabel(expiry) {
  const p = isoParts(expiry);
  if (!p || p.month < 1 || p.month > 12) return null;
  return `${ordinal(p.day)} ${KITE_MONTHS[p.month - 1][0]}${KITE_MONTHS[p.month - 1].slice(1).toLowerCase()}`;
}

export function parseTradingsymbol(tradingsymbol, underlying) {
  const symbol = String(tradingsymbol || '').trim().toUpperCase().split(':').pop();
  const root = String(underlying || '').trim().toUpperCase();
  const tails = root && symbol.startsWith(root) ? [[root, symbol.slice(root.length)]] : [];
  for (const pattern of [KITE_WEEKLY, KITE_MONTHLY, KITE_FUTURE]) {
    const m = new RegExp(String.raw`^([A-Z0-9&\-]+?)` + pattern).exec(symbol);
    if (m) tails.push([m[1], symbol.slice(m[1].length)]);
  }
  for (const [name, tail] of tails) {
    let m = new RegExp(`^${KITE_WEEKLY}`).exec(tail);
    if (m) {
      return { style: 'WEEKLY', underlying: name, month: KITE_WEEKLY_CODES[m[2]] || Number(m[2]), day: Number(m[3]),
        strike: Number(m[4]), option_type: m[5] };
    }
    m = new RegExp(`^${KITE_MONTHLY}`).exec(tail);
    if (m && KITE_MONTHS.includes(m[2])) {
      return { style: 'MONTHLY', underlying: name, month: KITE_MONTHS.indexOf(m[2]) + 1, day: null, strike: Number(m[3]),
        option_type: m[4] };
    }
    m = new RegExp(`^${KITE_FUTURE}`).exec(tail);
    if (m && KITE_MONTHS.includes(m[2])) {
      return { style: 'FUTURE', underlying: name, month: KITE_MONTHS.indexOf(m[2]) + 1, day: null, strike: null,
        option_type: 'FUT' };
    }
  }
  return null;
}

export function kiteDisplayName({ underlying, expiry, strike, option_type: optionType, tradingsymbol, monthly } = {}) {
  const parsed = tradingsymbol ? parseTradingsymbol(tradingsymbol, underlying) : null;
  const kind = String(optionType || parsed?.option_type || '').toUpperCase();
  const name = String(underlying || parsed?.underlying || tradingsymbol || '').trim().toUpperCase();
  if (!['CE', 'PE', 'FUT'].includes(kind)) return String(underlying || tradingsymbol || '').trim();
  const when = isoParts(expiry);
  const monthNo = when ? when.month : parsed?.month;
  const month = monthNo ? KITE_MONTHS[monthNo - 1] : null;
  if (kind === 'FUT') return [name, month, 'FUT'].filter(Boolean).join(' ');
  const day = when ? when.day : parsed?.day;
  const isMonthly = parsed && ['WEEKLY', 'MONTHLY'].includes(parsed.style) ? parsed.style === 'MONTHLY'
    : monthly != null ? Boolean(monthly) : false;
  const strikeValue = isNum(strike) ? strike : parsed?.strike;
  const parts = [name];
  if (month) parts.push(isMonthly || !day ? month : `${ordinal(day)} w ${month}`);
  if (isNum(strikeValue)) parts.push(formatStrike(strikeValue));
  parts.push(kind);
  return parts.join(' ');
}

// The name to show for a position or closed trade: Athena's display_name, else built here with the same rules.
export function displayNameOf(p = {}) {
  if (p.display_name) return p.display_name;
  const kind = String(p.kind || '').toUpperCase();
  const optionType = p.option_type || (kind === 'FUTURE' ? 'FUT' : null);
  return kiteDisplayName({ ...p, option_type: optionType }) || p.tradingsymbol || DASH;
}

// "BUY CE · bullish" etc. Option buyers of CE are bullish, of PE bearish; a seller is the reverse.
export function directionOf(p = {}) {
  const qty = num(p.quantity);
  const side = qty == null ? null : qty < 0 ? 'SELL' : 'BUY';
  const type = String(p.option_type || '').toUpperCase();
  if (type !== 'CE' && type !== 'PE') return { side, type: null, bias: null };
  const bullish = (type === 'CE') === (side !== 'SELL');
  return { side, type, bias: bullish ? 'bullish' : 'bearish' };
}

export function contractParts(p = {}) {
  const dir = directionOf(p);
  const head = [dir.side, dir.type].filter(Boolean).join(' ') || (p.kind ? String(p.kind) : null);
  const strike = isNum(p.strike) ? `${p.underlying ? `${p.underlying} ` : ''}${fmtInt(p.strike)}` : p.underlying || null;
  const lots = isNum(p.lots) && isNum(p.lot_size) ? `${fmtInt(p.lots)} lot${Number(p.lots) === 1 ? '' : 's'} × ${fmtInt(p.lot_size)}`
    : isNum(p.quantity) ? `qty ${fmtInt(Math.abs(Number(p.quantity)))}` : null;
  return { head: head || DASH, bias: dir.bias, strike, expiry: kiteExpiryLabel(p.expiry) || p.expiry || null, lots };
}

export function statusTone(status) {
  const s = String(status || '').toUpperCase();
  if (!s) return undefined;
  if (s.includes('STOP HIT') || s.includes('STOP_HIT') || s.includes('INVALID')) return 'bad';
  if (s.includes('NEAR') || s.includes('TRAIL')) return 'warn';
  if (/T\d/.test(s) || s.includes('TARGET')) return 'good';
  return undefined;
}

// Distance of a level from LTP, as points and % of LTP (level − LTP).
export function distance(level, ltp) {
  if (!isNum(level) || !isNum(ltp) || Number(ltp) === 0) return null;
  const pts = Number(level) - Number(ltp);
  return { pts, pct: (pts / Number(ltp)) * 100 };
}

// Ordered rule levels for display: stop, trailing stop, targets.
export function levelRows(p = {}) {
  const lv = p.levels || {};
  const rows = [{ key: 'stop', label: 'Stop', value: num(lv.stop) }];
  if (lv.trailing_stop !== undefined) rows.push({ key: 'trail', label: 'Trailing stop', value: num(lv.trailing_stop) });
  (Array.isArray(lv.targets) ? lv.targets : []).forEach((t, i) => rows.push({ key: `t${i + 1}`, label: `T${i + 1}`, value: num(t) }));
  return rows.map(r => ({ ...r, distance: distance(r.value, p.ltp) }));
}

// Progress bar stop → entry → targets with LTP's position. Returns null when stop or entry is unknown.
export function ladder(p = {}) {
  const stop = num(p.levels?.stop), entry = num(p.avg_price), ltp = num(p.ltp);
  if (stop == null || entry == null) return null;
  const targets = (Array.isArray(p.levels?.targets) ? p.levels.targets : []).map(num).filter(v => v != null);
  const marks = [{ key: 'stop', label: 'SL', value: stop }, { key: 'entry', label: 'Entry', value: entry },
    ...targets.map((v, i) => ({ key: `t${i + 1}`, label: `T${i + 1}`, value: v }))];
  const values = marks.map(m => m.value).concat(ltp == null ? [] : [ltp]);
  let lo = Math.min(...values), hi = Math.max(...values);
  if (hi === lo) { lo -= 1; hi += 1; }
  // A short (stop above entry) reads right-to-left so the bar always runs stop → targets.
  const inverted = stop > entry;
  const pct = v => { const x = ((v - lo) / (hi - lo)) * 100; return inverted ? 100 - x : x; };
  return { marks: marks.map(m => ({ ...m, pct: pct(m.value) })), ltpPct: ltp == null ? null : pct(ltp), inverted };
}

export function sortedEvents(events) {
  return (Array.isArray(events) ? events : []).slice().sort((a, b) => {
    const ta = Date.parse(a?.at) || 0, tb = Date.parse(b?.at) || 0;
    return tb - ta;
  });
}

// Totals for the closed-trades table; computed client-side from items so every number traces to rows shown.
export function computeTotals(items) {
  const rows = Array.isArray(items) ? items : [];
  const pnl = rows.filter(t => isNum(t.net_pnl));
  const rs = rows.filter(t => isNum(t.r_multiple));
  const wins = pnl.filter(t => Number(t.net_pnl) > 0).length;
  const worst = pnl.reduce((w, t) => (w == null || Number(t.net_pnl) < Number(w.net_pnl) ? t : w), null);
  return {
    count: rows.length,
    priced: pnl.length,
    winRate: pnl.length ? (wins / pnl.length) * 100 : null,
    net: pnl.length ? pnl.reduce((s, t) => s + Number(t.net_pnl), 0) : null,
    avgR: rs.length ? rs.reduce((s, t) => s + Number(t.r_multiple), 0) / rs.length : null,
    worst: worst ? { id: worst.id, tradingsymbol: worst.tradingsymbol, net_pnl: Number(worst.net_pnl) } : null,
  };
}

// ── Fetchers ─────────────────────────────────────────────────────────────────────────────────────────────
export function problem(data, status, service) {
  const d = data?.detail;
  if (typeof d === 'string' && d) return d;
  if (Array.isArray(d)) return d.map(x => x?.msg || String(x)).join('; ');
  return `${service} request failed (${status || 'unreachable'})`;
}

async function call(fetcher, url, init, service) {
  let res;
  try { res = await (fetcher || globalThis.fetch)(url, { cache: 'no-store', ...init }); }
  catch { throw new Error(`${service} unreachable`); }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) { const e = new Error(problem(data, res.status, service)); e.status = res.status; throw e; }
  return data || {};
}

export async function getPersonalPositions(fetcher) {
  const data = await call(fetcher, `${trackerBaseUrl()}/api/tracker/personal/positions`, undefined, 'Trade Tracker');
  return { as_of: data.as_of || null, items: Array.isArray(data.items) ? data.items : [] };
}

export async function getPersonalTrades({ from, to } = {}, fetcher) {
  const q = new URLSearchParams();
  if (from) q.set('from', from);
  if (to) q.set('to', to);
  const data = await call(fetcher, `${trackerBaseUrl()}/api/tracker/personal/trades${q.toString() ? `?${q}` : ''}`, undefined, 'Trade Tracker');
  return { items: Array.isArray(data.items) ? data.items : [], totals: data.totals || null };
}

export async function syncPersonal(fetcher) {
  return call(fetcher, `${trackerBaseUrl()}/api/tracker/personal/sync`, { method: 'POST' }, 'Trade Tracker');
}

export async function importTradebook(file, fetcher) {
  if (!file) throw new Error('Choose the Console tradebook CSV first');
  const body = new FormData();
  body.append('file', file, file.name || 'tradebook.csv');
  // No Content-Type header: the browser sets the multipart boundary.
  return call(fetcher, `${athenaBaseUrl()}/broker/kite/tradebook/import`, { method: 'POST', body }, 'Athena');
}

// What to do now (user, 5 Oct 2026: "stoploss and targets — or tell directly to exit"). Decision support from the
// position's own rule levels, LTP and the per-trade rupee limit the Tracker reports (risk.yaml); nothing here is
// configured in the browser and nothing places an order. Returns null when the levels or LTP are unknown.
//   EXIT    — LTP at/through the stop or trailing stop, at/through the last target, or the open loss already
//             exceeds the per-trade limit.
//   BOOK    — T1 or later reached: book part and keep the trailing stop.
//   TIGHTEN — the rule stop risks more than the per-trade limit: the stop that keeps the loss inside the limit.
//   HOLD    — inside the plan.
export function positionAdvice(p = {}) {
  const lv = p.levels || {};
  const ltp = num(p.ltp), entry = num(p.avg_price), stop = num(lv.stop), trail = num(lv.trailing_stop);
  if (ltp == null || stop == null || entry == null) return null;
  const qty = num(p.quantity);
  const short = (qty != null && qty < 0) || stop > entry;
  const s = short ? -1 : 1;
  const targets = (Array.isArray(lv.targets) ? lv.targets : []).map(num).filter(v => v != null);
  const risk = p.risk || {};
  const limit = num(risk.per_trade_limit);
  const units = qty == null ? null : Math.abs(qty);
  const activeStop = trail != null && s * (trail - stop) > 0 ? trail : stop;
  if (s * (ltp - activeStop) <= 0) {
    return { action: 'EXIT', tone: 'bad', headline: `Exit — LTP ${fmtPrice(ltp)} is at or through the ${activeStop === trail ? 'trailing stop' : 'stop'} ${fmtPrice(activeStop)}`,
      stop: activeStop };
  }
  if (limit != null && units) {
    const openLoss = s * (entry - ltp) * units;
    if (openLoss >= limit) {
      return { action: 'EXIT', tone: 'bad', stop: activeStop,
        headline: `Exit — open loss ${fmtRupees(-openLoss)} is beyond the per-trade limit ${fmtRupees(limit, { signed: false })}` };
    }
  }
  const reached = targets.filter(t => s * (ltp - t) >= 0).length;
  if (targets.length && reached === targets.length) {
    return { action: 'EXIT', tone: 'good', stop: activeStop,
      headline: `Book the rest — every target reached (T${targets.length} ${fmtPrice(targets[targets.length - 1])})` };
  }
  if (reached > 0) {
    const keep = trail != null ? trail : entry;
    return { action: 'BOOK', tone: 'good', stop: keep,
      headline: `Book part at T${reached}; keep the rest with stop ${fmtPrice(keep)}${trail == null ? ' (entry)' : ' (trailing)'} · next T${reached + 1} ${fmtPrice(targets[reached])}` };
  }
  if (limit != null && units && risk.within_limit === false) {
    const limitStop = entry - s * (limit / units);
    if (s * (limitStop - activeStop) > 0) {
      return { action: 'TIGHTEN', tone: 'warn', stop: limitStop,
        headline: `Hold with a tighter stop ${fmtPrice(limitStop)} — the rule stop ${fmtPrice(activeStop)} risks ${fmtRupees(risk.rupees_to_stop, { signed: false })}, above the ${fmtRupees(limit, { signed: false })} limit`
          + (targets.length ? ` · T1 ${fmtPrice(targets[0])}` : '') };
    }
  }
  return { action: 'HOLD', tone: undefined, stop: activeStop,
    headline: `Hold — stop ${fmtPrice(activeStop)}${targets.length ? ` · T1 ${fmtPrice(targets[0])}` : ''}` };
}
