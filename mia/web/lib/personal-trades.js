// Personal trades (user, 5 Oct 2026): the user's own Kite positions and closed trades, tracked by the Trade Tracker.
// Read-only towards the broker: the browser only talks to MIA services through the same-origin proxy, never to Kite,
// and nothing here places, modifies or cancels an order. Unknown values render as "—", never 0.
import { serverBaseUrl, trackerBaseUrl } from './backend-transport';
import { kpiMoney, sentenceMoney } from './ui-core/money.js';
import { formatDate, formatNumber } from './ui-core/intl-cache.js';

export const PERSONAL_LABEL = 'Personal trade';
export const LEVELS_LABEL = 'MIA rule levels — decision support, not advice';
export const DASH = '—';

export const isNum = v => v !== null && v !== undefined && v !== '' && Number.isFinite(Number(v));
const num = v => (isNum(v) ? Number(v) : null);

// T-1928: kept formatters (lib/ui-core/intl-cache.js; the same text as toLocaleString)
export const IN = (v, digits = 2) => formatNumber(v, 'en-IN', { minimumFractionDigits: digits, maximumFractionDigits: digits });
const sign = v => (v > 0 ? '+' : v < 0 ? '−' : '');

export function fmtPrice(v) { return isNum(v) ? IN(v) : DASH; }
export function fmtRupees(v, { signed = true } = {}) {
  if (!isNum(v)) return DASH;
  const n = Number(v);
  return `${signed ? sign(n) : n < 0 ? '−' : ''}₹${IN(Math.abs(n))}`;
}
export function fmtPct(v) { return isNum(v) ? `${sign(Number(v))}${IN(Math.abs(Number(v)))}%` : DASH; }
// T-885 (T-882 client half): there is no personal account unit. "R" is only ever a trade's OWN risk at its entry stop;
// a multiple of it is an "R-multiple", written as a bare signed number ("+0.06") beside that label.
export function fmtRMultiple(v) { return isNum(v) ? `${sign(Number(v))}${IN(Math.abs(Number(v)))}` : DASH; }
export function fmtInt(v) { return isNum(v) ? formatNumber(v, 'en-IN') : DASH; }
export function toneOf(v) { return !isNum(v) ? undefined : Number(v) > 0 ? 'up' : Number(v) < 0 ? 'down' : undefined; }

const IST = { timeZone: 'Asia/Kolkata' };
export function fmtTime(v) {
  if (!v) return DASH;
  const d = new Date(v);
  return Number.isNaN(d.getTime()) ? DASH : formatDate(d, 'en-IN', { ...IST, hour: '2-digit', minute: '2-digit', hour12: false });
}
export function fmtDateTime(v) {
  if (!v) return DASH;
  const d = new Date(v);
  if (Number.isNaN(d.getTime())) return DASH;
  return `${formatDate(d, 'en-IN', { ...IST, day: '2-digit', month: 'short' })} ${fmtTime(v)}`;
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

// The name to show for a position or closed trade: the server's display_name, else built here with the same rules.
export function displayNameOf(p = {}) {
  if (p.display_name) return p.display_name;
  const kind = String(p.kind || '').toUpperCase();
  const optionType = p.option_type || (kind === 'FUTURE' ? 'FUT' : null);
  return kiteDisplayName({ ...p, option_type: optionType }) || p.tradingsymbol || DASH;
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

/**
 * T-2113 (owner 28 Oct: "My day net is showing wrong values"): THE day net for every screen (Dashboard "My day, net",
 * Trades "Net today", Desk Today), read from the Tracker day block `day_net` (DAY_NET_V2: Kite positions P&L, each leg
 * from its own entry, minus today's charges; `m2m` = the move from the previous close, a separate figure). Nothing is
 * summed here: `partsLine` / `m2mLine` only put the Tracker's own figures into words. `age` = the KPI age props: the figure's own as-of,
 * "closed" after the session, and `stale` = the Tracker's own verdict (KPI tiles show STALE whatever the age).
 */
export function dayNetView(day) {
  const d = day?.day_net && typeof day.day_net === 'object' ? day.day_net : null;
  const val = v => (isNum(v) ? Number(v) : null);
  // T-2507 wave 1 (audit M6): the day block's own counts, read once here for every page (never recounted from rows)
  const counts = {wins: val(day?.wins), losses: val(day?.losses), trades: val(day?.trades), unrealised: val(day?.unrealised)};
  if (!d) {
    const reason = 'this Trade Tracker build sends no day net (T-2113)';
    return {value: null, gross: null, closedGross: null, openGross: null, charges: null, chargesClosed: null, chargesOpen: null,
      m2m: null, partsLine: '', m2mLine: '', version: null,
      openLegs: null, date: null, state: null, reason, stale: true, closed: false, asOf: null, label: reason, source: null, basis: null, age: {asOf: null}, ...counts};
  }
  const closed = d.state === 'MARKET_CLOSED', stale = d.stale === true;
  // T-2113 V2 (owner 29 Oct): the headline is Kite's positions P&L (each leg from its own entry) minus today's charges;
  // the move from the previous close (Kite's M2M view) is the Tracker's separate `m2m` figure, shown apart, never mixed
  const m = d.m2m && typeof d.m2m === 'object' ? d.m2m : null;
  const m2m = m ? {gross: val(m.gross), label: m.label || "today's move from the previous close", reason: m.reason || null, basis: m.basis || null} : null;
  const gross = val(d.gross), closedGross = val(d.closed_gross), openGross = val(d.open_gross), charges = val(d.charges);
  const partsLine = `Kite positions P&L ${sentenceMoney(gross, {sign: true})} (closed ${sentenceMoney(closedGross, {sign: true})}, open ${sentenceMoney(openGross, {sign: true})}) − charges ${sentenceMoney(charges)} paid today`;
  const m2mLine = m2m ? `${m2m.label[0].toUpperCase()}${m2m.label.slice(1)}: ${m2m.gross === null ? `not available${m2m.reason ? ` (${m2m.reason})` : ''}` : sentenceMoney(m2m.gross, {sign: true})} before charges (not the day net)` : '';
  return {value: val(d.value), gross, closedGross, openGross, charges, chargesClosed: val(d.charges_closed), chargesOpen: val(d.charges_open),
    m2m, partsLine, m2mLine, version: d.version || null,
    openLegs: val(d.open_legs), date: d.date || null, state: d.state || null, label: d.label || '', reason: d.reason || null,
    source: d.source || null, basis: d.basis || null, asOf: d.as_of || null, stale, closed,
    age: {asOf: d.as_of || null, closed, stale}, ...counts};
}

/**
 * T-2113 (live 29 Oct 03:20: Trades "Net today: Not available" without an as-of, the Desk with no net at all): THE day
 * net KPI of Trades and the Desk, from dayNetView. The value is the Tracker's figure, signed like the Dashboard tile;
 * a day without trades is ₹0 said as "no trades today"; off-market the Tracker sends the last session's figure and its
 * label ("Closed · 28 Oct") is the change line, so its date is on screen (never the calendar day's counts beside it).
 */
export function dayNetKpi(day, { id = 'daynet', label = 'My day, net', loading = false, staleAfterS = 120 } = {}) {
  const dn = dayNetView(day);
  const sent = Boolean(day?.day_net && typeof day.day_net === 'object');
  const noTrades = sent && dn.value !== null && Number(day.day_net.legs) === 0;
  return { id, label, loading, value: dn.value === null ? null : kpiMoney(dn.value, { sign: true }), numeric: dn.value,
    reason: dn.value === null ? dn.reason || 'day net not known' : undefined,
    change: dn.closed ? dn.label : noTrades ? 'no trades today' : '', changeValue: dn.value ?? undefined, changeKind: 'money',
    staleAfterS, ...(sent ? dn.age : {}), rules: [{ op: '<', value: 0, state: 'crit' }, { op: '>', value: 0, state: 'ok' }],
    source: `Tracker personal/positions day.day_net: ${sent && dn.value !== null ? `${dn.partsLine}${dn.m2mLine ? `; ${dn.m2mLine}` : ''} · ` : ''}${dn.source || 'not sent'}`,
    help: `Your day as Kite's positions P&L shows it: every trade closed today or open now, from its own entry, at the latest price, minus the brokerage, taxes and fees paid today. Off-market: the last session's figure, with its date.${dn.m2mLine ? ` ${dn.m2mLine}.` : ''}` };
}

/** T-2113 (owner request 22): the Desk's day net KPI from the /monitor read it already loads (closed_today.day is the
 *  Tracker day block passed through); `dayNet` feeds its drawer. A read for someone who is not the owner says Private. */
export function monitorDayNetKpi(monitor, monitorError = '') {
  const loading = !monitor && !monitorError;
  if (monitor?.private_to_owner) return { id: 'daynet', label: 'My day, net', loading, value: 'Private', reason: monitor.private_to_owner };
  const day = monitor?.closed_today?.day || null;
  const kpi = dayNetKpi(day, { loading });
  return { ...kpi, dayNet: dayNetView(day), ...(monitorError && kpi.value === null ? { reason: `Orchestrator not answering (${monitorError})` } : {}) };
}

/** Sum only contract values that Tracker has supplied; an unknown leg makes the aggregate unknown with its reason. */
export function aggregatePnlContract(items, field) {
  const rows = Array.isArray(items) ? items : [];
  if (!rows.length) {
    const reason = ['pnl_today', 'charges_today', 'net_today'].includes(field) ? 'No trades closed today'
      : field === 'gross_since_entry' ? 'No open positions' : 'No Tracker contract rows';
    return {value: null, reason, basis: null, count: 0};
  }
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

// T-2241: the last ETag + body of each conditional read (memory only, this tab), sent back as If-None-Match; a 304 is
// that body again, so an unchanged closed-trades list re-read every 30 s in session costs no body.
const VALIDATORS = new Map();
const VALIDATORS_MAX = 32;
export function clearTradeValidators() { VALIDATORS.clear(); }

async function conditionalCall(fetcher, url, service) {
  const memo = VALIDATORS.get(url);
  let res;
  try { res = await (fetcher || globalThis.fetch)(url, { cache: 'no-store', headers: memo ? { 'If-None-Match': memo.etag } : {} }); }
  catch { throw new Error(`${service} unreachable`); }
  if (res.status === 304 && memo) return memo.data;
  const data = await res.json().catch(() => ({}));
  if (!res.ok) { const e = new Error(problem(data, res.status, service)); e.status = res.status; throw e; }
  const etag = res.headers?.get?.('ETag');
  if (etag) {
    VALIDATORS.delete(url);
    VALIDATORS.set(url, { etag, data: data || {} });
    while (VALIDATORS.size > VALIDATORS_MAX) VALIDATORS.delete(VALIDATORS.keys().next().value);
  }
  return data || {};
}

/** T-2241: a list leg's review checks carry id + status; their label is sent once per check (`check_labels`). */
function withCheckLabels(items, labels) {
  if (!labels || typeof labels !== 'object') return items;
  return items.map(t => (Array.isArray(t?.review?.checks)
    ? { ...t, review: { ...t.review, checks: t.review.checks.map(c => (c && c.label == null && labels[c.id] != null ? { ...c, label: labels[c.id] } : c)) } }
    : t));
}

/** Closed legs of the range. `view: 'list'` (T-2241, the Trades page) = each leg's list facts (`view: 'list'` on the leg);
 * its whole file (execution, fills, full review, levels, charges) is getPersonalTrade(id). */
export async function getPersonalTrades({ from, to, view } = {}, fetcher) {
  const q = new URLSearchParams();
  if (from) q.set('from', from);
  if (to) q.set('to', to);
  if (view === 'list') q.set('view', 'list');
  const url = `${trackerBaseUrl()}/api/tracker/personal/trades${q.toString() ? `?${q}` : ''}`;
  const data = view === 'list' ? await conditionalCall(fetcher, url, 'Trade Tracker') : await call(fetcher, url, undefined, 'Trade Tracker');
  // T-977: execution_summary = how often exits waited, by contract liquidity, over this range (Tracker, facts only)
  return { items: withCheckLabels(Array.isArray(data.items) ? data.items : [], data.check_labels), totals: data.totals || null,
    executionSummary: data.execution_summary || null };
}

/** T-2241: one closed leg's whole file from the Tracker (the same leg the full closed-trades read sends). */
export async function getPersonalTrade(id, fetcher) {
  const data = await conditionalCall(fetcher, `${trackerBaseUrl()}/api/tracker/personal/trades/${encodeURIComponent(id)}`, 'Trade Tracker');
  return data?.item || null;
}

/** T-2241: the list body with the selected leg's whole file over its list facts (the detail's `rev` must match the
 * row's: an older file is not shown over a newer row). */
export function withTradeDetail(trades, detail) {
  if (!trades || !detail?.id || !Array.isArray(trades.items)) return trades;
  let hit = false;
  const items = trades.items.map(t => {
    if (t?.id !== detail.id || (t.rev && detail.rev && t.rev !== detail.rev)) return t;
    hit = true;
    return { ...t, ...detail, view: 'full' };
  });
  return hit ? { ...trades, items } : trades;
}

export async function syncPersonal(fetcher) {
  return call(fetcher, `${trackerBaseUrl()}/api/tracker/personal/sync`, { method: 'POST' }, 'Trade Tracker');
}

export async function importTradebook(file, fetcher) {
  if (!file) throw new Error('Choose the Console tradebook CSV first');
  const body = new FormData();
  body.append('file', file, file.name || 'tradebook.csv');
  // No Content-Type header: the browser sets the multipart boundary.
  return call(fetcher, `${serverBaseUrl()}/broker/kite/tradebook/import`, { method: 'POST', body }, 'MarketMind server');
}

// R-083 / T-253: there is NO client-side verdict. The Trade Tracker computes ONE verdict (HOLD / BOOK / EXIT from the
// technical stop, trail and targets only) and ONE sizing block; the UI renders them and computes nothing. The old
// positionAdvice (with its TIGHTEN rule and the per-trade "limit stop") was removed on purpose.
export function verdictOf(p = {}) {
  const v = p.verdict;
  return v && typeof v.action === 'string' && v.headline ? v : null;
}

// Sizing FACTS from the Tracker (T-882 / T-885): risk at the entry stop and the risk of one lot, in rupees. There is no
// personal budget: the Tracker's sizing.budget is null by design and is not read. Never a stop or an exit instruction.
export function sizingOf(p = {}) {
  const s = p.sizing;
  if (!s) return null;
  return {
    riskAtStop: num(s.risk_at_stop), oneLotRisk: num(s.one_lot_risk),
    flag: s.flag || null, text: s.text || null,
  };
}

// Design 9.2: risk at the CURRENT stop, from the average entry, incl. entry and exit charges and exit slippage (review M1).
// Rendered from the Tracker's risk_now unchanged; the client computes nothing.
export function riskNowLine(p = {}) {
  const r = p.risk_now;
  if (!r || !isNum(r.stop)) return { text: r?.text || 'Not known: no stop set', unknown: true };
  // T-2050: the Tracker's stop_in_force sources (USER_PLAN / BROKER_GTT / MIA_RULE); USER is the older spelling
  const src = r.stop_source === 'USER' || r.stop_source === 'USER_PLAN' ? 'your stop' : r.stop_source === 'BROKER_GTT' ? 'your broker GTT stop' : r.stop_source === 'MIA_RULE' ? 'MIA rule stop' : null;
  if (!isNum(r.risk_at_stop)) {
    return { text: `Risk at stop ${fmtPrice(r.stop)}: not known${r.reason ? ` (${r.reason})` : ''}`, unknown: true, source: src };
  }
  return { text: `Risk at stop ${fmtPrice(r.stop)}: ${fmtRupees(r.risk_at_stop, { signed: false })} (incl. charges and slippage)`,
    unknown: false, source: src,
    title: `From the average entry to the current stop (${src || 'stop'}), incl. entry charges ${fmtRupees(r.entry_charges, { signed: false })}, exit charges ${fmtRupees(r.exit_charges, { signed: false })} and exit slippage ${fmtRupees(r.exit_slippage, { signed: false })}.` };
}

// "N entries today": a fact; there is no personal trades-per-day limit (T-882).
export function entriesLine(day) {
  if (!day || !isNum(day.entries_today)) return DASH;
  return `${day.entries_today} entries today`;
}

// The Tracker's single day summary: trades = completed legs. Unknown figures stay "—". T-2260: the money is the day
// net's (dayNetView: closed / open / day gross, each leg from its own average price); the move from the previous close
// only as the labelled extra at the end, never in place of it.
export function dayLine(day) {
  if (!day) return DASH;
  const dn = dayNetView(day);
  const parts = [`${fmtInt(day.trades)} closed`, `${fmtInt(day.open_legs)} open`];
  parts.push(`realised ${fmtRupees(dn.closedGross)}`, `open ${fmtRupees(dn.openGross)}`, `day ${fmtRupees(dn.gross)}`);
  if (dn.m2m && dn.m2m.gross != null) parts.push(`${dn.m2m.label} ${fmtRupees(dn.m2m.gross)}`);
  return parts.join(' · ');
}

// Events stored before R-083 keep their type; they are shown as "retired rule", never as live advice. T-913: which
// types are retired is the Tracker's `retired` flag (config/alerts.yaml retired.events, the one list; closed rows send
// `retired_events`), never a list of this file's own (it had two of the seven types).
export function eventLabel(e = {}) {
  const name = eventName(e.type);
  return e.retired === true ? `${name} (retired rule)` : name;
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

// The user's plan for an OPEN position (used for R and the outcome only; not the MIA rule stop, no alert).
export async function setPersonalPlan(id, plan, fetcher) {
  return call(fetcher, `${trackerBaseUrl()}/api/tracker/personal/positions/${encodeURIComponent(id)}/plan`,
    { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(plan) }, 'Trade Tracker');
}
