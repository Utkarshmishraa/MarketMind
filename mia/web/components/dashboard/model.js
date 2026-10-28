import {ageSeconds, ageText, timestampAge} from '@/lib/ist-format';
// T-395 Dashboard: pure read models. Every figure comes from an existing endpoint; a missing input reads
// UNAVAILABLE with its reason, never 0 and never an assumed number. No risk is computed here (T-400 is server-side).
import {istClock} from '@/lib/ist-format';
import {dayNetView} from '@/lib/personal-trades';
import {dayLabel, hmText, istNow, isAfterClose, isBeforeOpen} from './schedule';
import {UNAVAILABLE as UNAVAILABLE_WORDS, UNAVAILABLE_VALUE} from '@/components/personal/model';

// T-1506: the one wording of a missing figure (components/personal/model.js), as a value or the start of a line
export const NOT_AVAILABLE = UNAVAILABLE_VALUE;
/** A missing-figure text without its leading "Not available" word (the KPI shows the word itself). */
export const withoutUnavailable = s => { const t = String(s); return t.startsWith(NOT_AVAILABLE) ? t.slice(NOT_AVAILABLE.length).replace(/^\s*[:·]?\s*/, '') : t; };
// The code word System › Checks still prints (components/session/model.js imports it; not a Dashboard word any more).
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
// T-1129 (seen live 20 Oct): zero is a plain ₹0.00 (no sign; data-dir flat = neutral colour), never '+₹0.00'
const signedDeskRupees = v => isNum(v) && n(v) === 0 ? rupees(0) : signedRupees(v);
export const dir = v => (!isNum(v) ? 'flat' : n(v) > 0 ? 'up' : n(v) < 0 ? 'down' : 'flat');

/** "HH:MM:SS" IST of an instant, '' when unreadable. */
export const istClockSeconds = value => istClock(value, true);

// ── data age (review must-fix 6): from the quote timestamp, counting up between polls (ageSeconds / ageText: lib/ist-format)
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
  if (s === null) return {stale: true, text: `as of ${UNAVAILABLE_WORDS} (no quote timestamp)`, age: null};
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
      text: `pre-open · as of ${clock} · ${ageText(s, now)}${stale ? (limitKnown ? ` · STALE (over ${staleSeconds} s)` : ` · stale limit ${UNAVAILABLE_WORDS}`) : ''}`, age: s, ...skew};
  }
  const closeLabel = closeWording(phase);
  if (closeLabel && (isAfterClose(phase?.id) || isBeforeOpen(phase?.id))) {
    return {stale: false, closed: true, text: `as of ${clock}`, age: s, ...skew};
  }
  const limitKnown = isNum(staleSeconds) && n(staleSeconds) > 0;
  const stale = !limitKnown || s > n(staleSeconds);
  return {stale, text: `as of ${clock} · ${ageText(s, now)}${stale ? (limitKnown ? ` · STALE (over ${staleSeconds} s)` : ` · stale limit ${UNAVAILABLE_WORDS}`) : ''}`, age: s, ...skew};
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
  if (!row) return {value: null, text: `${NOT_AVAILABLE} · index not in the feed`};
  if (!['EARLY', 'PREOPEN', 'OPENING', 'SESSION', 'AUCTION', 'POSTAUCTION', 'CLOSED'].includes(phase?.id)) {
    return {value: null, text: `${NOT_AVAILABLE} · no session today`};
  }
  if (!t.foPreopen) return {value: null, text: `${NOT_AVAILABLE} · this schedule era has no F&O pre-open`};
  const from = t.foPreopen[1];
  if (phase.minutes < from) return {value: null, text: `Pre-open prices from about ${hmText(from)}`,
    detail: `Indicative F&O prices usually arrive from about ${hmText(from)}. The gap is shown after a current-day price arrives.`};
  const stamp = todayIst(row.timestamp, phase);
  if (!stamp || stamp.minutes < from) return {value: null, text: `${NOT_AVAILABLE} · no pre-open price received yet today`};
  const isIndicative = phase?.id === 'PREOPEN';
  const reference = isIndicative ? row.last : row.open;
  if (!isNum(reference) || n(reference) <= 0 || !isNum(row.previous_close) || n(row.previous_close) <= 0) {
    return {value: null, text: `${NOT_AVAILABLE} · open or previous close missing in the quote`};
  }
  const value = (n(reference) / n(row.previous_close) - 1) * 100;
  const digits = isIndicative || (value !== 0 && Math.abs(value) < 0.1) ? 3 : 2;
  return {value, text: `${isIndicative ? 'Indicative pre-open ' : ''}${signedPct(value, digits)} · as of ${istClockSeconds(row.timestamp)}`,
    basis: isIndicative ? 'indicative_preopen' : 'open'};
}

/** Preserve sub-0.01% movements that would otherwise display as 0.00% beside a nonzero point move. */
export function indexPercentChange(row) {
  if (row?.move_label?.startsWith('last session') && isNum(row.percent_change)) return n(row.percent_change);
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
      return {unavailable: `${NOT_AVAILABLE}: today's open is set when trading opens, so "vs open" starts then.`, rising: [], falling: []};
    }
    const withOpen = (items || []).filter(i => isNum(i.dayOpen) && n(i.dayOpen) > 0 && isNum(i.currentPrice));
    if (!withOpen.length) {
      return {unavailable: `${NOT_AVAILABLE}: no company quote carries today's open yet (the Kite quote read failed or is still loading).`, rising: [], falling: []};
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
  if (!b || !isNum(b.advances) || !isNum(b.declines)) return {main: NOT_AVAILABLE, sub: 'breadth not in the index feed'};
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

// ── my day (the Tracker's own day summary through the desk monitor) ─────────────────────────────────────────────
/** Your day from the Tracker's own day summary (fills basis); nothing is recomputed. */
export function yourDayView(monitor, monitorError = '') {
  // T-1981: the front door stripped the owner's trades from this read (not the owner): one plain line, no figures
  if (monitor?.private_to_owner) return {main: 'Private', sub: monitor.private_to_owner, private: true, contractItems: []};
  const day = monitor?.closed_today?.day;
  const contractItems = Array.isArray(monitor?.closed_today?.items) ? monitor.closed_today.items : [];
  if (!monitor) return {main: NOT_AVAILABLE, sub: monitorError || 'desk monitor unreadable'};
  if (!day) return {main: NOT_AVAILABLE, sub: monitor.active_reason || 'Trade Tracker day summary not available'};
  // T-2113: the net is the Tracker's ONE day net (realised + open P&L - charges paid today), never a sum of the closed
  // rows here (that left out the open legs: 28 Oct showed -2,472.37 for a -13,393.64 day)
  const dn = dayNetView(day);
  const net = dn.value != null ? signedDeskRupees(dn.value) : `${NOT_AVAILABLE}: ${dn.reason || 'day net not known'}`;
  const open = isNum(day.unrealised) ? `open ${signedDeskRupees(day.unrealised)} gross` : day.open_legs ? `open ${UNAVAILABLE_WORDS}` : `open ${signedDeskRupees(0)} gross`;
  // T-552: the same figures split for the KPI tiles (nothing recomputed)
  const openText = isNum(day.unrealised) ? signedDeskRupees(day.unrealised) : day.open_legs ? NOT_AVAILABLE : signedDeskRupees(0);
  const wins = contractItems.filter(item => isNum(item?.net_today) && n(item.net_today) > 0).length;
  const charges = dn.charges != null ? `charges ${signedDeskRupees(-dn.charges)}` : `charges ${UNAVAILABLE_WORDS}`;
  return {main: net, sub: `day net incl. open · ${open} · ${charges}${dn.label ? ` · ${dn.label}` : ''}`, tone: dir(dn.value),
    net: dn.value, dayNet: dn,
    partsText: `Day net ${net} = realised ${dn.realised != null ? signedDeskRupees(dn.realised) : NOT_AVAILABLE} + open ${dn.unrealised != null ? signedDeskRupees(dn.unrealised) : NOT_AVAILABLE} + ${charges} paid today (${dn.label || 'as of unknown'})`,
    wins: contractItems.length ? wins : null,
    open: isNum(day.unrealised) ? n(day.unrealised) : null, openText, trades: isNum(day.trades) ? n(day.trades) : null,
    contractItems, contractBasis: dn.basis, contractReason: dn.value == null ? dn.reason : null};
}

/** Previous day's high and low (to judge the gap) from the pre-market plan backdrop; its own reason when not held. */
export function prevDayRange(plan, symbol) {
  const b = plan?.backdrop?.indices?.[symbol];
  if (!b) return `${NOT_AVAILABLE} · pre-market plan unreadable`;
  if (isNum(b.pdh) && isNum(b.pdl)) return `high ${price(b.pdh)} · low ${price(b.pdl)}`;
  return `${NOT_AVAILABLE} · ${b.reasons?.pdh || b.reasons?.pdl || 'not held'}`;
}

/** Events today from the pre-market plan calendar block (config/event_calendar.yaml). */
export function eventsView(plan, error = '') {
  const cal = plan?.calendar;
  if (!cal) return {text: 'Events unavailable', detail: error || 'The pre-market calendar could not be read.', items: []};
  const items = Array.isArray(cal.events_today) ? cal.events_today : [];
  if (!items.length) {
    return {items, text: 'No market events listed for today', detail: `${cal.events_reason || 'No events are listed for today.'} The calendar does not include a last-updated date, so this is not a safety signal.`};
  }
  return {items, text: items.map(e => `${e.label}${(e.symbols || []).length ? ` (${e.symbols.join(', ')})` : ''}`).join(' · '),
    detail: 'Events listed in the pre-market calendar. Check each event and its linked symbols before making a decision.'};
}

// T-1402: the "To approve" card (inventory DASH-26 kept): the first ideas waiting on the Desk with the premium now vs
// their entry and the CHASE / DECIDE state from the risk gate. Decisions happen on the Desk; nothing is approved here.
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
export function toApprove(monitor, now) {
  if (!monitor) return {available: false, top: [], count: 0};
  const queue = monitor.queue?.items || [];
  const count = isNum(monitor.counts?.queue) ? n(monitor.counts.queue) : queue.length;
  const top = queue.slice(0, 4).map(item => ({key: item.event_id, name: itemName(item), facts: premiumFacts(item, now), segment: item.segment}));
  return {available: true, top, count, label: count > top.length ? `top ${top.length} of ${count}` : `${top.length}`, asOf: monitor.as_of || null};
}
