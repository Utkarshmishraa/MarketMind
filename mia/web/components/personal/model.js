import {ageLabel, istClock, istDate, istDateKey, istStamp, timestampAge} from '@/lib/ist-format';
// T-391 Personal trades: pure view-model. Every figure comes from the Trade Tracker personal payloads
// (/api/tracker/personal/positions?status=all, /api/tracker/personal/trades), GET /api/orchestrator/risk-day (T-400) and
// MIA's config (the Orchestrator's config/context answer, lib/config-context.js). Nothing here computes risk from assumptions: risk, trade R, charges and slip
// are the backend's numbers. The few sums and ratios below (points × quantity, a level's distance ÷ the entry risk) are
// arithmetic on those numbers, each labelled with its basis. A missing input is UNAVAILABLE or UNKNOWN, never 0.
// Decision support only: nothing here places, modifies or cancels an order.
import {
  DASH, IN, aggregatePnlContract, displayNameOf, fmtInt, fmtPrice, fmtRMultiple, fmtRupees, isNum, kiteDisplayName, kiteSymbol,
} from '@/lib/personal-trades';
import {positionPriceStatus} from './live-prices';
import {plainText} from './plain-basis';
import {marketSession} from '@/lib/trading-window';
import {misOfDay, specialSession} from '@/components/dashboard/schedule';
import carryWordsModule from '@/lib/carry-words.js';
import stopForce from '@/lib/stop-in-force.js';
import {formatNumber} from '@/lib/ui-core/intl-cache.js';
import {UNAVAILABLE, UNAVAILABLE_VALUE, UNKNOWN, UNKNOWN_VALUE, unavailableText} from '@/lib/missing-words';   // T-2050: the one stop of an open leg

const {carryWords} = carryWordsModule;

const num = v => (isNum(v) ? Number(v) : null);
const openPnlOf = p => num(p?.gross_since_entry);
const openPnlSnapshot = positions => {
  const open = positions.filter(p => p?.status === 'OPEN');
  const values = open.map(openPnlOf);
  return {value: values.every(v => v !== null) ? values.reduce((sum, v) => sum + v, 0) : null, count: open.length};
};
// T-1506: the words a trader reads for a missing figure: the one copy is lib/missing-words.js (T-1697), read here and
// passed on to this page's modules.
export {UNAVAILABLE, UNKNOWN, UNAVAILABLE_VALUE, UNKNOWN_VALUE, unavailableText};

// Backend fields this page needs and the Tracker does not send yet. Each is shown as "not available" where it applies;
// the ticket ids are for developers and never appear on screen (T-1506).
export const BACKEND_TICKETS = Object.freeze([
  {id: 'T-391.3', field: 'alert / Orchestrator idea link on a personal leg (idea id, alert time, idea entry, approval time)', where: 'steps 1, 2, 3, 5; chase check; chased-fill cost'},
  {id: 'T-391.BE1', field: 'per-fill list on each leg (time, side, qty, price, trade id)', where: 'step 6 fills table; partial-exit orders'},
  {id: 'T-391.BE2', field: 'nightly reconcile endpoint (Kite fills vs Console tradebook by trade id, qty, price; modelled charges vs contract note)', where: 'Reconcile block and strip state', owner: 'Reconcile with the contract note: not available yet'},
  {id: 'T-391.BE3', field: 'exit source on a closed leg (your order / broker MIS square-off) and the RMS charge in the net', where: 'fact "exit by broker square-off"'},
  {id: 'T-391.BE4', field: 'MAE / MFE and price after the exit on a closed leg', where: 'step 7'},
  {id: 'T-391.BE5', field: 'levels_at_entry on every leg (open view and closed history)', where: 'stop recorded at entry on open legs'},
  {id: 'T-391.BE6', field: 'sizing at entry (lots the cash allowed) stored with each closed leg', where: 'rule check "size within the lots the cash allowed"'},
]);
export const ticket = id => BACKEND_TICKETS.find(t => t.id === id);
/** A rule check's status code (KEPT / BROKEN / N/A / UNAVAILABLE) in words; the code stays the row's data-status. */
const CHECK_WORDS = {KEPT: 'Kept', BROKEN: 'Broken', 'N/A': 'Not judged', UNAVAILABLE: 'Not checked'};
export const checkWord = status => CHECK_WORDS[status] || status;

// ── Time ─────────────────────────────────────────────────────────────────────────────────────────────────────
export function istDay(v) {
  return istDateKey(v);
}
export function shortIstDay(v) {
  return istDate(v) || null;
}
/** T-2228 (live 29 Oct, RELIANCE NOV 1200 CE: a leg carried from 28 Oct said "opened 09:27"): when an open leg was
 * opened, naming the carry; today's leg keeps its time only. '' when nothing is known. */
export function openedWords(p = {}, now = Date.now()) {
  if (!p.opened_at) return p.carried ? 'carried from an earlier session' : '';
  const day = istDay(p.opened_at);
  if (p.carried || (day && day !== istDay(now))) return `carried from ${shortIstDay(p.opened_at) || 'an earlier session'} (opened ${istHM(p.opened_at) || DASH} that day)`;
  return `opened ${istHM(p.opened_at) || DASH}`;
}
export function istHM(v) {
  return istClock(v) || null;
}
export function istHMS(v) {
  return istClock(v, true) || null;
}
/** Epoch ms of HH:MM IST on the IST day of `ref`. */
export function atIst(hm, ref) {
  const day = istDay(ref);
  if (!day || !/^\d{2}:\d{2}$/.test(String(hm || ''))) return null;
  return Date.parse(`${day}T${hm}:00+05:30`);
}
const minutesBetween = (a, b) => {
  const x = typeof a === 'number' ? a : Date.parse(a), y = typeof b === 'number' ? b : Date.parse(b);
  return Number.isFinite(x) && Number.isFinite(y) ? Math.round((y - x) / 60000) : null;
};
export const ageText = (seconds, now = Date.now()) => isNum(seconds) ? ageLabel(Number(seconds), Number(now)) : DASH;

// ── R label: only "trade R", a trade's OWN risk at its entry stop; no account unit (T-882 / T-885), a bare R never appears ──
/** A multiple of the trade's own risk (from the stop recorded at entry). */
export function fmtTradeR(v) { return isNum(v) ? `${fmtRMultiple(v)} trade R` : `trade R ${UNKNOWN}`; }

// ── Events ─────────────────────────────────────────────────────────────────────────────────────────────────────
/** Event objects ({type, at, price, message}); the closed-trades endpoint sends type names only (no time). */
export function eventsOf(p = {}) {
  return (Array.isArray(p.events) ? p.events : []).filter(e => e && typeof e === 'object' && e.type);
}
export const firstEvent = (p, type) => eventsOf(p).filter(e => e.type === type).sort((a, b) => Date.parse(a.at) - Date.parse(b.at))[0] || null;
export const hasEventType = (p, type) => (Array.isArray(p.events) ? p.events : []).some(e => (typeof e === 'string' ? e : e?.type) === type);

// ── Stops ──────────────────────────────────────────────────────────────────────────────────────────────────────
const sideSign = p => (String(p.side || '').toUpperCase() === 'SELL' || num(p.quantity) < 0 ? -1 : 1);

/**
 * The stop trade R is measured from: the stop recorded at entry. The MIA rule stop at entry is preferred (as the Tracker
 * does); otherwise your own FIRST stop. A later move never changes it (T-400, trader review must-fix 2).
 */
export function entryStopOf(p = {}) {
  if (p.status === 'CLOSED' || p.exit_at !== undefined) {
    if (!isNum(p.stop)) return {stop: null, source: null, at: null};
    const user = p.stop_source === 'USER_AT_ENTRY' || p.stop_source === 'USER';
    return {stop: Number(p.stop), source: user ? 'USER' : 'MIA_RULE', at: user ? p.user_plan?.initial_set_at || p.user_plan?.set_at || null : p.entry_at || null};
  }
  const lv = p.levels || {};
  if (lv.status === 'AVAILABLE' && isNum(lv.stop)) return {stop: Number(lv.stop), source: 'MIA_RULE', at: p.opened_at || null};
  const plan = p.user_plan || {};
  const first = num(plan.initial_stop) ?? num(plan.stop);
  return first == null ? {stop: null, source: null, at: null} : {stop: first, source: 'USER', at: plan.initial_set_at || plan.set_at || null};
}
// T-2050: USER_PLAN is the Tracker's name for your own plan stop (stop_in_force); it read 'no stop' before
export const stopSourceWord = s => (s === 'MIA_RULE' ? 'MIA rule stop' : s === 'BROKER_GTT' ? 'your broker GTT stop' : s === 'USER_PLAN' || s === 'USER' || s === 'USER_AT_ENTRY' ? 'your stop' : 'no stop');

/** Stop moves as facts: your moves (user_plan.moves, USER_STOP_MOVED) and the MIA trail (TRAIL_MOVED). Never change R. */
export function stopMoves(p = {}) {
  const mine = (p.user_plan?.moves || (Array.isArray(p.user_stop_moves) ? p.user_stop_moves : [])).map(m => ({who: 'you', from: num(m.from), to: num(m.to), at: m.at}));
  const trail = eventsOf(p).filter(e => e.type === 'TRAIL_MOVED').map(e => ({who: 'MIA trail', from: null, to: num(e.price), at: e.at, message: e.message}));
  return [...mine, ...trail].sort((a, b) => (Date.parse(a.at) || 0) - (Date.parse(b.at) || 0));
}

/**
 * T-1529: THE ₹ of a level measured from the entry for a size (one lot = the exchange lot size, or the whole quantity),
 * signed by the side (`sign` -1 for a sell); null when the level, the entry or the size is unknown. The Trades levels
 * (levelMeasure) and the price ladder (plain.js priceLadder) both use it, never a copy of their own.
 */
export function moneyFromEntry(level, entry, size, sign = 1) {
  return !isNum(level) || !isNum(entry) || !isNum(size) ? null : sign * (Number(level) - Number(entry)) * Number(size);
}

/** Points, ₹ per lot and trade R of a level measured from the entry (trade R = points ÷ the entry risk in points). */
export function levelMeasure(level, p = {}) {
  const entry = num(p.anchor_entry) ?? num(p.avg_price) ?? num(p.entry_price);
  const {stop} = entryStopOf(p);
  if (!isNum(level) || entry == null) return {value: num(level), entry, pts: null, perLot: null, tradeR: null};
  const pts = sideSign(p) * (Number(level) - entry);
  const risk = stop == null ? null : Math.abs(entry - stop);
  return {value: Number(level), entry, pts, perLot: moneyFromEntry(level, entry, num(p.lot_size), sideSign(p)), tradeR: risk ? pts / risk : null};
}

/** MIA rule levels for this position (not an idea), in points, ₹/lot and trade R; UNAVAILABLE with the Tracker's reason. */
export function ruleLevels(p = {}) {
  const lv = p.levels || (p.levels_at_entry ? {...p.levels_at_entry, status: 'AVAILABLE'} : null);
  if (!lv || lv.status !== 'AVAILABLE' || !isNum(lv.stop)) {
    const why = (lv?.reasons || []).filter(Boolean).slice(0, 2).join('; ') || (lv ? 'the Orchestrator levels request failed' : 'no levels were requested for this leg');
    return {available: false, reason: why, rows: []};
  }
  const targets = Array.isArray(lv.targets) ? lv.targets : [];
  // T-2050 (live 29 Oct, RELIANCE NOV 1200 CE: Trades "MIA's rule stop ₹33.90" beside "Stop 38.15 (MIA rule)"): an OPEN
  // leg's stop here is THE stop in force (lib/stop-in-force.js, the Tracker's level_sources.in_force), the same as the
  // Desk and the Chart; a tighter MIA trail is its labelled second line. The MIA stop recorded at entry (33.90 there) is
  // the "Stop at entry" of trade R (entryStopOf), never a second "rule stop". Closed legs keep their levels at entry.
  const force = p.status === 'OPEN' ? stopForce.stopInForce(p) : null;
  const rows = force?.known
    ? [...(force.stop !== null ? [{key: 'stop', label: `Stop in force (${force.word || 'source unknown'})`, ...levelMeasure(force.stop, p)}] : []),
      ...(force.trail ? [{key: 'trail', label: `${force.trail.word} (not in force)`, ...levelMeasure(force.trail.stop, p)}] : [])]
    : [{key: 'stop', label: 'Stop (MIA rule)', ...levelMeasure(lv.stop, p)},
      ...(isNum(lv.trailing_stop) ? [{key: 'trail', label: 'Trail (MIA rule, now)', ...levelMeasure(lv.trailing_stop, p)}] : [])];
  targets.slice(0, 3).forEach((t, i) => rows.push({key: `t${i + 1}`, label: `T${i + 1}`, ...levelMeasure(t, p)}));
  const stopText = !force?.known ? `MIA's rule stop ₹${fmtPrice(lv.stop)}`
    : force.stop === null ? 'No stop in force' : `Stop in force ₹${fmtPrice(force.stop)} (${force.word || 'source unknown'})`;
  return {available: true, rows, stopText, invalidation: num(lv.underlying_invalidation), method: lv.method || null,
    configVersion: lv.config_version || null, underlying: p.underlying || null};
}

// ── Open-leg facts ─────────────────────────────────────────────────────────────────────────────────────────────
/** Partial exit on an open leg: held lots of the most lots, realised (gross, its charges, net) and open (gross). */
export function partialExit(p = {}) {
  const lot = num(p.lot_size), qty = num(p.quantity) == null ? null : Math.abs(Number(p.quantity)), max = num(p.max_quantity);
  const realised = num(p.realised);
  if (p.status !== 'OPEN' || ((max == null || qty == null || max <= qty) && !realised)) return null;
  const charges = num(p.risk_inputs?.partial_exit_charges);
  const held = lot && qty != null ? qty / lot : null, most = lot && max != null ? max / lot : null;
  const net = realised != null && charges != null ? realised - charges : null;
  const open = num(p.unrealised) ?? num(p.pnl);
  const heldText = held != null && most != null ? `held ${fmtInt(held)} of ${fmtInt(most)} lot${most === 1 ? '' : 's'}`
    : qty != null && max != null ? `held qty ${fmtInt(qty)} of ${fmtInt(max)}` : `held ${UNKNOWN}`;
  const realisedText = net != null ? `realised ${fmtRupees(net)} net` : realised != null ? `realised ${fmtRupees(realised)} gross (exit charges ${UNKNOWN})` : `realised ${UNKNOWN}`;
  return {held, most, realisedGross: realised, charges, realisedNet: net, openGross: open,
    text: `${heldText} · ${realisedText} · open ${fmtRupees(open)} gross`,
    chargesNote: charges != null ? `partial-exit charges ${fmtRupees(charges, {signed: false})} (₹20 + GST brokerage per exit order, costs.yaml)` : null};
}

/** Stop reached on an open leg NOW (T-2219: lib/stop-in-force.js stopReachedNow, the one rule; an old hit the price has
 *  recovered from is not reached): how far past the stop, the damage, the time since, qty still to exit. */
export function stopReached(p = {}, now = Date.now()) {
  if (p.status !== 'OPEN') return null;
  const today = istDay(now);
  const state = stopForce.stopReachedNow(p, {sameSession: at => Boolean(today) && istDay(at) === today});
  if (!state.reached) return null;
  const {stop, ltp, hit} = state, qty = num(p.quantity) == null ? null : Math.abs(Number(p.quantity));
  const pts = stop != null && ltp != null ? Math.max(0, sideSign(p) * (stop - ltp)) : null;
  return {pts, rupees: pts != null && qty != null ? pts * qty : null, tradeR: num(p.risk_now?.r_multiple_now), since: hit?.at || null, qty,
    option: isOption(p)};
}

/** "Past the stop 1.60 pts · ₹48.00 · −1.07 trade R · since 11:41 · qty to exit 30 · exit is a limit order (no SL-M on options)". */
export function stopReachedText(s) {
  if (!s) return null;
  return [
    s.pts == null ? `past the stop ${UNKNOWN}` : `past the stop ${IN(s.pts)} pts`,
    s.rupees == null ? null : fmtRupees(s.rupees, {signed: false}),
    isNum(s.tradeR) ? fmtTradeR(s.tradeR) : null,
    s.since ? `since ${istHM(s.since)}` : null,
    s.qty == null ? null : `qty to exit ${fmtInt(s.qty)}`,
    s.option ? 'exit is a limit order (no SL-M on options)' : null,
  ].filter(Boolean).join(' · ');
}

/**
 * Time states from the Tracker's time_facts (times from early_exit.yaml, broker_rules.yaml, session_schedule.yaml):
 * plan exit 15:15 (CRITICAL TIME EXIT once passed, ACTION inside the reminder window), Zerodha MIS square-off (MIS only)
 * and the F&O close. Minutes are counted from `now` against the payload's clock times.
 */
export function timeState(p = {}, now = Date.now(), config = {}) {
  const t = p.time_facts;
  if (!t || p.status !== 'OPEN') return null;
  const planAt = t.plan_exit_at ? Date.parse(t.plan_exit_at) : null;
  const toPlan = Number.isFinite(planAt) ? Math.round((planAt - now) / 60000) : null;
  const misAt = t.mis_square_off_at ? atIst(t.mis_square_off_at, now) : null;
  const foAt = t.fo_close_at ? atIst(t.fo_close_at, now) : null;
  const before = num(t.minutes_before) ?? num(config?.facts?.planExitReminderMin);
  const parts = [];
  // T-2100: a carried plan (NRML / CNC, expiry after today) has no plan exit; the Tracker says so (plan_exit_applies)
  const carry = carryWords(t);
  if (carry) parts.push(carry.noPlanExit);
  else parts.push(t.plan_exit_at ? `plan exit ${istHM(t.plan_exit_at)}` : unavailableText(t.unavailable?.plan_exit || 'plan exit time not readable'));
  if (t.mis_applies === true && t.mis_square_off_at) parts.push(`Zerodha MIS square-off ${t.mis_square_off_at} (MIS only)`);
  else if (t.mis_applies === false) parts.push(t.mis_note ? plainText(t.mis_note) : `${p.product}: not auto squared off`);
  else parts.push(`product ${UNKNOWN}: the MIS square-off applies to MIS only`);
  parts.push(t.fo_close_at ? `F&O close ${t.fo_close_at}` : unavailableText(t.unavailable?.fo_close || 'F&O close not in the session schedule'));
  let tier = null, word = null;
  if (toPlan != null && toPlan <= 0) { tier = 'critical'; word = 'TIME EXIT'; }
  else if (toPlan != null && before != null && toPlan <= before) { tier = 'action'; word = `PLAN EXIT IN ${toPlan} MIN`; }
  const charge = t.auto_square_off_charge;
  return {
    tier, word, toPlan, line: parts.join(' · '), carry,
    misMinutes: misAt == null ? null : Math.round((misAt - now) / 60000),
    foMinutes: foAt == null ? null : Math.round((foAt - now) / 60000),
    expiresToday: t.expires_today === true, expiryNote: t.expiry_note || null, dte: num(t.dte_trading),
    squareOffCharge: t.mis_applies === true && charge && isNum(charge.rupees_per_order)
      ? `RMS square-off charge ₹${charge.rupees_per_order} + ${charge.gst_pct ?? DASH}% GST per order (broker_rules.yaml), not in costs.yaml: net may be incomplete if the broker squares it off` : null,
  };
}

/** Stock options carry the physical-settlement note on expiry day (index options are cash settled). */
export function physicalSettlementNote(p = {}, config = {}) {
  const indices = config?.facts?.banExempt;
  if (!['CE', 'PE'].includes(String(p.option_type || '').toUpperCase())) return null;
  if (!Array.isArray(indices)) return `${UNAVAILABLE_VALUE}: the index list (risk settings: indices exempt from the ban) is not readable, so physical settlement cannot be ruled out`;
  if (indices.includes(String(p.underlying || '').toUpperCase())) return null;
  return 'Stock option: physically settled if held in the money at expiry (R-16)';
}

// ── market session (owner 17 Oct: "STALE · fills synced 11:08" on a Saturday) ────────────────────────────────────
// marketSession lives in lib/trading-window.js (T-913: the one client answer to "is the session running", shared by
// Personal trades, the header and Portfolio); re-exported here for this page's callers.
export {marketSession};

// ── Strip ──────────────────────────────────────────────────────────────────────────────────────────────────────
/**
 * The day's figures. Risk and realised net come from the Orchestrator risk-day response (T-400). `market` =
 * marketSession(config, now): outside a session the fills are as of the last read and never STALE.
 */
export function stripFigures({day, positions, riskDay, riskDayError, sync, asOf, now = Date.now(), staleSeconds, market = null} = {}) {
  // the last SUCCESSFUL Kite read (a failed read also stamps last_sync_at, which would hide the real age)
  // last_sync_at is only a fallback for an older Tracker that does not send last_ok_sync_at at all; when the key is
  // present but null (no successful read since a restart) there is no age to show.
  const lastSync = (sync && 'last_ok_sync_at' in sync) ? (sync.last_ok_sync_at || null) : (sync?.last_sync_at || null);
  const reading = timestampAge(lastSync, now);
  const age = reading.seconds;
  const marketClosed = Boolean(market?.closed);
  const stale = !marketClosed && isNum(age) && isNum(staleSeconds) && age > Number(staleSeconds);
  const out = {lastSync, age, stale, marketClosed, marketTitle: market?.title || '', asOf, ...(reading.title ? {ageTitle: reading.title} : {})};
  const dayKey = new Date(Number(now) + 330 * 60_000).toISOString().slice(0, 10);
  const closedToday = (Array.isArray(positions) ? positions : []).filter(p => {
    if (p?.status !== 'CLOSED') return false;
    const at = Date.parse(p.exit_at || p.closed_at);
    return Number.isFinite(at) && new Date(at + 330 * 60_000).toISOString().slice(0, 10) === dayKey;
  });
  // T-2260 (owner 29 Oct: "I am seeing 19603 as my P&L ... the values are wrong"): the closed legs on the day net's
  // basis (each leg from its own entry / average price, Kite's positions P&L: gross_since_entry) minus the charges paid
  // today (charges_today), so these tiles agree with "My day, net"; the previous-close figures (pnl_today / net_today)
  // are not shown here
  const todayGross = aggregatePnlContract(closedToday, 'gross_since_entry');
  const todayCharges = aggregatePnlContract(closedToday, 'charges_today');
  const netValue = todayGross.value != null && todayCharges.value != null
    ? Math.round((todayGross.value - todayCharges.value + Number.EPSILON) * 100) / 100 : null;
  const netReason = todayGross.value == null ? todayGross.reason : todayCharges.reason;
  const noClosedToday = closedToday.length === 0;
  out.realised = {value: netValue, label: 'Realised today', sub: netValue == null
    ? (noClosedToday ? 'No trades closed today' : `net not available: ${plainText(netReason)}`) : 'since entry (your average price) − charges paid today'};
  out.gross = {value: todayGross.value, sub: todayGross.value == null
    ? (noClosedToday ? '' : unavailableText(plainText(todayGross.reason))) : 'since entry (your average price), before charges'};
  out.charges = {value: todayCharges.value,
    sub: todayCharges.value == null ? (noClosedToday ? '' : unavailableText(plainText(todayCharges.reason))) : plainText(todayCharges.basis) || 'Tracker charges_today contract'};
  const openSnapshot = Array.isArray(positions) ? openPnlSnapshot(positions) : null;
  out.open = openSnapshot
    ? {...openSnapshot, sub: 'gross · open trade rows'}
    : {value: day?.day_net?.open_gross ?? null, count: day?.open_legs ?? null, sub: 'gross · Tracker day net'};   // T-2260
  out.trades = {value: day?.entries_today ?? null, sub: 'count only'};
  out.discipline = dayDiscipline(day);
  out.risk = stopRisk({riskDay, riskDayError});
  out.cash = cashLine(riskDay, riskDayError, now);
  return out;
}

/** T-837 (owner 16 Oct): the Kite account cash from risk-day (read-only margins), with its age; UNAVAILABLE with why. */
export function cashLine(riskDay, riskDayError, now = Date.now()) {
  const a = riskDay?.account;
  if (!riskDay) return {value: null, text: `Kite cash ${UNAVAILABLE}: ${riskDayError ? `risk-day ${riskDayError}` : 'not read yet'}`};
  if (!a) return {value: null, text: `Kite cash ${UNAVAILABLE}: risk-day sent no account block (older Orchestrator)`};
  if (!isNum(a.live_cash)) return {value: null, text: `Kite cash ${UNAVAILABLE}: ${a.unavailable || 'unknown'}`};
  const age = a.live_cash_as_of ? timestampAge(a.live_cash_as_of, now).seconds : null;
  const start = isNum(a.opening_balance) ? ` · day start ${fmtRupees(a.opening_balance, {signed: false})}` : '';
  return {value: Number(a.live_cash),
    text: `Kite cash ${fmtRupees(a.live_cash, {signed: false})} · read ${age === null ? 'time unknown' : `${ageText(age, now)}${age < 86400 ? ' ago' : ''}`}${start}`};
}

/**
 * User decision 8 Oct 2026 (second risk opinion §3): two plain facts from the Tracker day block, no threshold, nothing
 * blocked (D-006). giveBack: today's peak realised net (closed legs, exit order, net of charges) and how much of it has
 * been given back since, in ₹. entries: legs opened today, a count only (no personal limit since T-882). Missing
 * inputs say so in words.
 */
export function dayDiscipline(day) {
  const d = day || null;
  const peak = num(d?.peak_realised_net), given = num(d?.given_back_from_peak);
  const at = d?.peak_realised_net_at ? istHM(d.peak_realised_net_at) : null;
  const basis = d?.give_back_basis || "today's closed legs, exit order, net of charges";
  let giveBack;
  if (peak === null || given === null) {
    giveBack = {state: 'unavailable', value: null, text: UNAVAILABLE_VALUE, sub: d?.give_back_reason || 'the Tracker day block has no give-back figures', basis};
  } else {
    const pct = num(d.given_back_pct_of_peak);
    giveBack = {state: 'ok', value: given, peak, at, pct,
      text: fmtRupees(given, {signed: false}),
      sub: `from peak ${fmtRupees(peak)}${at ? ` at ${at}` : ' (start of day)'}${pct !== null ? ` · ${IN(pct, 1)}% of the peak` : ''} · net, closed legs`,
      basis};
  }
  const a = d?.entries_advisory || null;
  const entriesFact = {value: num(d?.entries_today), sub: 'legs opened today',
    basis: a?.basis || 'entry = a leg opened today (first fill); carried legs are not entries',
    history: a?.history?.basis || null};
  return {giveBack, entries: entriesFact, keepGains: {
    current: peak !== null && given !== null ? peak - given : null,
    kept: peak !== null && given !== null ? Math.max(0, peak - given) : null,
    entriesSincePeak: num(d?.entries_since_peak),
    minutesSinceLastExit: num(d?.minutes_since_last_exit),
    reentryRecord: d?.reentry_record && typeof d.reentry_record === 'object' ? d.reentry_record : null,
    gaveBackDays: Array.isArray(d?.gave_back_days) ? d.gave_back_days : [],
  }};
}

/** "Loss if every stop fills" from risk-day: a number, or UNAVAILABLE naming the leg without a stop, with the known floor. */
export function stopRisk({riskDay, riskDayError} = {}) {
  if (!riskDay) return {state: 'unavailable', value: null, text: unavailableText(riskDayError ? `risk-day ${riskDayError}` : 'risk-day not read yet')};
  const legs = Array.isArray(riskDay.legs) ? riskDay.legs : [];
  const known = legs.filter(l => isNum(l.pnl_at_stop));
  const floor = known.length ? known.reduce((s, l) => s + Math.max(0, -Number(l.pnl_at_stop)), 0) : null;
  const missing = legs.filter(l => !isNum(l.pnl_at_stop));
  if (!isNum(riskDay.open_risk)) {
    const reason = riskDay.unavailable?.used || missing.map(l => l.reason).filter(Boolean)[0] || 'an input is unknown';
    return {state: 'unavailable', value: null, floor, missing: missing.map(l => l.name), reason,
      text: unavailableText(reason), floorText: floor != null ? `at least ${fmtRupees(floor, {signed: false})} from entry on the legs with a stop` : null,
      noAlert: missing.some(l => /no stop/.test(String(l.reason || ''))) ? 'no stop alert can fire on a leg without a stop' : null};
  }
  return {state: 'ok', value: riskDay.open_risk,
    text: fmtRupees(riskDay.open_risk, {signed: false}),
    sub: 'from entry to each current stop, charges and slippage included'};
}

// ── Lanes, rows, filters ───────────────────────────────────────────────────────────────────────────────────────
/** Live open legs first; closed and expired legs are kept in History. */
export function buildLanes({positions, trades, now = Date.now()} = {}) {
  const today = istDay(now);
  const items = Array.isArray(positions?.items) ? positions.items : [];
  const byId = Object.fromEntries(items.map(p => [p.id, p]));
  const openSort = (a, b) => (Date.parse(b.p.opened_at || b.p.entry_at) || 0) - (Date.parse(a.p.opened_at || a.p.entry_at) || 0);
  const open = items.filter(p => String(p.status || '').toUpperCase() === 'OPEN').map(p => ({id: p.id, kind: 'open', p})).sort(openSort);
  const closedRows = (Array.isArray(trades?.items) ? trades.items : []).filter(t => String(t?.status || 'CLOSED').toUpperCase() !== 'OPEN').map(t => {
    const live = byId[t.id];
    return {id: t.id, kind: 'closed', p: live ? {...t, events: live.events, time_facts: live.time_facts} : t};
  });
  // a leg closed today that the trades read has not returned yet still shows (from the positions read)
  for (const p of items.filter(i => i.status === 'CLOSED' && istDay(i.closed_at) === today)) {
    if (closedRows.some(r => r.id === p.id)) continue;
    const {stop, source} = entryStopOf(p);   // the open-view rule: MIA rule stop at entry, else your first stop
    closedRows.push({id: p.id, kind: 'closed', p: {...p, exit_at: p.closed_at, entry_at: p.opened_at, entry_price: p.entry_price ?? p.avg_price,
      gross_pnl: p.realised, stop, stop_source: source === 'USER' ? 'USER_AT_ENTRY' : source, net_pnl: null,
      net_pnl_reason: 'the closed-trades read has not returned this leg yet'}});
  }
  const exitAt = row => row.p.exit_at || row.p.closed_at || row.p.expired_at;
  const sortExit = (a, b) => (Date.parse(exitAt(b)) || 0) - (Date.parse(exitAt(a)) || 0);
  return {
    carried: open.filter(r => r.p.carried),
    open: open.filter(r => !r.p.carried),
    closedToday: closedRows.filter(r => istDay(exitAt(r)) === today).sort(sortExit),
    earlier: closedRows.filter(r => istDay(exitAt(r)) !== today).sort(sortExit),
  };
}

/** A failed Kite read must not look like a confirmed empty account. Keep cached rows visible and explain when the list
 * cannot currently confirm the broker's open positions. Never surface the upstream exception text in the UI. */
export function positionSyncNotice(sync) {
  if (String(sync?.last_sync_status || '').toUpperCase() !== 'DEGRADED') return null;
  if (sync?.last_ok_sync_at) {
    return 'Kite positions sync is degraded. Showing the last successfully read rows; reconnect Kite in Settings if this continues.';
  }
  return 'Kite has not completed a successful positions read. An empty list does not confirm that no trades are open. Reconnect Kite in Settings, then use Sync now.';
}

export const allRows = lanes => [...lanes.open, ...lanes.carried].sort((a, b) => (Date.parse(b.p.opened_at || b.p.entry_at) || 0) - (Date.parse(a.p.opened_at || a.p.entry_at) || 0))
  .concat(lanes.closedToday, lanes.earlier);
/**
 * T-541: the folded "Closed (n) · net ₹x" header. Net is the sum of the trades' net after charges; trades without a net
 * are counted and named, never added as zero.
 */
export function closedSummary(rows = []) {
  const nets = rows.map(r => r?.p?.net_since_entry).filter(isNum).map(Number);
  const unknown = rows.length - nets.length;
  const net = nets.length ? nets.reduce((a, b) => a + b, 0) : null;
  const text = rows.length === 0 ? 'none' : net == null ? `net ${UNKNOWN}` : `net ${fmtRupees(net)}${unknown ? ` · ${fmtInt(unknown)} net ${UNKNOWN}` : ''}`;
  return {count: rows.length, net, unknown, text,
    title: unknown ? `${fmtInt(unknown)} closed trade(s) have no net after charges yet; they are not added as zero` : 'Sum of Tracker net_since_entry contract values for the listed closed trades'};
}
export const CLOSED_OPEN_KEY = 'mia.personalTradesV2.closedOpen';
/** The remembered expanded state of the closed group: true / false, or null when the user never chose (try/catch: storage may be blocked). */
export function readClosedOpen() {
  try { const v = window.localStorage.getItem(CLOSED_OPEN_KEY); return v === 'true' ? true : v === 'false' ? false : null; } catch { return null; }
}
export function writeClosedOpen(v) {
  try { window.localStorage.setItem(CLOSED_OPEN_KEY, v ? 'true' : 'false'); } catch { /* storage blocked: the choice lasts this visit */ }
}
/**
 * T-607 (user 9 Oct: the page is cut at the bottom on the 125%-scaled laptop): the summary band folds to one line. Open
 * by default; the user's choice is remembered in this browser (a UI preference only; storage may be blocked).
 */
export const BAND_OPEN_KEY = 'mia.personalTradesV2.bandOpen';
export function readBandOpen(storage) {
  try { const v = (storage ?? window.localStorage).getItem(BAND_OPEN_KEY); return v === 'false' ? false : true; } catch { return true; }
}
export function writeBandOpen(v, storage) {
  try { (storage ?? window.localStorage).setItem(BAND_OPEN_KEY, v ? 'true' : 'false'); } catch { /* storage blocked: the choice lasts this visit */ }
}
/**
 * The folded band's one line: the four figures a trader checks first, each with its word. Every warning the open band
 * shows stays here as a word (STALE fills, loss-at-stops UNAVAILABLE), so folding never hides one. Returns {parts: [{key, label, value, tone?}], warn: boolean, title}.
 */
export function bandLine(strip, {afterClose = false} = {}) {
  if (!strip) return {parts: [], warn: false, title: ''};
  const r = strip.risk || {};
  const stale = Boolean(strip.stale) && !afterClose && !strip.marketClosed;
  const tone = v => (!isNum(v) || Number(v) === 0 ? undefined : Number(v) > 0 ? 'up' : 'down');
  const parts = [
    {key: 'realised', label: strip.realised?.label || 'Realised today',
      value: `${fmtRupees(strip.realised?.value)}${strip.realised?.sub === 'No trades closed today' ? ` · ${strip.realised.sub}` : ''}`, tone: tone(strip.realised?.value)},
    {key: 'open', label: 'Open P&L', value: `${fmtRupees(strip.open?.value)}${stale ? ' · fills STALE' : ''}`, tone: stale ? 'act' : tone(strip.open?.value)},
    {key: 'risk', label: 'Loss if every stop fills', value: r.state === 'ok' ? r.text : UNAVAILABLE_VALUE, tone: r.state === 'unavailable' ? 'act' : undefined},
    {key: 'trades', label: 'Trades today', value: fmtInt(strip.trades?.value)},
  ];
  const warn = parts.some(p => p.tone === 'act');
  return {parts, warn, title: parts.map(p => `${p.label} ${p.value}`).join(' · ')};
}
/** Select the newest open trade by default; historical rows require an explicit user choice. */
export const defaultRow = lanes => allRows(lanes).find(row => row.kind === 'open') || null;

export const noStop = row => (row.kind === 'open' ? !isNum(row.p.risk_now?.stop) : !isNum(row.p.stop));
export function matchesFilter(row, filter, ctx = {}) {
  if (filter === 'open') return row.kind === 'open';
  if (filter === 'closed') return row.kind === 'closed';
  if (filter === 'nostop') return noStop(row);
  if (filter === 'broken') return row.kind === 'closed' && closedReview(row.p).broken.length > 0;
  return true;
}
export const FILTERS = [['all', 'All'], ['open', 'Open'], ['closed', 'Closed'], ['broken', 'Rule broken'], ['nostop', 'No stop']];

/** The chip and its tier for a row (words, never colour alone). */
export function rowChip(row, ctx = {}) {
  const p = row.p;
  if (row.kind === 'open') {
    if (stopReached(p, ctx.now)) return {word: 'STOP REACHED', tier: 'critical', why: 'stopReached'};
    const ts = timeState(p, ctx.now, ctx.config);
    if (ts?.tier === 'critical') return {word: 'TIME EXIT', tier: 'critical', why: 'timeExit'};
    if (!isNum(p.risk_now?.stop)) return {word: 'NO STOP', tier: 'action', why: 'noStop'};
    if (ts?.expiresToday) return {word: 'EXPIRES TODAY', tier: 'action', why: 'expires'};
    if (ts?.tier === 'action') return {word: ts.word, tier: 'action', why: 'planExit'};
    if (hasEventType(p, 'EARLY_EXIT_WARNING') || hasEventType(p, 'EARLY_EXIT')) return {word: 'EARLY EXIT', tier: 'action', why: 'earlyExit'};
    return {word: 'OPEN · STOP SET', tier: 'info', why: 'stopSet'};
  }
  // T-2389: shares sold from your holdings are a closed sale, not a trade with a stop or rules to review
  if (isHoldingsSale(p)) return {word: 'SOLD FROM HOLDINGS', tier: 'info', why: 'holdingsSale'};
  if (!isNum(p.stop)) return {word: 'NO STOP', tier: 'action', why: 'noStopClosed'};
  const review = closedReview(p);
  if (!review.available) return {word: 'NOT REVIEWED', tier: 'info', why: 'notReviewed'};
  if (review.broken.length) return {word: 'RULE BROKEN', tier: 'decide', why: 'ruleBroken'};
  return {word: 'KEPT RULES', tier: 'ok', why: 'keptRules'};
}

/** T-2389: the Tracker's close kind for shares sold from the account's holdings (entry = the holding's average). */
export const isHoldingsSale = (p = {}) => p.close_kind === 'SOLD_FROM_HOLDINGS';

/** An option leg (CE / PE): its price is the PREMIUM, not the underlying (T-529 V5). */
export const isOption = (p = {}) => String(p.kind || '').toUpperCase() === 'OPTION' || ['CE', 'PE'].includes(String(p.option_type || '').toUpperCase());

/** Underlying quote for an option leg; its age and source come only from Tracker metadata. */
export function underlyingLine(p = {}, now = Date.now()) {
  const name = p.underlying || 'Underlying';
  const spot = num(p.underlying_ltp);
  if (spot == null) {
    const reason = p.underlying_reason || 'Tracker did not return an underlying quote for this leg';
    const shortReason = reason === 'Signal Engine quote has not been captured' ? 'quote not captured' : reason;
    return {text: `${name} spot not available · ${shortReason}`, listText: 'Spot not available · quote missing', title: `${name} spot not available: ${reason}`};
  }
  const stamp = p.underlying_as_of ? Date.parse(p.underlying_as_of) : NaN;
  const reading = timestampAge(p.underlying_as_of, Number(now));
  const seconds = reading.seconds;
  const age = seconds == null ? 'age not known' : `${ageText(seconds, Number(now))}${seconds < 86400 ? ' ago' : ''}`;
  const shortAge = reading.title ? '0 s' : seconds == null ? 'age —' : ageText(seconds, Number(now));
  const source = p.underlying_source || 'source not known';
  const timestamp = Number.isFinite(stamp) ? istStamp(stamp, true) : 'timestamp unavailable';
  const ageReason = seconds == null ? ` · ${p.underlying_reason || 'Tracker supplied no underlying_as_of timestamp'}` : '';
  return {text: `${name} spot ₹${fmtPrice(spot)} · ${age}`, listText: `Spot ₹${fmtPrice(spot)} · ${shortAge}`, title: reading.title || `${name} spot: underlying price, not the option premium · ${source} · ${timestamp}${ageReason}`};
}

/**
 * T-532 (T-529 V3): the levels column of an open row, details left / levels right: average entry, current stop, T1 and
 * trade R now. A missing value says why in its title, never a zero.
 */
export function openRowLevels(p = {}) {
  const rule = Array.isArray(p.levels?.targets) ? p.levels.targets.find(isNum) : null;
  const broker = p.broker_gtt?.status === 'AVAILABLE' ? (p.broker_gtt.triggers || []).find(t => t.label === 'TARGET_TRIGGER' && t.covers_position) : null;
  const t1 = broker?.trigger ?? rule;
  // T-2050: the Stop is the one stop IN FORCE (the Tracker's level_sources.in_force / risk_now: your plan > your GTT > MIA
  // rule), with its source; a tighter MIA trail is its own labelled item, never the stop (26 Oct: GTT 120 vs trail 150.60)
  const force = stopForce.stopInForce(p);
  const stop = num(force.stop), r = num(p.risk_now?.r_multiple_now);
  const lvWhy = p.levels?.status && p.levels.status !== 'AVAILABLE' ? `MIA rule levels ${UNAVAILABLE}` : 'no MIA rule target';
  return [
    {key: 'avg', label: 'Avg', value: isNum(p.avg_price) ? fmtPrice(p.avg_price) : DASH, title: isNum(p.avg_price) ? 'MIA open lots average (FIFO)' : `MIA open lots average (FIFO) ${UNKNOWN}`},
    {key: 'stop', label: 'Stop', value: stop != null ? fmtPrice(stop) : 'none', tone: stop != null ? undefined : 'act', ...(stop != null && force.word ? {secondary: force.word} : {}),
      title: stop != null ? `Stop in force · ${stopSourceWord(force.source)}` : 'No stop set: risk and trade R cannot be measured'},
    ...(force.trail ? [{key: 'trail', label: force.trail.word, value: fmtPrice(force.trail.stop), tone: 'mute', title: `${force.trail.word}: tighter than the stop in force, for reference only (not the stop)`}] : []),
    {key: 't1', label: 'T1', value: t1 != null ? fmtPrice(t1) : DASH, title: t1 != null ? `Target 1 (${broker ? 'broker GTT trigger' : 'MIA rule'})` : lvWhy},
    {key: 'r', label: 'R', value: r != null ? fmtRMultiple(r) : DASH, tone: r == null || r === 0 ? undefined : r > 0 ? 'up' : 'down', title: r != null ? 'trade R now, from the stop recorded at entry' : `trade R ${UNKNOWN}: no stop recorded at entry`},
  ];
}

export function rowView(row, ctx = {}) {
  const p = row.p;
  const name = displayNameOf(p);
  const product = p.product ? String(p.product).toUpperCase() : null;
  const chip = rowChip(row, ctx);
  if (row.kind === 'open') {
    const qty = num(p.quantity), lot = num(p.lot_size);
    const lots = qty != null && lot ? `${fmtInt(Math.abs(qty) / lot)} lot${Math.abs(qty) / lot === 1 ? '' : 's'}` : qty != null ? `qty ${fmtInt(Math.abs(qty))}` : DASH;
    const priceStatus = positionPriceStatus(p, ctx.priceQuote, ctx.now);
    return {name, product, chip, priceTitle: priceStatus.title, metric: fmtRupees(openPnlOf(p)), metricValue: openPnlOf(p),
      sub: [p.side, lots, `${isOption(p) ? 'Premium' : 'LTP'} ${fmtPrice(p.ltp)} · ${priceStatus.text}`].filter(Boolean).join(' · '),
      underlying: isOption(p) ? underlyingLine(p, ctx.now) : null,
      levels: openRowLevels(p).map(level => {
        if (level.key !== 'avg') return level;
        const basis = kitePositionLine(ctx.kite, p);
        const k = ctx.kite?.bySymbol?.[String(p.tradingsymbol || '').toUpperCase()];
        return basis ? {...level, secondary: `Kite ${fmtPrice(k.avg)}`, secondaryTitle: basis} : level;
      })};
  }
  // net trade R (T-400); a Tracker without r_net still sends the gross multiple, labelled as gross
  const r = isNum(p.r_net) ? `${fmtTradeR(p.r_net)} net` : isNum(p.r_multiple) ? `${fmtTradeR(p.r_multiple)} gross` : `trade R ${UNKNOWN}`;
  const entryDay = istDay(p.entry_at), exitDay = istDay(p.exit_at);
  const when = `${exitDay === istDay(ctx.now ?? Date.now()) ? '' : `${exitDay?.slice(5) || ''} `}${entryDay && entryDay !== exitDay ? `${entryDay.slice(5)} ` : ''}${istHM(p.entry_at) || DASH}→${istHM(p.exit_at) || DASH}`;
  return {name, product, chip, metric: isNum(p.net_since_entry) ? fmtRupees(p.net_since_entry) : isNum(p.gross_since_entry) ? fmtRupees(p.gross_since_entry) : unavailableText(p.gross_since_entry_reason || 'Tracker did not send gross_since_entry'), metricValue: num(p.net_since_entry) ?? num(p.gross_since_entry),
    sub: [isHoldingsSale(p) ? `sold from holdings ${istHM(p.exit_at) || DASH}` : when, isHoldingsSale(p) ? null : r,
      isNum(p.net_since_entry) ? 'net' : `gross · charges ${p.charges_since_entry_reason || UNKNOWN}`].filter(Boolean).join(' · ')};
}

// ── Closed-trade review: the Tracker's rule checks, rendered ───────────────────────────────────────────────────
/**
 * T-1525: the Tracker builds the review once (trade_tracker/personal_trades.py closed_rule_review) and sends it on every
 * closed leg as `review`: checks [{id, label, status KEPT / BROKEN / N/A / UNAVAILABLE, detail}] (stop recorded at entry,
 * entry window, chase limit, exit at or before the stop, exit before the plan time, size), verdict and learn. The Desk
 * renders the same field; this page judges no rule. A leg without it (an older Tracker) shows no checks, with the reason.
 */
export function closedReview(t = {}) {
  const checks = Array.isArray(t.review?.checks) ? t.review.checks : null;
  if (!checks) return {checks: [], broken: [], learn: unavailableText('the Tracker sent no rule review for this trade'), available: false};
  return {checks, broken: checks.filter(c => c.status === 'BROKEN'), learn: t.review.learn || DASH, available: true};
}

/** "exit 3 min after the stop was reached": needs today's STOP_HIT event time (the trades endpoint sends no times). */
export function exitAfterStop(t = {}) {
  const hit = firstEvent(t, 'STOP_HIT');
  if (!hit || !t.exit_at) return null;
  const m = minutesBetween(hit.at, t.exit_at);
  return m == null ? null : `exit ${m} min after the stop was reached (${istHM(hit.at)} → ${istHM(t.exit_at)})`;
}

/** T-391.BE1: the leg's Kite fills from the Tracker (`fills`, `fill_count`). Older payloads have no list: unavailable. */
export function fillsTable(p = {}) {
  if (!Array.isArray(p.fills)) {
    return {available: false, rows: [], count: null,
      text: unavailableText(p.fills_reason || 'the Tracker sends the leg totals, not each fill')};
  }
  const rows = p.fills.map((f, i) => ({key: `${f.trade_id ?? 'fill'}-${i}`, time: istHMS(f.time) || DASH, side: f.side || DASH,
    qty: isNum(f.qty) ? fmtInt(f.qty) : DASH, price: fmtPrice(f.price), tradeId: f.trade_id ?? DASH, orderId: f.order_id ?? DASH,
    effect: f.effect === 'OPEN' ? 'entry' : f.effect === 'CLOSE' ? 'exit' : DASH}));
  const count = isNum(p.fill_count) ? Number(p.fill_count) : rows.length;
  return {available: true, rows, count, text: `${fmtInt(count)} Kite fill${count === 1 ? '' : 's'} (from the Tracker's fills, the same fills as the leg figures)`};
}

/** T-391.BE3 exit source of a closed leg, from the Tracker's order evidence only (Kite placed_by), never the exit time. */
export function exitSourceOf(t = {}) {
  const s = t.exit_source;
  if (!s) return null;   // older payload: the field is not sent
  if (s === 'YOUR_ORDER') return {source: s, broker: false, text: 'Exit by your order (Kite order placed by your account)'};
  if (s === 'BROKER_MIS_SQUARE_OFF' || s === 'BROKER_PLACED') {
    const c = t.square_off_charge;
    const charge = c && isNum(c.total)
      ? `square-off charge ${fmtRupees(c.total, {signed: false})} (${fmtInt(c.orders)} order${c.orders === 1 ? '' : 's'} × ₹${c.rupees_per_order} + ${c.gst_pct}% GST, broker_rules.yaml) is in the net`
      : `square-off charge ${UNKNOWN}${c?.reason ? ` (${c.reason})` : ''}`;
    return {source: s, broker: true,
      text: `${s === 'BROKER_MIS_SQUARE_OFF' ? 'Exit by broker MIS square-off' : 'Exit order placed by the broker'} (Kite order placed by someone other than your account) · ${charge}`};
  }
  return {source: 'UNKNOWN', broker: null, text: `Exit source ${UNKNOWN}${t.exit_source_reason ? `: ${t.exit_source_reason}` : ''}`};
}

/** A closed MIS leg that ended at or after the MIS square-off time may be the broker square-off. With the Tracker's
 * exit source (T-391.BE3) the fact states it; without one (UNKNOWN or an older payload) it stays "possibly". */
// T-2181: the MIS square-off segment of a leg (market_contracts/broker_mis.py SEGMENTS): F&O contracts, else a stock,
// whose time depends on whether it has F&O (not on the leg): known only when both stock times are the same.
function misOfLeg(t, m) {
  const kind = String(t.kind || '').toUpperCase();
  if (kind === 'OPTION' || kind === 'FUTURE') return m.fo || null;
  return m.cas_stocks && m.cas_stocks === m.non_cas_stocks ? m.cas_stocks : null;
}
export function squareOffFact(t = {}, config = {}) {
  const src = exitSourceOf(t);
  if (src?.broker === true) return src.text;
  if (src?.broker === false) return null;
  if (String(t.product || '').toUpperCase() !== 'MIS' || !t.exit_at) return null;
  const why = src ? src.text : unavailableText('exit source not recorded');
  // T-2181: a leg closed on a special session is judged only against that day's own cited Zerodha time (config/context
  // facts.misToday, T-2180); without one the square-off time is not known, never the regular-day time.
  const exitDay = istDay(t.exit_at), special = specialSession(config?.schedule, exitDay);
  const day = special ? misOfDay(config, exitDay) : null;
  const mis = special ? (day ? misOfLeg(t, day) : null) : config?.facts?.misFo;
  if (special && !mis) {
    return `Closed at ${istHM(t.exit_at)} on a special session (${special.name || exitDay}): the Zerodha MIS square-off time for it is ${UNKNOWN} (Zerodha has not published it; the regular-day time does not apply), so a broker square-off cannot be ruled out (${why}).`;
  }
  if (!mis) return null;
  if (istHM(t.exit_at) < mis) return null;
  const f = config.facts;
  return `Closed at ${istHM(t.exit_at)}, at or after the Zerodha MIS square-off ${mis}${day ? ` (${special.name || 'special session'}, ${day.evidence[0].title})` : ''}: possibly an exit by broker square-off (${why}). Charges model may be incomplete${isNum(f.squareOffCharge) ? ` (RMS ₹${f.squareOffCharge} + ${f.squareOffGstPct ?? DASH}% GST per order is not in costs.yaml)` : ''}.`;
}

// ── Performance ────────────────────────────────────────────────────────────────────────────────────────────────
/** Rule adherence x/n per rule over closed trades (N/A and UNAVAILABLE are not counted in n). */
export function ruleAdherence(trades = []) {
  const tally = {};
  for (const t of trades) {
    for (const c of closedReview(t).checks) {
      const row = tally[c.id] || (tally[c.id] = {id: c.id, label: c.label.replace(/ inside .*/, ' inside the entry window').replace(/ \d{2}:\d{2}.*$/, ''), kept: 0, n: 0, unavailable: 0});
      if (c.status === 'KEPT') { row.kept += 1; row.n += 1; } else if (c.status === 'BROKEN') row.n += 1;
      else if (c.status === 'UNAVAILABLE') row.unavailable += 1;
    }
  }
  return Object.values(tally);
}

export const R_BUCKETS = [['lt-1', '< −1', v => v < -1], ['-1-0', '−1 to 0', v => v >= -1 && v < 0], ['0-1', '0 to 1', v => v >= 0 && v < 1],
  ['1-2', '1 to 2', v => v >= 1 && v < 2], ['gt2', '> 2', v => v >= 2]];
/** Trade-R buckets (net trade R from the Tracker); trades without a stop are counted apart, never imputed. */
export function rBuckets(trades = []) {
  const known = trades.filter(t => isNum(t.r_net));
  return {rows: R_BUCKETS.map(([key, label, test]) => ({key, label, n: known.filter(t => test(Number(t.r_net))).length})),
    n: known.length, unknown: trades.length - known.length};
}

/** Equity by day from the analytics payload: day net, cumulative and drawdown in ₹ (facts; no account R unit, T-885). */
export function equityByDay(points = [], cells = []) {
  const lastOfDay = {};
  for (const p of Array.isArray(points) ? points : []) lastOfDay[p.date || istDay(p.at)] = p;
  const net = Object.fromEntries((Array.isArray(cells) ? cells : []).map(c => [c.date, c]));
  return Object.keys(lastOfDay).sort().map(d => ({date: d, net: net[d]?.net_pnl ?? null, n: net[d]?.n_trades ?? null,
    cumulative: lastOfDay[d].equity, drawdown: lastOfDay[d].drawdown}));
}

// T-1664: the served schedule reader's day answer (config/context schedule.session_days, market_schedule.py) -> kind
const DAY_KIND = {OPEN: 'trading', HOLIDAY: 'holiday', WEEKEND: 'weekend'};

/** A day's calendar kind from the served schedule: trading / special (a served special session, e.g. Muhurat) /
 * holiday / weekend, or unverified when the reader has no answer (never a weekday rule of its own). */
export function calendarDayKind(schedule, iso) {
  if (specialSession(schedule, iso)) return 'special';
  return DAY_KIND[schedule?.session_days?.days?.[iso]] || 'unverified';
}

/**
 * One month as weeks (Mon–Sun) from the served schedule (T-1664: special sessions such as Muhurat Sun 8 Nov 2026 are
 * trading days): weekends and NSE holidays are marked and never carry P&L; a recorded P&L on a non-trading day is
 * flagged as a data problem, not drawn as a normal day.
 */
export function tradingMonth(month, schedule, cells = []) {
  const [y, m] = String(month).split('-').map(Number);
  if (!y || !m) return [];
  const byDate = Object.fromEntries((cells || []).map(c => [c.date, c]));
  const days = new Date(Date.UTC(y, m, 0)).getUTCDate();
  const lead = (new Date(Date.UTC(y, m - 1, 1)).getUTCDay() + 6) % 7;
  const out = [];
  let week = Array.from({length: lead}, () => null);
  for (let d = 1; d <= days; d += 1) {
    const date = `${y}-${String(m).padStart(2, '0')}-${String(d).padStart(2, '0')}`;
    const kind = calendarDayKind(schedule, date);
    const c = byDate[date];
    week.push({date, day: d, kind, net: c?.net_pnl ?? null, n: c?.n_trades ?? 0, unknown: c?.n_unknown ?? 0, recorded: Boolean(c), conflict: Boolean(c) && (kind === 'weekend' || kind === 'holiday')});
    if (week.length === 7) { out.push(week); week = []; }
  }
  if (week.length) out.push([...week, ...Array.from({length: 7 - week.length}, () => null)]);
  return out;
}
export function monthsBetween(from, to) {
  const out = [];
  if (!from || !to) return out;
  let [y, m] = from.slice(0, 7).split('-').map(Number);
  const [ty, tm] = to.slice(0, 7).split('-').map(Number);
  while (y < ty || (y === ty && m <= tm)) { out.push(`${y}-${String(m).padStart(2, '0')}`); m += 1; if (m > 12) { m = 1; y += 1; } if (out.length > 24) break; }
  return out;
}

// ── Read paths (tests assert no chart path and that analytics loads only on the Performance view) ────────────────
export const READ_PATHS = Object.freeze({
  positions: '/api/tracker/personal/positions?status=all',
  trades: '/api/tracker/personal/trades?from&to',
  analytics: '/api/tracker/analytics?period (Performance view only)',
    riskDay: '/api/orchestrator/risk-day',
});
export function readPlan({view}) {
  return {positions: true, trades: true, analytics: view === 'performance', riskDay: true};
}

export const copySymbol = p => kiteSymbol(p?.tradingsymbol);

/**
 * T-796 (user 15 Oct 12:50 "Trades values are completely mismatching"): Kite's Positions tab shows ONE row per contract,
 * averaged over every buy of the day and with P&L that includes lots already sold; MIA shows legs (FIFO), so an open leg's
 * average and P&L differ from Kite's on purpose. This puts Kite's own figures next to MIA's, labelled with their basis,
 * and compares the day totals. Read-only; nothing is corrected or hidden.
 * kiteBody: server GET /broker/kite/positions ({net: [...]}); positionsBody: Tracker personal positions ({day, items}).
 */
export function kiteReconcile(kiteBody, positionsBody, read = {}) {
  const rows = Array.isArray(kiteBody?.net) ? kiteBody.net.filter(r => r && typeof r.tradingsymbol === 'string') : null;
  if (!rows) return {state: 'unavailable', text: `Reconcile: ${UNAVAILABLE}`, title: 'Kite positions could not be read.', bySymbol: {}};
  // T-825 (16 Oct 06:15: "Kite ₹15,100 · MIA ₹0 · MISMATCH" before the open): only the same session is ever compared.
  // (1) the latest Kite read failed: the kept rows are the last good read, not now; (2) that read is from another IST
  // day than MIA's day block; (3) before 09:00 Kite still lists the previous session's closed positions until its
  // beginning-of-day reset, while MIA's day has no trades yet. Each says why instead of a false MISMATCH.
  const readAt = isNum(read?.at) ? Number(read.at) : null;
  const now = isNum(read?.now) ? Number(read.now) : Date.now();
  const miaDay = positionsBody?.day?.date || null;
  const notNow = (text, title) => ({state: 'not-comparable', bySymbol: {}, kiteTotal: null, miaTotal: null, text, title});
  if (read?.error) {
    return notNow('Reconcile: Kite not read now', `The latest Kite positions read failed (${read.error})${readAt ? `; the last good read was at ${istHM(readAt)}` : ''}. Nothing is compared until Kite answers again; reconnect Kite in Settings if this continues.`);
  }
  if (readAt && miaDay && istDay(readAt) !== miaDay) {
    return notNow('Reconcile: not comparable', `Kite's last read is from ${istDay(readAt)} and MIA's day is ${miaDay}: different sessions are never compared.`);
  }
  const day0 = positionsBody?.day || {};
  if (istHM(now) < '09:00' && rows.length && rows.every(r => !Number(r.quantity)) && !Number(day0.trades) && !Number(day0.open_legs)) {
    return notNow('Reconcile: from the open', "Before 09:00 Kite still lists the previous session's closed positions (cleared at its beginning-of-day reset) while today has no trades yet; the reconcile starts once today's trades exist.");
  }
  // Kite's positions API prices open quantity at its own last_price, which lags the tick stream by seconds (15 Oct:
  // 205.20 there vs 200.65 in a fresh quote). Comparing totals at two different prices is not a reconcile, so Kite's open
  // quantity is re-priced at the SAME live price MIA uses; what is left is fills and quantities only.
  const live = {};
  let miaOpen = 0, miaOpenKnown = true;
  for (const it of Array.isArray(positionsBody?.items) ? positionsBody.items : []) {
    if (String(it?.status || '').toUpperCase() !== 'OPEN' || !it.tradingsymbol) continue;
    if (isNum(it.ltp)) live[String(it.tradingsymbol).toUpperCase()] = Number(it.ltp);
    // MIA's open legs at the SAME live price (the Tracker's day total uses its own, older price)
    if (isNum(it.ltp) && isNum(it.avg_price) && isNum(it.quantity)) {
      miaOpen += (Number(it.ltp) - Number(it.avg_price)) * Math.abs(Number(it.quantity)) * (String(it.side).toUpperCase() === 'SELL' ? -1 : 1);
    } else miaOpenKnown = false;
  }
  const bySymbol = {};
  let kiteTotal = 0, repriced = 0;
  for (const r of rows) {
    const sym = r.tradingsymbol.toUpperCase();
    const qty = isNum(r.quantity) ? Number(r.quantity) : null;
    const pnl = isNum(r.pnl) ? Number(r.pnl) : null;
    const px = live[sym], kpx = isNum(r.last_price) ? Number(r.last_price) : null;
    const atLive = pnl != null && qty && px != null && kpx != null ? pnl + qty * (px - kpx) : pnl;
    if (atLive !== pnl) repriced += 1;
    kiteTotal += atLive ?? 0;
    bySymbol[sym] = {avg: isNum(r.average_price) && Number(r.average_price) > 0 ? Number(r.average_price) : null,
      pnl: atLive, pnlAtKitePrice: pnl, qty, bought: isNum(r.buy_quantity) ? Number(r.buy_quantity) : null,
      sold: isNum(r.sell_quantity) ? Number(r.sell_quantity) : null, repriced: atLive !== pnl,
      overnight: isNum(r.overnight_quantity) ? Number(r.overnight_quantity) : null};
  }
  // T-2260: MIA's side is the day net (DAY_NET_V2: each leg from its own entry / average price, Kite's own basis), so a
  // carried position is compared too (before, MIA marked it from the previous close and the pill said "not comparable")
  const dn = positionsBody?.day?.day_net || {};
  const miaTotal = isNum(dn.closed_gross) && miaOpenKnown ? Number(dn.closed_gross) + miaOpen : isNum(dn.gross) ? Number(dn.gross) : null;
  if (miaTotal == null) return {state: 'unavailable', bySymbol, kiteTotal, text: `Reconcile: ${UNAVAILABLE}`, title: 'MIA day total not read yet.'};
  const diff = miaTotal - kiteTotal;
  const tolerance = 1 + rows.length * 0.5;   // rupee rounding only: both sides now use the same prices
  const ok = Math.abs(diff) <= tolerance;
  const r0 = v => formatNumber(Math.round(v), 'en-IN');
  return {state: ok ? 'match' : 'mismatch', bySymbol, kiteTotal, miaTotal, diff,
    text: `Reconcile: Kite ₹${r0(kiteTotal)} · MIA ₹${r0(miaTotal)} · ${ok ? 'match' : `MISMATCH (Δ ₹${r0(Math.abs(diff))})`}`,
    // the pill's words (live 23 Oct: "Reconcile: Kite ₹3,990 · N…" was cut in its 160 px slot): the verdict and the gap;
    // both totals are in its tooltip and the breakdown it opens
    short: ok ? 'Reconcile: match' : `Reconcile: Δ ₹${r0(Math.abs(diff))}`,
    title: `Day P&L before charges at the same live prices${repriced ? ` (Kite's ${repriced} open position${repriced > 1 ? 's' : ''} re-priced from its lagging positions price)` : ''}. Kite sums its positions (includes lots sold today); MIA adds closed and open legs. ${ok ? 'They agree.' : 'They differ by more than rounding: the fills or quantities differ; press Sync now and check the fills.'}`};
}

/** One line for an open leg: Kite's own position figures and why they differ from the leg's FIFO figures (T-796). */
export function kitePositionLine(kite, p) {
  const k = kite?.bySymbol?.[String(p?.tradingsymbol || '').toUpperCase()];
  if (!k || k.avg == null) return null;
  const sold = isNum(k.sold) && k.sold > 0 ? `; includes ${fmtInt(k.sold)} sold today` : '';
  // T-2228: a carried position's Kite average also counts the lots carried from an earlier session, never "today's buys" only
  const carried = Boolean(p?.carried) || (isNum(k.overnight) && k.overnight !== 0);
  const what = carried ? "the lots carried from an earlier session and today's buys" : "all of today's buys";
  return `Kite position: average ₹${fmtPrice(k.avg)}${isNum(k.pnl) ? `, P&L ${fmtRupees(k.pnl)}${k.repriced ? ' at the live price' : ''}` : ''} (${what}${sold}). MIA shows the lots still open (FIFO).`;
}


/** T-805: retain every FIFO leg. Totals not assignable from the returned legs stay explicitly unallocated. */
export function kiteBreakdown(reconcile, positionsBody) {
  const contracts = new Map();
  const cleanDifference = value => Math.abs(value) < 0.000001 ? 0 : value;
  const rowFor = symbol => {
    if (!contracts.has(symbol)) contracts.set(symbol, {symbol, kite: reconcile?.bySymbol?.[symbol] || null, legs: []});
    return contracts.get(symbol);
  };
  for (const symbol of Object.keys(reconcile?.bySymbol || {})) rowFor(symbol);
  const date = istDay(positionsBody?.as_of);
  for (const p of Array.isArray(positionsBody?.items) ? positionsBody.items : []) {
    if (!p?.tradingsymbol) continue;
    const open = String(p.status).toUpperCase() === 'OPEN';
    if (!open && date && p.closed_at && istDay(p.closed_at) !== date) continue;
    const realised = num(p.realised) ?? (open ? 0 : num(p.gross_pnl));
    const unrealised = open && isNum(p.ltp) && isNum(p.avg_price) && isNum(p.quantity)
      ? (Number(p.ltp) - Number(p.avg_price)) * Math.abs(Number(p.quantity)) * (String(p.side).toUpperCase() === 'SELL' ? -1 : 1) : open ? null : 0;
    rowFor(String(p.tradingsymbol).toUpperCase()).legs.push({id: p.id, state: open ? 'Open' : 'Closed',
      qty: num(p.quantity) || num(p.max_quantity), avg: num(p.avg_price) ?? num(p.entry_price),
      realised, unrealised, pnl: realised === null || unrealised === null ? null : realised + unrealised});
  }
  const rows = [...contracts.values()].map(row => {
    const known = row.legs.filter(leg => leg.pnl !== null);
    const miaPnl = known.reduce((sum, leg) => sum + leg.pnl, 0);
    const kitePnl = row.kite?.pnl ?? 0;
    const open = row.legs.filter(leg => leg.state === 'Open');
    const bought = row.kite?.bought;
    const sold = row.kite?.sold;
    const carried = isNum(row.kite?.overnight) && row.kite.overnight !== 0;
    const quantityBasis = carried
      ? `${fmtInt(row.kite.overnight)} units carried from an earlier session${bought ? `; also bought ${fmtInt(bought)} today` : ''}`
      : `all ${bought ?? 'reported'} units bought today`;
    const explanation = [row.kite
      ? `Kite averages ${quantityBasis}${sold ? `; includes ${fmtInt(sold)} sold today` : ''}.`
      : 'Kite did not return this contract.',
      open.length ? `MIA shows ${open.length} open FIFO leg${open.length === 1 ? '' : 's'}${open.map(leg => leg.avg === null ? '' : ` at ${fmtPrice(leg.avg)}`).join('')}, after earlier lots were sold.` : 'MIA shows the closed FIFO legs separately.',
      'Day P&L adds closed legs and open lots at the same live prices, before charges.',
      row.kite?.repriced ? 'Kite P&L is re-priced from its lagging position quote to MIA’s live price.' : '',
      !row.legs.length ? 'MIA leg details have not been returned; see the unallocated total below.' : '',
      known.length !== row.legs.length ? 'Some leg inputs are missing; their P&L cannot be assigned.' : ''].filter(Boolean).join(' ');
    return {...row, name: kiteDisplayName({tradingsymbol: row.symbol}), kitePnl, miaPnl, difference: cleanDifference(miaPnl - kitePnl), explanation};
  });
  const kiteTotal = num(reconcile?.kiteTotal), miaTotal = num(reconcile?.miaTotal);
  const kiteGap = kiteTotal === null ? 0 : kiteTotal - rows.reduce((sum, row) => sum + row.kitePnl, 0);
  const miaGap = miaTotal === null ? 0 : miaTotal - rows.reduce((sum, row) => sum + row.miaPnl, 0);
  if (Math.abs(kiteGap) > 0.000001 || Math.abs(miaGap) > 0.000001) rows.push({symbol: 'Unallocated day P&L', name: 'Unallocated day P&L', kite: null, legs: [],
    kitePnl: kiteGap, miaPnl: miaGap, difference: miaGap - kiteGap,
    explanation: 'The day total includes amounts not assignable to the returned contract legs. This is an explicit remainder, not an inferred trade; Sync now to refresh the details.'});
  return {rows, kiteTotal, miaTotal, difference: kiteTotal === null || miaTotal === null ? null : cleanDifference(miaTotal - kiteTotal),
    note: reconcile?.title || 'Kite positions not read yet.'};
}
