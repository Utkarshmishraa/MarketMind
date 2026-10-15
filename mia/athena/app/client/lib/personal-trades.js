import {timestampAge} from './ist-format';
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
// T-400 wording (review should-fix 1): "R" alone is always 1R, the budget unit ("0.55 R"); a multiple of the trade's own
// risk is an "R-multiple" and is written as a bare signed number ("+0.06") beside that label.
export function fmtInR(v) { return isNum(v) ? `${Number(v) < 0 ? '−' : ''}${IN(Math.abs(Number(v)))} R` : DASH; }
export function fmtRMultiple(v) { return isNum(v) ? `${sign(Number(v))}${IN(Math.abs(Number(v)))}` : DASH; }
const fmtMin = v => (isNum(v) ? `${Math.round(Number(v))} min` : null);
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

// T-386: the exact Kite tradingsymbol to copy and parse. Values can arrive as "NFO:NIFTY26O1322550CE" (exchange-qualified,
// the Kite quote key), with surrounding or non-breaking spaces, zero-width characters or a BOM (CSV import, copy from a
// web page), or in full-width / lower case. Kite search finds none of those, and the parser below would not match them.
// Returns the plain symbol (A-Z, 0-9, & - _ .) or null when it is not one symbol (e.g. a display label with spaces).
// Never invents a symbol: inner spaces are not squeezed out.
const ZERO_WIDTH = /[\u200b-\u200d\u2060\ufeff]/g;
const EDGE_SPACE = /^[\s\u00a0\u3000]+|[\s\u00a0\u3000]+$/g;
export function kiteSymbol(raw) {
  if (raw == null) return null;
  let text = String(raw);
  try { text = text.normalize('NFKC'); } catch { /* old engine: keep as is */ }
  text = text.replace(ZERO_WIDTH, '').replace(EDGE_SPACE, '').toUpperCase();
  if (/^[A-Z]{2,4}:/.test(text)) text = text.slice(text.indexOf(':') + 1);
  return /^[A-Z0-9][A-Z0-9&._-]*$/.test(text) ? text : null;
}

export function parseTradingsymbol(tradingsymbol, underlying) {
  const symbol = kiteSymbol(tradingsymbol) || '';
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

// Blotter helpers (5 Oct 2026, compact personal-trades page): display only, no verdict logic.
// Row summary of the rule levels: stop, trail (null when none), T1, T2.
export function levelSummary(p = {}) {
  const lv = p.levels || {};
  const t = Array.isArray(lv.targets) ? lv.targets : [];
  return { stop: num(lv.stop), trail: num(lv.trailing_stop), t1: num(t[0]), t2: num(t[1]) };
}

// Time of the newest tracker event (the last alert), or null.
export function lastAlertAt(p = {}) {
  const evs = Array.isArray(p.events) ? p.events : [];
  let best = null;
  for (const e of evs) { const t = Date.parse(e?.at); if (Number.isFinite(t) && (best == null || t > best.t)) best = { t, at: e.at }; }
  return best ? best.at : null;
}

// Label for the sizing chip: the Tracker's flag as written, "OK" when one lot fits within 1R, "—" when unknown.
export function sizingChip(p = {}) {
  const s = sizingOf(p);
  if (!s) return { label: DASH, tone: undefined, title: 'No sizing information from the Trade Tracker' };
  const title = s.text || (s.budget == null ? (s.reason || '1R unavailable') : 'within 1R');
  if (s.flag) return { label: String(s.flag).replace(/_/g, ' '), tone: 'warn', title };
  return { label: isNum(s.lotsThatFit) ? 'OK' : DASH, tone: undefined, title };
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
  const pnl = rows.filter(t => isNum(t.net_since_entry));
  const rOf = t => (isNum(t.r_net) ? Number(t.r_net) : num(t.r_multiple));   // net R-multiple (T-400), else the older field
  const rs = rows.filter(t => rOf(t) != null);
  const wins = pnl.filter(t => Number(t.net_since_entry) > 0).length;
  const worst = pnl.reduce((w, t) => (w == null || Number(t.net_since_entry) < Number(w.net_since_entry) ? t : w), null);
  const gross = rows.filter(t => isNum(t.gross_since_entry));
  const charged = rows.filter(t => isNum(t.charges_since_entry));
  return {
    count: rows.length,
    priced: pnl.length,
    // gross and charges over the rows that have them; net = Σ net of rows with known charges (counts shown)
    gross: gross.length ? gross.reduce((s, t) => s + Number(t.gross_since_entry), 0) : null,
    grossCount: gross.length,
    charges: charged.length ? charged.reduce((s, t) => s + Number(t.charges_since_entry), 0) : null,
    winRate: pnl.length ? (wins / pnl.length) * 100 : null,
    net: pnl.length ? pnl.reduce((s, t) => s + Number(t.net_since_entry), 0) : null,
    avgR: rs.length ? rs.reduce((s, t) => s + rOf(t), 0) / rs.length : null,
    worst: worst ? { id: worst.id, tradingsymbol: worst.tradingsymbol, net_pnl: Number(worst.net_since_entry) } : null,
  };
}

/** Sum only contract values that Tracker has supplied; an unknown leg makes the aggregate unknown with its reason. */
export function aggregatePnlContract(items, field) {
  const rows = Array.isArray(items) ? items : [];
  if (!rows.length) return {value: null, reason: 'no Tracker contract rows', basis: null, count: 0};
  const known = rows.filter(row => isNum(row?.[field]));
  const missing = rows.find(row => !isNum(row?.[field]));
  return {
    value: known.length === rows.length ? Math.round((known.reduce((sum, row) => sum + Number(row[field]), 0) + Number.EPSILON) * 100) / 100 : null,
    reason: missing ? (missing[`${field}_reason`] || `Tracker did not send ${field}`) : null,
    basis: [...new Set(rows.map(row => row?.[`${field}_basis`]).filter(Boolean))].join('; ') || null,
    count: rows.length,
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
  // Live view: OPEN positions only (closed legs are in the closed-trades table below, with their own P&L).
  const data = await call(fetcher, `${trackerBaseUrl()}/api/tracker/personal/positions?status=open`, undefined, 'Trade Tracker');
  return { as_of: data.as_of || null, items: Array.isArray(data.items) ? data.items : [], day: data.day || null, sync: data.sync || null };
}

// Live 8 Oct 2026 ("UI shows my trades late"): the personal panels polled every 15-60 s on top of the Tracker's own
// Kite read. While the session is open (Tracker sync.market OPEN) or any position is open, they re-read the Tracker
// every 5 s (a local database read; the Tracker alone talks to Kite, through Athena); otherwise every 15 s. Callers
// pause while the tab is hidden.
export const PERSONAL_POLL_ACTIVE_MS = 5000;
export const PERSONAL_POLL_IDLE_MS = 15000;
export const PERSONAL_TRADES_SESSION_POLL_MS = 30_000;
export function personalPollMs(body) {
  const open = (body?.items || []).some(p => p && String(p.status || 'OPEN').toUpperCase() === 'OPEN' && Number(p.quantity));
  return open || body?.sync?.market === 'OPEN' ? PERSONAL_POLL_ACTIVE_MS : PERSONAL_POLL_IDLE_MS;
}

/** Poll only the closed-trade history while the exchange session is open; visibility changes refresh immediately. */
export function startClosedTradesPolling(load, sessionOpen, visibility = typeof document === 'undefined' ? null : document) {
  if (!sessionOpen || !visibility) return () => {};
  const tick = () => { if (!visibility.hidden) load(); };
  const timer = setInterval(tick, PERSONAL_TRADES_SESSION_POLL_MS);
  visibility.addEventListener('visibilitychange', tick);
  return () => { clearInterval(timer); visibility.removeEventListener('visibilitychange', tick); };
}

// The honest age of the figures: when the Tracker last read Kite successfully (sync.last_ok_sync_at), not when this
// page asked the Tracker (as_of is the Tracker's answer time). null when the Tracker has not read Kite yet.
export function kiteReadAge(sync, now = Date.now()) {
  const at = sync?.last_ok_sync_at || (sync?.last_sync_status === 'OK' ? sync?.last_sync_at : null);
  const t = at ? new Date(at).getTime() : NaN;
  if (!Number.isFinite(t)) return null;
  const reading = timestampAge(at, now);
  return { at, seconds: Math.round(reading.seconds), ...(reading.title ? {title: reading.title} : {}), degraded: sync?.last_sync_status === 'DEGRADED' };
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

// R-083 / T-253: there is NO client-side verdict. The Trade Tracker computes ONE verdict (HOLD / BOOK / EXIT from the
// technical stop, trail and targets only) and ONE sizing block; the UI renders them and computes nothing. The old
// positionAdvice (with its TIGHTEN rule and the per-trade "limit stop") was removed on purpose.
export function verdictOf(p = {}) {
  const v = p.verdict;
  return v && typeof v.action === 'string' && v.headline ? v : null;
}

// Sizing information from the Tracker (1R vs risk at the rule stop). Never a stop or an exit instruction.
// T-400: budget is 1R in rupees (Kite start-of-day cash x your risk_pct), null when 1R is unavailable.
export function sizingOf(p = {}) {
  const s = p.sizing;
  if (!s) return null;
  return {
    budget: num(s.budget), budgetLabel: s.budget_label || null, riskAtStop: num(s.risk_at_stop), oneLotRisk: num(s.one_lot_risk),
    lotsThatFit: num(s.lots_that_fit), flag: s.flag || null, text: s.text || null, reason: s.reason || null,
  };
}

// "1R ₹3,000.00 · lots that fit 1", or "1R unavailable" (+ the Tracker's reason when it says more). Never 0.
export function oneRLine(sizing) {
  if (!sizing) return '1R unavailable';
  if (sizing.budget == null) {
    const why = sizing.reason && sizing.reason !== '1R unavailable' ? ` (${sizing.reason})` : '';
    return `1R unavailable${why}`;
  }
  return `1R ${fmtRupees(sizing.budget, { signed: false })} · lots that fit ${isNum(sizing.lotsThatFit) ? sizing.lotsThatFit : DASH}`;
}

// Design 9.2: risk at the CURRENT stop, from the average entry, incl. entry and exit charges and exit slippage (review M1).
// Rendered from the Tracker's risk_now unchanged; the client computes nothing.
export function riskNowLine(p = {}) {
  const r = p.risk_now;
  if (!r || !isNum(r.stop)) return { text: r?.text || 'UNKNOWN: no stop set', unknown: true };
  const src = r.stop_source === 'USER' ? 'your stop' : r.stop_source === 'MIA_RULE' ? 'MIA rule stop' : null;
  if (!isNum(r.risk_at_stop)) {
    return { text: `Risk at stop ${fmtPrice(r.stop)}: UNKNOWN${r.reason ? ` (${r.reason})` : ''}`, unknown: true, source: src };
  }
  const inR = isNum(r.risk_at_stop_r) ? fmtInR(r.risk_at_stop_r) : 'R UNKNOWN (1R unavailable)';
  return { text: `Risk at stop ${fmtPrice(r.stop)}: ${fmtRupees(r.risk_at_stop, { signed: false })} = ${inR} (incl. charges and slippage)`,
    unknown: false, source: src,
    title: `From the average entry to the current stop (${src || 'stop'}), incl. entry charges ${fmtRupees(r.entry_charges, { signed: false })}, exit charges ${fmtRupees(r.exit_charges, { signed: false })} and exit slippage ${fmtRupees(r.exit_slippage, { signed: false })}. R = 1R, your risk per trade.` };
}

// "Now R-multiple +0.06 (LTP 121.50)": a multiple of the trade's own risk (stop recorded at entry), not of 1R.
export function rMultipleNowLine(p = {}) {
  const r = p.risk_now;
  if (!r) return null;
  const basis = r.r_multiple_basis || "the trade's own risk from the stop recorded at entry";
  if (!isNum(r.r_multiple_now)) return { text: 'Now R-multiple UNKNOWN', title: `R-multiple of ${basis}; unknown without a stop recorded at entry` };
  return { text: `Now R-multiple ${fmtRMultiple(r.r_multiple_now)} (LTP ${fmtPrice(p.ltp)})`, title: `R-multiple of ${basis}` };
}

// Time facts from the Tracker: plan exit, MIS square-off only when MIS applies, the NRML note otherwise.
export function timeFactsLines(p = {}) {
  const t = p.time_facts;
  if (!t) return [];
  const lines = [];
  if (t.plan_exit_at) lines.push(`Plan exit ${fmtTime(t.plan_exit_at)}${fmtMin(t.minutes_to_plan_exit) ? ` · ${fmtMin(t.minutes_to_plan_exit)}` : ''}`);
  if (t.mis_applies === true && t.mis_square_off_at) {
    lines.push(`MIS square-off ${t.mis_square_off_at}${fmtMin(t.minutes_to_mis_square_off) ? ` · ${fmtMin(t.minutes_to_mis_square_off)}` : ''}`);
  } else if (t.mis_applies !== true && t.mis_note) lines.push(t.mis_note);
  return lines;
}

// Day header (design 9.2) from day.budget; "Daily budget: UNAVAILABLE (<first reason>)" when it cannot be computed.
export function dayBudgetLine(day) {
  const b = day?.budget;
  if (!b) return day ? 'Daily budget: UNAVAILABLE (no budget from the Trade Tracker)' : null;
  const reasons = b.unavailable && typeof b.unavailable === 'object' ? Object.values(b.unavailable).filter(Boolean) : [];
  if (!isNum(b.daily_budget)) return `Daily budget: UNAVAILABLE (${reasons[0] || '1R unavailable'})`;
  const used = isNum(b.used_pct) ? `${Number(b.used_pct).toFixed(1)} %` : 'UNKNOWN';
  return `Realised net ${fmtRupees(b.realised_net)} · open risk ${fmtRupees(b.open_risk, { signed: false })} · daily budget ${fmtRupees(b.daily_budget, { signed: false })}, used ${used}`;
}

// Discipline facts: "trade 3 today · last loss closed 12 min ago" (information only, never a gate, D-006).
export function disciplineLine(day) {
  if (!day) return null;
  const parts = [];
  if (isNum(day.entries_today)) parts.push(`trade ${fmtInt(day.entries_today)} today`);
  if (isNum(day.minutes_since_last_loss)) parts.push(`last loss closed ${Math.round(Number(day.minutes_since_last_loss))} min ago`);
  return parts.length ? parts.join(' · ') : null;
}

// Closed row: R-multiple gross / net (multiples of the trade's own risk), falling back to the older r_multiple.
export function closedRMultiple(t = {}) {
  const net = isNum(t.r_net) ? Number(t.r_net) : num(t.r_multiple);
  const gross = num(t.r_gross);
  return { gross, net, text: gross == null && net == null ? DASH : `${fmtRMultiple(gross)} / ${fmtRMultiple(net)}`, basis: t.r_basis || null };
}

// "N entries today (limit 2)" — information only, nothing is blocked.
export function entriesLine(day) {
  if (!day || !isNum(day.entries_today)) return DASH;
  return isNum(day.entries_limit) ? `${day.entries_today} entries today (limit ${day.entries_limit})` : `${day.entries_today} entries today`;
}

// The Tracker's single day summary: trades = completed legs. Unknown figures stay "—".
export function dayLine(day) {
  if (!day) return DASH;
  const parts = [`${fmtInt(day.trades)} closed`, `${fmtInt(day.open_legs)} open`];
  parts.push(`realised ${fmtRupees(day.realised)}`, `open ${fmtRupees(day.unrealised)}`, `day ${fmtRupees(day.total)}`);
  return parts.join(' · ');
}

// Events stored before R-083 keep their type; they are shown as "retired rule", never as live advice.
export function eventLabel(e = {}) {
  const name = eventName(e.type);
  return e.retired || e.type === 'LIMIT_STOP_ADVISED' || e.type === 'LIMIT_LOSS_EXIT' ? `${name} (retired rule)` : name;
}

// FT-40: event types are enum names; show words ("Personal opened"), never the raw constant.
export function eventName(type) {
  if (!type) return DASH;
  const words = String(type).toLowerCase().replace(/_+/g, ' ').trim();
  return words ? words.charAt(0).toUpperCase() + words.slice(1) : DASH;
}

// ── 6 Oct feedback: outcome wording, charges hover, the user's own stop, analytics (T-353) ─────────────────────
// Outcome codes from the Tracker in words. NO_STOP_RECORDED (formerly NO_LEVELS) says no stop was recorded, never a
// made-up level; the reason comes from the Tracker unchanged.
const OUTCOME_WORDS = { T1_BEFORE_STOP: 'T1 before stop', STOP_FIRST: 'Stop first', NEITHER: 'Neither level hit',
  NO_STOP_RECORDED: 'No stop set', NO_LEVELS: 'No stop set' };
export function outcomeLabel(t = {}) {
  const code = t.outcome;
  if (!code) return { label: DASH, title: undefined, noStop: false };
  const noStop = code === 'NO_STOP_RECORDED' || code === 'NO_LEVELS';
  const src = t.stop_source === 'USER' ? ' (your stop)' : t.stop_source === 'MIA_RULE' ? ' (MIA rule stop)' : '';
  return { label: `${OUTCOME_WORDS[code] || eventName(code)}${noStop ? '' : src}`, noStop,
    title: noStop ? `No stop was recorded for this trade${t.no_stop_reason ? `: ${t.no_stop_reason}` : ''}. R is unknown. Set your own stop on an open position (Open positions → expand → "Set my stop").` : undefined };
}

const CHARGE_ROWS = [['brokerage', 'Brokerage'], ['stt', 'STT'], ['exchange', 'Exchange txn'], ['sebi', 'SEBI'],
  ['ipft', 'IPFT'], ['stamp_duty', 'Stamp duty'], ['gst', 'GST'], ['dp', 'DP']];
// Hover text for a charges breakdown ({brokerage, stt, ...total, orders}); every part shown adds up to the total.
export function chargesTitle(c) {
  if (!c || !isNum(c.total)) return c?.reason ? `Charges unknown: ${c.reason}` : 'Charges unknown';
  const lines = CHARGE_ROWS.filter(([k]) => isNum(c[k]) && (Number(c[k]) !== 0 || k === 'brokerage'))
    .map(([k, label]) => `${label}: ${fmtRupees(c[k], { signed: false })}${k === 'brokerage' && isNum(c.orders) ? ` (${c.orders} order${Number(c.orders) === 1 ? '' : 's'}${c.orders_basis === 'ASSUMED_ONE_ORDER_PER_SIDE' ? ', assumed 1 per side' : ''})` : ''}`);
  return [...lines, `Total: ${fmtRupees(c.total, { signed: false })}`, 'config/costs.yaml (zerodha.com/charges); no slippage on real fills'].join('\n');
}

// A metric object from the analytics API ({value, n, reason, min_n, ci95}) -> display text. Never a number without n.
export function metricText(m, fmt = v => String(v)) {
  if (!m || typeof m !== 'object') return { value: DASH, note: 'no data' };
  if (m.reason === 'LOW_SAMPLE') return { value: DASH, note: `needs n ≥ ${m.min_n} (have ${m.n ?? 0})`, low: true };
  if (!isNum(m.value)) return { value: DASH, note: m.reason ? String(m.reason).replace(/_/g, ' ').toLowerCase() : `n=${m.n ?? 0}` };
  return { value: fmt(Number(m.value)), note: `n=${m.n}` };
}
export const fmtRate = v => (isNum(v) ? `${Math.round(Number(v) * 100)}%` : DASH);

export async function getPersonalAnalytics(period = 'month', fetcher) {
  const q = new URLSearchParams({ period });
  return call(fetcher, `${trackerBaseUrl()}/api/tracker/analytics?${q}`, undefined, 'Trade Tracker');
}

// The user's own stop for an OPEN position (used for R and the outcome only; not the MIA rule stop, no alert).
export async function setPersonalStop(id, stop, fetcher) {
  return call(fetcher, `${trackerBaseUrl()}/api/tracker/personal/positions/${encodeURIComponent(id)}/plan`,
    { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ stop: Number(stop) }) }, 'Trade Tracker');
}
