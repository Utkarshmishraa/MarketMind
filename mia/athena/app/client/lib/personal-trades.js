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
  return { head: head || DASH, bias: dir.bias, strike, expiry: p.expiry || null, lots };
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
