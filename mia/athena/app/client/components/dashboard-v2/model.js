import {clampAge, timestampAge} from '@/lib/ist-format';
// T-395 Dashboard v2: pure read models. Every figure comes from an existing endpoint; a missing input reads
// UNAVAILABLE with its reason, never 0 and never an assumed number. No risk is computed here (T-400 is server-side).
import {istClock} from '@/lib/ist-format';
import {aggregatePnlContract} from '@/lib/personal-trades';
import {dayLabel, hmText, istNow, isAfterClose, isBeforeOpen} from './schedule';

export const UNAVAILABLE = 'UNAVAILABLE';
/** T-547: shown until a source's first answer arrives (a slow first call is not an error). */
export const LOADING = 'loading…';
/** True while a polled source has neither data nor an error yet. */
export const isLoading = source => Boolean(source) && !source.data && !source.error;
export const isNum = v => v !== null && v !== undefined && v !== '' && typeof v !== 'boolean' && Number.isFinite(Number(v));
const n = v => Number(v);

// ── formatting ──────────────────────────────────────────────────────────────────────────────────────────────────
export function price(v, digits = 2) {
  return isNum(v) && n(v) > 0 ? n(v).toLocaleString('en-IN', {minimumFractionDigits: digits, maximumFractionDigits: digits}) : '—';
}
export function signedPct(v, digits = 2) {
  if (!isNum(v)) return '—';
  const x = n(v);
  return `${x > 0 ? '▲ +' : x < 0 ? '▼ −' : ''}${Math.abs(x).toFixed(digits)}%`;
}
export function signedPts(v, digits = 2) {
  if (!isNum(v)) return '—';
  const x = n(v);
  return `${x > 0 ? '+' : x < 0 ? '−' : ''}${Math.abs(x).toLocaleString('en-IN', {minimumFractionDigits: digits, maximumFractionDigits: digits})}`;
}
export function rupees(v) {
  if (!isNum(v)) return '—';
  const x = n(v);
  return `${x < 0 ? '−' : ''}₹${Math.abs(x).toLocaleString('en-IN', {minimumFractionDigits: 2, maximumFractionDigits: 2})}`;
}
export function signedRupees(v) {
  if (!isNum(v)) return '—';
  return `${n(v) > 0 ? '+' : ''}${rupees(v)}`;
}
export const dir = v => (!isNum(v) ? 'flat' : n(v) > 0 ? 'up' : n(v) < 0 ? 'down' : 'flat');

/** "HH:MM:SS" IST of an instant, '' when unreadable. */
export const istClockSeconds = value => istClock(value, true);

// ── data age (review must-fix 6): from the quote timestamp, counting up between polls ───────────────────────────
export function ageSeconds(stamp, now) {
  const t = Date.parse(stamp);
  if (!Number.isFinite(t)) return null;
  return clampAge(Math.floor((now - t) / 1000));
}
export function ageText(s) {
  if (!isNum(s)) return 'age unknown';
  s = clampAge(Number(s));
  if (s < 60) return `${s} s`;
  if (s < 3600) return `${Math.floor(s / 60)} min ${String(s % 60).padStart(2, '0')} s`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ${String(Math.floor((s % 3600) / 60)).padStart(2, '0')} min`;
  return `${Math.floor(s / 86400)} d`;
}
/** The newest of several timestamps (ISO strings), or null. */
export function newestStamp(stamps) {
  let best = null, bestT = -Infinity;
  for (const s of stamps || []) { const t = Date.parse(s); if (Number.isFinite(t) && t > bestT) { best = s; bestT = t; } }
  return best;
}
/**
 * The age line for a block of prices. `staleSeconds` = monitoring.quote_stale_seconds (config); unknown limit = stale.
 * Before the open / after the close the prices are a session close, labelled as such instead of "stale".
 */
export function freshness(stamp, now, staleSeconds, phase) {
  const s = ageSeconds(stamp, now);
  const reading = timestampAge(stamp, now);
  const skew = reading.title ? {title: reading.title} : {};
  const clock = stamp ? istClockSeconds(stamp) : '';
  if (s === null) return {stale: true, text: 'as of UNAVAILABLE (no quote timestamp)', age: null};
  // A quote stamped today after the configured indicative pre-open is newer than the prior session close.
  // Keep its own age instead of labelling it as yesterday's close until continuous trading begins.
  const quoteIst = istNow(stamp);
  const preopenEnd = phase?.times?.foPreopen?.[1];
  const indicativePreopen = phase?.id === 'PREOPEN' && quoteIst?.date === phase.date
    && isNum(preopenEnd) && quoteIst.minutes >= n(preopenEnd);
  if (indicativePreopen) {
    const limitKnown = isNum(staleSeconds) && n(staleSeconds) > 0;
    const stale = !limitKnown || s > n(staleSeconds);
    return {stale, closed: false, preopen: true,
      text: `pre-open · as of ${clock} · ${ageText(s)}${stale ? (limitKnown ? ` · STALE (over ${staleSeconds} s)` : ' · stale limit UNAVAILABLE') : ''}`, age: s, ...skew};
  }
  const closeLabel = closeWording(phase);
  if (closeLabel && (isAfterClose(phase?.id) || isBeforeOpen(phase?.id))) {
    return {stale: false, closed: true, text: `closed · ${closeLabel} · as of ${clock}`, age: s, ...skew};
  }
  const limitKnown = isNum(staleSeconds) && n(staleSeconds) > 0;
  const stale = !limitKnown || s > n(staleSeconds);
  return {stale, text: `as of ${clock} · ${ageText(s)}${stale ? (limitKnown ? ` · STALE (over ${staleSeconds} s)` : ' · stale limit UNAVAILABLE') : ''}`, age: s, ...skew};
}

/** "last session close · Wed 07 Oct" style wording for a closed market, '' while trading. */
export function closeWording(phase) {
  if (!phase) return '';
  const t = phase.times || {};
  if (phase.id === 'CLOSED' || phase.id === 'POSTAUCTION') {
    return `index close ${hmText(t.indexCloseKnown)} · F&O ${hmText(t.foCloseKnown)}`;
  }
  if (phase.id === 'EARLY' || phase.id === 'PREOPEN' || phase.id === 'HOLIDAY' || phase.id === 'WEEKEND') {
    const day = phase.closeOf || phase.last;
    return day ? `last session close · ${dayLabel(day)}` : 'last session close';
  }
  return '';
}

// ── indices ─────────────────────────────────────────────────────────────────────────────────────────────────────
// NSE index names (review should-fix: never "FIN NIFTY" or "MIDCAP SELECT").
export const NSE_NAME = {NIFTY: 'NIFTY 50', BANKNIFTY: 'NIFTY BANK', FINNIFTY: 'NIFTY FINANCIAL SERVICES', MIDCPNIFTY: 'NIFTY MIDCAP SELECT'};
export const PROVIDER = {NIFTY: 'NSE:NIFTY 50', BANKNIFTY: 'NSE:NIFTY BANK', FINNIFTY: 'NSE:NIFTY FIN SERVICE', MIDCPNIFTY: 'NSE:NIFTY MID SELECT'};
export const indexName = row => NSE_NAME[row?.symbol] || row?.name || row?.symbol || '—';

const todayIst = (stamp, phase) => {
  const at = istNow(stamp);
  return at && phase?.date && at.date === phase.date ? at : null;
};

/**
 * Gap = today's open vs the previous close (review must-fix 1). UNAVAILABLE before the F&O pre-open ends (from the
 * schedule) and until a pre-open price with today's timestamp arrives.
 */
export function gapFor(row, phase) {
  const t = phase?.times || {};
  if (!row) return {value: null, text: `${UNAVAILABLE} · index not in the feed`};
  if (!['EARLY', 'PREOPEN', 'OPENING', 'SESSION', 'AUCTION', 'POSTAUCTION', 'CLOSED'].includes(phase?.id)) {
    return {value: null, text: `${UNAVAILABLE} · no session today`};
  }
  if (!t.foPreopen) return {value: null, text: `${UNAVAILABLE} · this schedule era has no F&O pre-open`};
  const from = t.foPreopen[1];
  if (phase.minutes < from) return {value: null, text: `${UNAVAILABLE} · pre-open prices from about ${hmText(from)}`};
  const stamp = todayIst(row.timestamp, phase);
  if (!stamp || stamp.minutes < from) return {value: null, text: `${UNAVAILABLE} · no pre-open price received yet today`};
  const isIndicative = phase?.id === 'PREOPEN';
  const reference = isIndicative ? row.last : row.open;
  if (!isNum(reference) || n(reference) <= 0 || !isNum(row.previous_close) || n(row.previous_close) <= 0) {
    return {value: null, text: `${UNAVAILABLE} · open or previous close missing in the quote`};
  }
  const value = (n(reference) / n(row.previous_close) - 1) * 100;
  const digits = isIndicative || (value !== 0 && Math.abs(value) < 0.1) ? 3 : 2;
  return {value, text: `${isIndicative ? 'Indicative pre-open ' : ''}${signedPct(value, digits)} · as of ${istClockSeconds(row.timestamp)}`,
    basis: isIndicative ? 'indicative_preopen' : 'open'};
}

/** Preserve sub-0.01% movements that would otherwise display as 0.00% beside a nonzero point move. */
export function indexPercentChange(row) {
  if (isNum(row?.change) && isNum(row?.previous_close) && n(row.previous_close) > 0) {
    return n(row.change) / n(row.previous_close) * 100;
  }
  return isNum(row?.percent_change) ? n(row.percent_change) : null;
}

export function indexPercentText(row) {
  const value = indexPercentChange(row);
  return signedPct(value, value !== null && value !== 0 && Math.abs(value) < 0.1 ? 3 : 2);
}

/** Last vs today's open (review must-fix 3): only once the session has opened and the open is today's. */
const OPEN_PHASES = ['OPENING', 'SESSION', 'AUCTION', 'POSTAUCTION', 'CLOSED'];
export function fromOpen(row, phase) {
  if (!OPEN_PHASES.includes(phase?.id)) return null;
  if (!todayIst(row?.timestamp, phase) || !isNum(row?.open) || n(row.open) <= 0 || !isNum(row?.last) || n(row.last) <= 0) return null;
  const pts = n(row.last) - n(row.open);
  return {pts, pct: pts / n(row.open) * 100};
}

/** India VIX: no pre-open value exists (it is computed from option quotes), so before the F&O open it is the previous close. */
export function vixView(vix, phase) {
  if (!vix || !isNum(vix.current)) return {value: null, main: UNAVAILABLE, sub: 'India VIX not in the feed', preopen: false};
  const foOpen = phase?.times?.foCont?.[0];
  if (isBeforeOpen(phase?.id)) {
    return {value: n(vix.current), main: n(vix.current).toFixed(2), preopen: true,
      sub: `previous close ${n(vix.current).toFixed(2)} · updates from ${hmText(foOpen) || 'the F&O open'} · context only (D-005)`};
  }
  return {value: n(vix.current), main: n(vix.current).toFixed(2), preopen: false, change: vix.percent_change,
    sub: `${signedPct(vix.percent_change)} · volatility context only (D-005)`};
}

// ── companies: breadth, sectors, movers ─────────────────────────────────────────────────────────────────────────
const priced = item => isNum(item?.dayChangePct) && item.quoteStatus !== 'MISSING';

export function sectorStats(items) {
  const by = new Map();
  for (const item of items || []) {
    if (!priced(item)) continue;
    const e = by.get(item.sector) || {name: item.sector, sum: 0, count: 0};
    e.sum += n(item.dayChangePct); e.count += 1; by.set(item.sector, e);
  }
  return [...by.values()].map(s => ({name: s.name, count: s.count, avg: s.sum / s.count})).sort((a, b) => b.avg - a.avg);
}

/**
 * Movers top `limit` each side. basis 'prev' = vs previous close (the quote's change_pct). basis 'open' needs each
 * company's open, which the quote endpoint does not return: UNAVAILABLE with the reason, never a substitute.
 */
export function movers(items, basis = 'prev', limit = 6, phase = null) {
  if (basis === 'open') {
    // T-835: the company quotes now carry Kite's day open; before the open it is not today's, so it is never used then
    if (phase && !OPEN_PHASES.includes(phase.id)) {
      return {unavailable: `${UNAVAILABLE}: today's open is set when trading opens, so "vs open" starts then.`, rising: [], falling: []};
    }
    const withOpen = (items || []).filter(i => isNum(i.dayOpen) && n(i.dayOpen) > 0 && isNum(i.currentPrice));
    if (!withOpen.length) {
      return {unavailable: `${UNAVAILABLE}: no company quote carries today's open yet (the Kite quote read failed or is still loading).`, rising: [], falling: []};
    }
    const rows = withOpen.map(i => ({...i, move: (n(i.currentPrice) / n(i.dayOpen) - 1) * 100}));
    return {rising: rows.filter(r => r.move > 0).sort((a, b) => b.move - a.move).slice(0, limit),
      falling: rows.filter(r => r.move < 0).sort((a, b) => a.move - b.move).slice(0, limit)};
  }
  const rows = (items || []).filter(priced).map(i => ({...i, move: n(i.dayChangePct)}));
  return {rising: rows.filter(r => r.move > 0).sort((a, b) => b.move - a.move).slice(0, limit),
    falling: rows.filter(r => r.move < 0).sort((a, b) => a.move - b.move).slice(0, limit)};
}

/** One breadth figure for the whole app (the Insight feed's NIFTY 50 count, with its n). */
export function breadthView(insight) {
  const b = insight?.data?.breadth;
  if (!b || !isNum(b.advances) || !isNum(b.declines)) return {main: UNAVAILABLE, sub: 'breadth not in the index feed'};
  const quoted = isNum(b.constituents_quoted) ? `${b.constituents_quoted} quoted` : 'quoted count not supplied';
  return {main: `${b.advances} ▲ · ${b.declines} ▼`, sub: `NIFTY 50 · ${quoted}${isNum(b.ratio) ? ` · A/D ${n(b.ratio).toFixed(2)}` : ''}`,
    advances: n(b.advances), declines: n(b.declines), quoted: isNum(b.constituents_quoted) ? n(b.constituents_quoted) : null};
}

/** Auction freeze (review must-fix 4): from the CM_CAS auction start every CAS stock's continuous LTP stops. */
export function freezeNote(phase) {
  const t = phase?.times || {};
  if (phase?.id === 'AUCTION') {
    return `auction ${hmText(t.auction?.[0])}–${hmText(t.auction?.[1])} · official close after ${hmText(t.cmCloseKnown ?? t.auction?.[1])} · these prices are frozen, not live`;
  }
  return '';
}

// ── from the desk (monitor + acks + risk budget) ────────────────────────────────────────────────────────────────

/** Live premium vs entry and CHASE: the risk gate's own premium_chase limit (risk.yaml), never a number of ours. */
export function premiumFacts(item, now) {
  const q = item && typeof item.liquidity === 'object' && item.liquidity ? item.liquidity : null;
  const pay = item?.payload || {};
  const entry = isNum(pay.price) ? n(pay.price) : null;
  const live = q ? (isNum(q.ask) ? n(q.ask) : isNum(q.ltp) ? n(q.ltp) : isNum(q.bid) ? n(q.bid) : null) : null;
  const basis = q ? (isNum(q.ask) ? 'ask' : isNum(q.ltp) ? 'LTP' : isNum(q.bid) ? 'bid' : null) : null;
  const age = q?.as_of ? ageSeconds(q.as_of, now) : null;
  const chk = (item?.risk_gate?.checks || []).find(c => c.name === 'premium_chase') || null;
  const limit = chk && isNum(chk.limit) ? n(chk.limit) : null;
  const vsEntry = live !== null && entry !== null && entry > 0 ? (live / entry - 1) * 100 : null;
  const chase = Boolean((vsEntry !== null && limit !== null && vsEntry > limit) || (chk && chk.status === 'FAIL'));
  const text = live === null ? 'no live quote'
    : `now ${price(live)}${basis ? ` (${basis})` : ''}${entry !== null ? ` vs entry ${price(entry)}` : ' · entry missing'}${vsEntry !== null ? ` (${vsEntry > 0 ? '+' : vsEntry < 0 ? '−' : ''}${Math.abs(vsEntry).toFixed(1)}%)` : ''}${age !== null ? ` · ${ageText(age)}` : ''}`;
  return {live, entry, vsEntry, limit, chase, age, text, ...(timestampAge(q?.as_of, now).title ? {title: timestampAge(q.as_of, now).title} : {})};
}

export const itemName = item => {
  const c = item?.payload?.contract || {};
  return c.display_name || c.tradingsymbol || item?.symbol || item?.title || '—';
};

/** Unacknowledged CRITICAL alerts (the server's tier, alerts.yaml), named. `acks` = /alerts/acks body or null. */
export function criticalAlerts(monitor, acks) {
  const alerts = (monitor?.alerts || []).filter(a => String(a.tier || '').toLowerCase() === 'critical');
  const acked = new Set((acks?.acks || []).filter(a => a.acked).map(a => String(a.key)));
  return alerts.filter(a => !acked.has(String(a.event_id)));
}

/** Open legs with no stop: the daily budget is UNAVAILABLE while any exists (T-400 review M3, fail closed). */
export function legsWithoutStop(monitor) {
  return (monitor?.active || []).filter(a => !a.closing && !isNum(a.current_stop) && !isNum(a.stop))
    .map(a => a.display_name || a.name || a.tradingsymbol || 'a position');
}

/**
 * Daily budget used (review must-fix 5) = realised net loss + loss if every stop fills, measured from entry, charges
 * included. T-513 (re-review D-02): the SERVER computes it on GET /api/orchestrator/risk-day (T-400.4
 * daily_budget.compute: `used`, `daily_budget`, `used_pct`, `one_r`), the same body and fields the desk (desk-model.js
 * riskDayFacts) and Personal trades (personal-v2 budgetLine) read, so all three pages show the same rupees and percent.
 * /risk-budget never carried a `daily` block; it only supplies the limit and 1R when /risk-day is unreadable.
 * Any gap reads UNAVAILABLE with the reason.
 */
export function dailyBudgetView(riskBudget, monitor, {riskError = '', monitorError = '', riskDay = null, riskDayError = ''} = {}) {
  const rb = riskBudget && typeof riskBudget === 'object' ? riskBudget : null;
  const rd = riskDay && typeof riskDay === 'object' ? riskDay : null;
  // daily_budget (risk-day), else daily_budget_rupees (T-400 /risk-budget) or daily_limit_rupees (older T-323 body)
  const limit = isNum(rd?.daily_budget) ? n(rd.daily_budget) : isNum(rb?.daily_budget_rupees) ? n(rb.daily_budget_rupees)
    : isNum(rb?.daily_limit_rupees) ? n(rb.daily_limit_rupees) : null;
  const oneR = isNum(rd?.one_r) ? n(rd.one_r) : isNum(rb?.one_r) ? n(rb.one_r) : null;
  const why = rd?.unavailable?.daily_budget || rb?.unavailable?.daily_budget_rupees;
  const limitText = limit !== null ? rupees(limit) : `${UNAVAILABLE}${why ? ` (${why})` : ''}`;
  const noStop = monitor ? legsWithoutStop(monitor) : [];
  const base = {limit, oneR, limitText, confirmed: rb?.confirmed, advisory: 'ADVISORY (D-006): nothing is blocked', pct: null,
    source: 'GET /api/orchestrator/risk-day'};
  if (!rd) return {...base, used: null, main: UNAVAILABLE, reason: riskDayError ? `risk-day ${riskDayError}` : riskError || 'daily budget unreadable (/api/orchestrator/risk-day)'};
  if (noStop.length) {
    return {...base, used: null, main: UNAVAILABLE, reason: `${noStop.join(', ')} ${noStop.length === 1 ? 'has' : 'have'} no stop, so the loss if every stop fills is not known`};
  }
  if (!monitor && monitorError) return {...base, used: null, main: UNAVAILABLE, reason: `your positions are unreadable (${monitorError})`};
  if (!isNum(rd.used)) {
    return {...base, used: null, main: UNAVAILABLE, reason: rd.unavailable?.used || 'the server could not compute it'};
  }
  const used = n(rd.used);
  const pct = isNum(rd.used_pct) ? n(rd.used_pct) : null;
  const r = oneR && oneR > 0 ? used / oneR : null;
  return {...base, used, pct, main: `${pct !== null ? `${pct.toFixed(1)} % · ` : ''}${rupees(used)} of ${limitText}`,
    sub: `${r !== null ? `${r.toFixed(2)} account R · ` : ''}realised net loss + loss if every stop fills, from entry, charges included`,
    reason: ''};
}

/** Your day from the Tracker's own day summary (fills basis); nothing is recomputed. */
export function yourDayView(monitor, monitorError = '') {
  const day = monitor?.closed_today?.day;
  const contractItems = Array.isArray(monitor?.closed_today?.items) ? monitor.closed_today.items : [];
  if (!monitor) return {main: UNAVAILABLE, sub: monitorError || 'desk monitor unreadable'};
  if (!day) return {main: UNAVAILABLE, sub: monitor.active_reason || 'Trade Tracker day summary not available'};
  const contractNet = aggregatePnlContract(contractItems, 'net_today');
  const net = contractNet.value != null ? signedRupees(contractNet.value)
    : day.trades ? `${UNAVAILABLE}: ${contractNet.reason}` : '₹0.00';
  const open = isNum(day.unrealised) ? `open ${signedRupees(day.unrealised)} gross` : day.open_legs ? `open ${UNAVAILABLE}` : 'no open trades';
  // T-552: the same figures split for the KPI tiles (nothing recomputed)
  const openText = isNum(day.unrealised) ? signedRupees(day.unrealised) : day.open_legs ? UNAVAILABLE : 'none open';
  return {main: net, sub: `realised net · ${open}`, tone: dir(contractNet.value),
    open: isNum(day.unrealised) ? n(day.unrealised) : null, openText, trades: isNum(day.trades) ? n(day.trades) : null,
    contractItems, contractBasis: contractNet.basis, contractReason: contractNet.reason};
}

/** The desk summary card: counts that need you and the top ideas to approve (top 2 of N). */
export function deskSummary(monitor, acks, now, {monitorError = '', acksError = ''} = {}) {
  if (!monitor) return {available: false, reason: monitorError || 'desk monitor unreadable'};
  const critical = criticalAlerts(monitor, acks);
  const queue = monitor.queue?.items || [];
  const toDecide = isNum(monitor.counts?.queue) ? n(monitor.counts.queue) : queue.length;
  const top = queue.slice(0, 2).map(item => ({key: item.event_id, name: itemName(item), facts: premiumFacts(item, now),
    segment: item.segment}));
  return {available: true, critical: critical.length, criticalNames: critical.map(a => a.name || a.tradingsymbol || a.symbol || a.title).filter(Boolean),
    acksNote: acksError ? `acknowledgements unreadable (${acksError}): every CRITICAL alert is counted` : '',
    toDecide, top, topLabel: toDecide > top.length ? `top ${top.length} of ${toDecide}` : `${top.length}`,
    active: monitor.counts?.active ?? null, waiting: monitor.counts?.waiting ?? null, asOf: monitor.as_of};
}

/** Readiness as one line owned by Session control (review must-fix 2); never duplicated here. */
export function readinessLine(today, error = '') {
  const checks = Array.isArray(today?.checks) ? today.checks : null;
  if (!checks) return {text: `Checks ${UNAVAILABLE} · ${error || 'session checks unreadable'}`, tone: 'critical'};
  const pass = checks.filter(c => c.status === 'PASS').length;
  const bad = checks.find(c => c.status === 'FAIL') || checks.find(c => c.status !== 'PASS');
  return {text: `Checks ${pass}/${checks.length}${bad ? ` · ${bad.name} ${bad.status}` : ' · all pass'}`,
    tone: checks.some(c => c.status === 'FAIL') ? 'critical' : bad ? 'action' : 'ok'};
}

/** Previous day's high and low (to judge the gap) from the pre-market plan backdrop; its own reason when not held. */
export function prevDayRange(plan, symbol) {
  const b = plan?.backdrop?.indices?.[symbol];
  if (!b) return `${UNAVAILABLE} · pre-market plan unreadable`;
  if (isNum(b.pdh) && isNum(b.pdl)) return `high ${price(b.pdh)} · low ${price(b.pdl)}`;
  return `${UNAVAILABLE} · ${b.reasons?.pdh || b.reasons?.pdl || 'not held'}`;
}

/** Events today from the pre-market plan calendar block (config/event_calendar.yaml). */
export function eventsView(plan, error = '') {
  const cal = plan?.calendar;
  if (!cal) return {text: `${UNAVAILABLE} · ${error || 'pre-market plan unreadable'}`, items: []};
  const items = Array.isArray(cal.events_today) ? cal.events_today : [];
  if (!items.length) {
    return {items, text: `${cal.events_reason || 'none listed in config/event_calendar.yaml'} · the file's last-updated date is not provided by the endpoint, so "none" does not mean "safe"`};
  }
  return {items, text: items.map(e => `${e.label}${(e.symbols || []).length ? ` (${e.symbols.join(', ')})` : ''}`).join(' · ')};
}
