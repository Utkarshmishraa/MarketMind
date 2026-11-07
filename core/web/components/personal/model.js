import {ageLabel, istClock, istDate, istDateKey, istDateWeekday, istRecentTime, istStamp, timestampAge} from '@/lib/ist-format';
import {titleJoin} from '@/lib/ui-core/fact-format.js';
// T-391 Personal trades: pure view-model. Every figure comes from the Trade Tracker personal payloads
// (/api/trades/personal/positions?status=all, /api/trades/personal/closed), GET /api/ideas/risk-day (T-400) and
// MIA's config (the Orchestrator's config/context answer, lib/config-context.js). Nothing here computes risk from assumptions: risk, trade R, charges and slip
// are the backend's numbers. The few sums and ratios below (points × quantity, a level's distance ÷ the entry risk) are
// arithmetic on those numbers, each labelled with its basis. A missing input is UNAVAILABLE or UNKNOWN, never 0.
// Decision support only: nothing here places, modifies or cancels an order.
import {DASH, IN, aggregatePnlContract, displayNameOf, fmtInt, fmtRMultiple, isNum, kiteDisplayName} from '@/lib/personal-trades';
import {positionPriceStatus} from './live-prices';
import {giftLegText} from './gift-read';   // T-3217: the leg's GIFT NIFTY read in few words
import {plainText} from './plain-basis';
import {marketSession} from '@/lib/trading-window';
import {expiryInfo, expiryWords, specialSession, squareOffOf} from '@/lib/market-calendar';
import {tradeRisk} from '@/lib/open-risk';
import carryWordsModule from '@/lib/carry-words.js';
import stopForce from '@/lib/stop-in-force.js';
import levelReaders from '@/lib/position-levels.js';   // T-2513: the registry's trade-levels reader (fact-homes trade-levels)
import fmtCore from '@/lib/desk-logic/fmt-core.js';   // T-2376: the one per-lot money rule
const {moneyFromEntry} = fmtCore;
import {UNAVAILABLE, UNAVAILABLE_VALUE, UNKNOWN, UNKNOWN_VALUE, unavailableText} from '@/lib/missing-words';   // T-2050: the one stop of an open leg
import {exactMoney, fixed, sentenceMoney, signedNumber} from '@/lib/ui-core/money.js';

const {carryWords} = carryWordsModule;

const num = v => (isNum(v) ? Number(v) : null);
// T-3177: an open row's figure is open quantity x (LTP - average), Kite's row once its book has no sales on the row
const openPnlOf = p => num(p?.open_pnl);
const openPnlSnapshot = positions => {
  const open = positions.filter(p => p?.status === 'OPEN');
  const values = open.map(openPnlOf);
  return {value: values.every(v => v !== null) ? values.reduce((sum, v) => sum + v, 0) : null, count: open.length,
    estimated: open.filter(p => pnlEstimate(p)).length};
};
// T-1506: the words a trader reads for a missing figure: the one copy is lib/missing-words.js (T-1697), read here and
// passed on to this page's modules.
export {UNAVAILABLE, UNKNOWN, UNAVAILABLE_VALUE, UNKNOWN_VALUE, unavailableText};

// Backend fields this page needs and the Tracker does not send yet. Each is shown as "not available" where it applies;
// the ticket ids are for developers and never appear on screen (T-1506).
export const BACKEND_TICKETS = Object.freeze([
  {id: 'T-391.3', field: 'alert / ideas service idea link on a personal leg (idea id, alert time, idea entry, approval time)', where: 'steps 1, 2, 3, 5; chase check; chased-fill cost'},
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

// T-2622 (live 1 Nov: a carried leg's row said "TARGET 1 HIT" because a Friday 14:32 target event existed at all, while
// its later plan exit reached at 15:14 and the trailing stop hit at 14:45 were ignored, and the row's Target 1 was today's
// 200, not the 155.1 the hit was against): the row's advisory state is the LATEST of MIA's advice events, by rank (plan
// exit reached > trailing stop hit > a target hit), the most recent within a rank, with its day and time. Advice from
// MIA's rules, never the stop in force (STOP REACHED keeps reading the stop in force: stopReached).
const ADVISORY = Object.freeze([
  {re: /^PLAN_EXIT_REACHED$/, rank: 3, why: 'planExitReached', word: () => 'Plan exit reached'},
  // owner 5 Nov 03:08: "Trailing stop hit" beside "Stop 594.30 · 4.4% away" read as a contradiction: the chip says the
  // RULE said exit; the stop in force is the card's stop line
  {re: /^TRAILING_STOP_HIT$/, rank: 2, why: 'trailHit', word: () => 'Rule exit hit'},
  // owner 5 Nov 2026 13:45: held past the rule stop, the rule plan restarted (trades.plan_restart); a later stop hit
  // (same rank, later) says "Rule exit hit" again
  {re: /^PLAN_RESTARTED$/, rank: 2, why: 'planRestarted', word: () => 'Past rule stop'},
  {re: /^TARGET_(\d+)_HIT$/, rank: 1, why: 'targetHit', word: m => `Target ${m[1]} hit`},
]);

/** Target 1 as the row shows it today: your broker GTT target trigger covering the position, else MIA's rule Target 1. */
export function target1Today(p = {}) {
  const broker = p.broker_gtt?.status === 'AVAILABLE' ? (p.broker_gtt.triggers || []).find(t => t.label === 'TARGET_TRIGGER' && t.covers_position) : null;
  const rule = levelReaders.positionLevels(p).targets.find(isNum) ?? null;
  return {value: broker?.trigger ?? rule, source: broker ? 'broker GTT trigger' : 'rule', broker};
}

/** The latest advisory state of an open leg: {type, at, rank, why, word, title} or null (no advice event). */
export function latestAdvisory(p = {}, now = Date.now()) {
  let best = null;
  for (const e of eventsOf(p)) {
    const spec = ADVISORY.find(a => a.re.test(e.type));
    const at = Date.parse(e.at);
    if (!spec || !Number.isFinite(at)) continue;
    // owner 5 Nov 2026: hits recorded at the same moment (a gap through several targets) name the highest target
    const no = x => Number(/^TARGET_(\d+)_HIT$/.exec(x.type)?.[1]) || 0;
    if (!best || spec.rank > best.spec.rank || (spec.rank === best.spec.rank && (at > best.at || (at === best.at && no(e) > no(best.e))))) best = {spec, e, at};
  }
  if (!best) return null;
  const {spec, e} = best;
  const m = spec.re.exec(e.type);
  const when = istRecentTime(e.at, now);
  let word = spec.why === 'planRestarted' ? `${spec.word(m)} · plan restarted ${when}` : `${spec.word(m)} · ${when}`;
  if (spec.why === 'targetHit') {
    // the level the hit was recorded against, said beside today's when they differ (the row shows today's)
    const today = m[1] === '1' ? target1Today(p).value : null;
    // owner 5 Nov 2026: e.level is the target the hit was against; e.price is what traded (never the target)
    if (isNum(e.level) && isNum(today) && Math.abs(Number(e.level) - Number(today)) > 1e-6) {
      word = `Target ${m[1]} ${fixed(e.level)} hit ${when}; today's Target ${m[1]} ${fixed(today)}`;
    }
  }
  const traded = isNum(e.price) ? ` at ${exactMoney(e.price)}` : '';
  const said = spec.why === 'planRestarted' ? `${e.summary || 'The rule plan restarted'}: you still held after the rule stop was hit, so the rule plan started again from the price.`
    : spec.why === 'trailHit' ? `The rule's trailing stop was hit ${when}${traded} (the rule said exit).`
    : spec.why === 'planExitReached' ? `Your plan's exit was reached ${when}${traded} (the plan said exit).`
      : `Rule target ${m[1]} was reached ${when}${traded}.`;
  return {type: e.type, at: e.at, rank: spec.rank, why: spec.why, word, title: said};
}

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
export const stopSourceWord = s => (s === 'MIA_RULE' ? 'the rule stop' : s === 'BROKER_GTT' ? 'your broker GTT stop' : s === 'USER_PLAN' || s === 'USER' || s === 'USER_AT_ENTRY' ? 'your stop' : 'no stop');

/** Stop moves as facts: your moves (user_plan.moves, USER_STOP_MOVED) and the MIA trail (TRAIL_MOVED). Never change R. */
export function stopMoves(p = {}) {
  const mine = (p.user_plan?.moves || (Array.isArray(p.user_stop_moves) ? p.user_stop_moves : [])).map(m => ({who: 'you', from: num(m.from), to: num(m.to), at: m.at}));
  // owner 5 Nov 2026: the stop the trail moved TO is the event's level (its price is the peak that traded)
  const trail = eventsOf(p).filter(e => e.type === 'TRAIL_MOVED').map(e => ({who: 'rule trail', from: null, to: num(e.level), at: e.at, message: e.message}));
  return [...mine, ...trail].sort((a, b) => (Date.parse(a.at) || 0) - (Date.parse(b.at) || 0));
}

/**
 * T-1529: THE ₹ of a level measured from the entry for a size (one lot = the exchange lot size, or the whole quantity),
 * signed by the side (`sign` -1 for a sell); null when the level, the entry or the size is unknown. The Trades levels
 * (levelMeasure) and the price ladder (plain.js priceLadder) both use it, never a copy of their own.
 */

/** Points, ₹ per lot and trade R of a level measured from the entry (trade R = points ÷ the entry risk in points). */
export function levelMeasure(level, p = {}) {
  const entry = num(p.anchor_entry) ?? num(p.avg_price) ?? num(p.entry_price);
  const {stop} = entryStopOf(p);
  if (!isNum(level) || entry == null) return {value: num(level), entry, pts: null, perLot: null, tradeR: null};
  const pts = sideSign(p) * (Number(level) - entry);
  const risk = stop == null ? null : Math.abs(entry - stop);
  return {value: Number(level), entry, pts, perLot: moneyFromEntry(level, entry, num(p.lot_size), sideSign(p)), tradeR: risk ? pts / risk : null};
}

/**
 * Owner 5 Nov 2026 13:05: the rule's extension of an open leg's targets after every target was reached (the Tracker's
 * levels.extended): {from (the first extended target number), label, title (the R basis, kept after an add)} or null.
 */
export function extendedOf(p = {}) {
  const e = p.levels?.extended;
  if (!e || !Number.isInteger(e.from_n)) return null;
  const r = isNum(e.r) ? ` of ${exactMoney(e.r)}` : '';
  return {from: e.from_n, label: e.label || 'extended after the last target',
    title: `Targets from T${e.from_n} on are the rule's extension after every target was reached, not a signal: +${e.step_r ?? 1} R steps${r} beyond the last target. R is the trade's risk at its first entry (first entry to the stop at entry); adding to the position never changes it.`};
}

/** MIA rule levels for this position (not an idea), in points, ₹/lot and trade R; UNAVAILABLE with the Tracker's reason. */
export function ruleLevels(p = {}) {
  const lv = p.levels || (p.levels_at_entry ? {...p.levels_at_entry, status: 'AVAILABLE'} : null);
  if (!lv || lv.status !== 'AVAILABLE' || !isNum(lv.stop)) {
    const why = (lv?.reasons || []).filter(Boolean).slice(0, 2).join('; ') || (lv ? 'the ideas service levels request failed' : 'no levels were requested for this leg');
    return {available: false, reason: why, rows: []};
  }
  // T-2050 (live 29 Oct, RELIANCE NOV 1200 CE: Trades "MIA's rule stop ₹33.90" beside "Stop 38.15 (MIA rule)"): an OPEN
  // leg's stop here is THE stop in force, the same as the alerts and the Chart; a tighter MIA trail is its labelled second
  // line. T-2513: an open leg's stop, trail and targets are the registry's one reading (lib/position-levels.js
  // positionLevels). The MIA stop recorded at entry (33.90 there) is the "Stop at entry" of trade R (entryStopOf), never
  // a second "rule stop". Closed legs keep their levels at entry.
  const open = p.status === 'OPEN' ? levelReaders.positionLevels(p) : null;
  const targets = open ? open.targets : Array.isArray(lv.targets) ? lv.targets : [];
  const rows = open
    ? [...(open.stop !== null ? [{key: 'stop', label: `Stop in force (${open.word || 'source unknown'})`, ...levelMeasure(open.stop, p)}] : []),
      ...(open.trail ? [{key: 'trail', label: `${open.trail.word} (not in force)`, ...levelMeasure(open.trail.stop, p)}] : [])]
    : [{key: 'stop', label: 'Stop (rule)', ...levelMeasure(lv.stop, p)},
      ...(isNum(lv.trailing_stop) ? [{key: 'trail', label: 'Trail (rule, now)', ...levelMeasure(lv.trailing_stop, p)}] : [])];
  const ext = open ? extendedOf(p) : null;   // owner 5 Nov 2026: extended targets after the last one
  targets.slice(0, ext ? targets.length : 3).forEach((t, i) => rows.push({key: `t${i + 1}`,
    label: ext && i + 1 >= ext.from ? `T${i + 1} (extended)` : `T${i + 1}`, ...levelMeasure(t, p)}));
  const stopText = !open ? `Rule stop ${exactMoney(lv.stop)}`
    : open.stop === null ? 'No stop in force' : `Stop in force ${exactMoney(open.stop)} (${open.word || 'source unknown'})`;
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
  const realisedText = net != null ? `realised ${exactMoney(net, {sign: true})} net` : realised != null ? `realised ${exactMoney(realised, {sign: true})} gross (exit charges ${UNKNOWN})` : `realised ${UNKNOWN}`;
  return {held, most, realisedGross: realised, charges, realisedNet: net, openGross: open,
    text: `${heldText} · ${realisedText} · open ${exactMoney(open, {sign: true})} gross`,
    chargesNote: charges != null ? `partial-exit charges ${exactMoney(charges)} (₹20 + GST brokerage per exit order, costs.yaml)` : null};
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
    s.rupees == null ? null : exactMoney(s.rupees),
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
      ? `RMS square-off charge ${sentenceMoney(charge.rupees_per_order)} + ${charge.gst_pct ?? DASH}% GST per order (broker_rules.yaml), not in costs.yaml: net may be incomplete if the broker squares it off` : null,
  };
}

/** Stock options carry the physical-settlement note on expiry day (index options are cash settled). */
export function physicalSettlementNote(p = {}, config = {}) {
  const indices = config?.facts?.banExempt;
  if (!['CE', 'PE'].includes(String(p.option_type || '').toUpperCase())) return null;
  if (!Array.isArray(indices)) return `${UNAVAILABLE_VALUE}: the index list (risk settings: indices exempt from the ban) is not readable, so physical settlement cannot be ruled out`;
  if (indices.includes(String(p.underlying || '').toUpperCase())) return null;
  return 'Stock option: physically settled if held in the money at expiry (exchange rule)';
}

// ── market session (owner 17 Oct: "STALE · fills synced 11:08" on a Saturday) ────────────────────────────────────
// marketSession lives in lib/trading-window.js (T-913: the one client answer to "is the session running", shared by
// Personal trades, the header and Portfolio); re-exported here for this page's callers.
export {marketSession};

// ── Strip ──────────────────────────────────────────────────────────────────────────────────────────────────────
/**
 * The day's figures from the Tracker positions payload. `market` =
 * marketSession(config, now): outside a session the fills are as of the last read and never STALE.
 */
export function stripFigures({day, positions, sync, asOf, now = Date.now(), staleSeconds, market = null} = {}) {
  // the last SUCCESSFUL Kite read (a failed read also stamps last_sync_at, which would hide the real age)
  // last_sync_at is only a fallback for an older Tracker that does not send last_ok_sync_at at all; when the key is
  // present but null (no successful read since a restart) there is no age to show.
  const lastSync = (sync && 'last_ok_sync_at' in sync) ? (sync.last_ok_sync_at || null) : (sync?.last_sync_at || null);
  const reading = timestampAge(lastSync, now);
  const age = reading.seconds;
  const marketClosed = Boolean(market?.closed);
  const stale = !marketClosed && isNum(age) && isNum(staleSeconds) && age > Number(staleSeconds);
  const out = {lastSync, age, stale, marketClosed, marketTitle: market?.title || '', asOf, ...(reading.title ? {ageTitle: reading.title} : {})};
  // T-3177: the session the figures belong to (the Tracker's day.view, from shared.session) and where the prices come from
  out.view = day?.view || null;
  out.pricesRead = day?.view?.price_basis ? `Prices: ${day.view.price_basis}${day.view.price_time ? ` · ${day.view.price_time}` : ''}` : '';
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
    sub: todayCharges.value == null ? (noClosedToday ? '' : unavailableText(plainText(todayCharges.reason))) : plainText(todayCharges.basis) || 'charges today, from your trade record'};
  const openSnapshot = Array.isArray(positions) ? openPnlSnapshot(positions) : null;
  out.open = openSnapshot
    ? {...openSnapshot, sub: `gross · open trade rows${openSnapshot.estimated ? ` · ${openSnapshot.estimated} estimated from the average entry (fills not stored)` : ''}`}
    : {value: day?.day_net?.open_gross ?? null, count: day?.open_legs ?? null, sub: 'gross · day net in your trade record'};   // T-2260
  out.trades = {value: day?.entries_today ?? null, sub: 'count only'};
  out.discipline = dayDiscipline(day);
  return out;
}

/**
 * User decision 8 Oct 2026 (second risk opinion §3): the entries today, a count only (no personal limit since T-882),
 * nothing blocked (D-006). T-993 (31 Oct 2026): the give-back from a realised-only peak is retired; the day's best point
 * and the share kept are the trades service's kept_today (lib/keep-gains.js keptTodayLine, the Profit given back KPI).
 */
export function dayDiscipline(day) {
  const d = day || null;
  const a = d?.entries_advisory || null;
  return {entries: {value: num(d?.entries_today), sub: 'legs opened today',
    basis: a?.basis || 'entry = a leg opened today (first fill); carried legs are not entries',
    history: a?.history?.basis || null}};
}

// ── Lanes, rows, filters ───────────────────────────────────────────────────────────────────────────────────────
/** Live open legs first; closed and expired legs are kept in History. */
export function buildLanes({positions, trades, now = Date.now()} = {}) {
  // T-3178: the session the page's figures belong to (the Tracker's day.view, from shared.session), so off-market and before
  // the open the closed list is that session's, like the Net tile above it; a calendar day with no session listed nothing
  const today = positions?.day?.view?.session || istDay(now);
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
    const {stop, source} = entryStopOf(p);   // the open-view rule: rule stop at entry, else your first stop
    closedRows.push({id: p.id, kind: 'closed', p: {...p, exit_at: p.closed_at, entry_at: p.opened_at, entry_price: p.entry_price ?? p.avg_price,
      gross_pnl: p.realised, stop, stop_source: source === 'USER' ? 'USER_AT_ENTRY' : source, net_pnl: null,
      net_pnl_reason: 'the closed-trades read has not returned this leg yet'}});
  }
  const exitAt = row => row.p.exit_at || row.p.closed_at || row.p.expired_at;
  const sortExit = (a, b) => (Date.parse(exitAt(b)) || 0) - (Date.parse(exitAt(a)) || 0);
  // owner 5 Nov 02:08 ("Needs you, open and carried... all are same"): ONE open list; a carried leg is a chip on its card
  return {
    open,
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

/**
 * T-541: the folded "Closed (n) · net ₹x" header. Net is the sum of the trades' net after charges; trades without a net
 * are counted and named, never added as zero.
 */
export function closedSummary(rows = []) {
  const nets = rows.map(r => r?.p?.net_since_entry).filter(isNum).map(Number);
  const unknown = rows.length - nets.length;
  const net = nets.length ? nets.reduce((a, b) => a + b, 0) : null;
  const text = rows.length === 0 ? 'none' : net == null ? `net ${UNKNOWN}` : `net ${exactMoney(net, {sign: true})}${unknown ? ` · ${fmtInt(unknown)} net ${UNKNOWN}` : ''}`;
  return {count: rows.length, net, unknown, text,
    title: unknown ? `${fmtInt(unknown)} closed trade(s) have no net after charges yet; they are not added as zero` : 'Sum of the net after charges of the listed closed trades, from your trade record'};
}
export const noStop = row => (row.kind === 'open' ? !isNum(row.p.risk_now?.stop) : !isNum(row.p.stop));
export function matchesFilter(row, filter, ctx = {}) {
  if (filter === 'open') return row.kind === 'open';
  if (filter === 'closed') return row.kind === 'closed';
  if (filter === 'nostop') return noStop(row);
  if (filter === 'broken') return row.kind === 'closed' && closedReview(row.p).broken.length > 0;
  return true;
}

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
    // T-2622: the latest advice (plan exit reached, trailing stop hit) with its time; a target hit ranks below an early exit
    const advice = latestAdvisory(p, ctx.now);
    // T-3194 (owner 7 Nov: "Held past the rule stop" on a card that is up read like a telling-off): a restarted plan on a leg
    // in profit is a state, not an alarm
    if (advice?.why === 'planRestarted' && num(p.open_pnl ?? p.unrealised) > 0) return {word: advice.word, tier: 'info', why: advice.why, title: advice.title};
    if (advice && advice.rank >= 2) return {word: advice.word, tier: 'action', why: advice.why, title: advice.title};
    if (hasEventType(p, 'EARLY_EXIT_WARNING') || hasEventType(p, 'EARLY_EXIT')) return {word: 'EARLY EXIT', tier: 'action', why: 'earlyExit'};
    if (advice) return {word: advice.word, tier: 'action', why: advice.why, title: advice.title};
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
    const reason = p.underlying_reason || 'your trade record has no underlying quote for this leg';
    const shortReason = reason === 'market data collector quote has not been captured' ? 'quote not captured' : reason;
    return {text: `${name} spot not available · ${shortReason}`, title: `${name} spot not available: ${reason}`};
  }
  const stamp = p.underlying_as_of ? Date.parse(p.underlying_as_of) : NaN;
  const reading = timestampAge(p.underlying_as_of, Number(now));
  const seconds = reading.seconds;
  const age = seconds == null ? 'age not known' : `${ageText(seconds, Number(now))}${seconds < 86400 ? ' ago' : ''}`;
  const source = p.underlying_source || 'source not known';
  const timestamp = Number.isFinite(stamp) ? istStamp(stamp, true) : 'timestamp unavailable';
  const ageReason = seconds == null ? ` · ${p.underlying_reason || 'your trade record has no time for the underlying quote'}` : '';
  return {text: `${name} spot ${exactMoney(spot)} · ${age}`, title: reading.title || `${name} spot: underlying price, not the option premium · ${source} · ${timestamp}${ageReason}`};
}

// Owner 5 Nov 2026 02:00-02:06 ("redesign these cards for better layout and visibility"; "target and stop card already
// show most of the details"): an open leg's list card is glance-and-pick only. Name + ONE urgency chip, the P&L and the
// price now, ONE line that says whether to act (distance to the stop in force, the money at risk there), the expected
// change at the open when it is valued, and chips only for a near expiry or an MIS square-off. Entry, targets, trade R,
// product and the expiry date live in the detail panel (Targets & stop, Now, Your plan and GTT). A missing value is "—"
// or nothing, with its reason in the tooltip, never a sentence on the card. Segment-generic: buy and sell, options,
// futures and stocks (the side sets the direction).
export const NEAR_EXPIRY_SESSIONS = 3;   // owner 5 Nov: the expiry chip shows only from 3 sessions before the expiry
// a word in capitals ("STOP REACHED") in sentence case; a word already written in words keeps its own case ("Rule exit
// hit · Wed 10:17" stayed "wed" before, owner 5 Nov 03:08)
const sentenceCase = w => {
  const raw = String(w || '');
  if (/[a-z]/.test(raw)) return raw;
  const t = raw.toLowerCase();
  return t ? t.charAt(0).toUpperCase() + t.slice(1) : t;
};

/** The stop line of a list card: "Stop 594.30 · 4.4% away" (act when the Tracker said near, crit when passed). */
export function stopDistance(p = {}) {
  // the stop in force as Targets & stop shows it (lib/position-levels.js, T-2050); the money at it from tradeRisk
  const risk = tradeRisk(p), lv = levelReaders.positionLevels(p);
  const stop = num(lv.stop) ?? risk.stop, source = num(lv.stop) != null ? lv.source : risk.source;
  if (stop == null) return {text: 'No stop', tone: 'act', title: risk.title, risk};
  const ltp = num(p.ltp), sell = String(p.side || '').toUpperCase() === 'SELL' || num(p.quantity) < 0;
  const passed = ltp != null && (sell ? ltp > stop : ltp < stop);
  const away = ltp ? ((sell ? stop - ltp : ltp - stop) / ltp) * 100 : null;
  const words = passed ? 'passed' : away != null ? `${fixed(Math.abs(away), 1)}% away` : '';
  const side = sell ? 'above' : 'below';
  const where = passed ? `the price has passed it` : away != null ? `${fixed(Math.abs(away), 1)}% ${side} the price` : '';
  return {text: `Stop ${fixed(stop)}${words ? ` · ${words}` : ''}`, tone: passed ? 'crit' : hasEventType(p, 'STOP_NEAR') ? 'act' : undefined,
    title: `Your stop in force is ${exactMoney(stop)} (${stopSourceWord(source)})${where ? `, ${where}` : ''}.`, risk, stop, where};
}

/** The money at the stop in a few words: "₹4,200 at risk" / "keeps ₹1,800"; null (reason in `title`) when not known. */
export function riskWords(risk) {
  if (risk.state === 'ok') return {text: `${sentenceMoney(risk.value)} at risk`, tone: 'crit', title: risk.title};
  if (risk.state === 'locked') return {text: `keeps ${sentenceMoney(-risk.value)}`, tone: 'up', title: risk.title};
  return null;
}

/** The chips a list card may add: an expiry within NEAR_EXPIRY_SESSIONS sessions, an MIS square-off today. */
export function cardChips(p = {}, ctx = {}, chip = {}) {
  const today = istDay(ctx.now ?? Date.now());
  const expiry = /^\d{4}-\d{2}-\d{2}/.test(String(p.expiry || '')) ? String(p.expiry).slice(0, 10) : null;
  const info = expiry && today ? expiryInfo({expiry, today, sessionDays: ctx.config?.schedule?.session_days}) : null;
  const left = Number.isInteger(info?.sessionsLeft) ? info.sessionsLeft - (info.todayOpen === false ? 0 : 1) : null;
  const out = [];
  if (info?.known && chip.why !== 'expires' && (info.isExpiryDay || (left != null && left <= NEAR_EXPIRY_SESSIONS))) {
    out.push({key: 'expiry', text: expiryWords(info).replace(/ · .*$/, ''), tier: info.isExpiryDay ? 'action' : 'info', title: expiryWords(info)});
  }
  const so = String(p.product || '').toUpperCase() === 'MIS' && today ? squareOffOf(ctx.config, today, p.kind) : null;
  if (so) out.push({key: 'squareOff', text: so.time ? `Square-off ${so.time}` : 'Square-off —', tier: 'action',
    title: so.time ? `Zerodha MIS square-off${so.special ? ` (${so.special.name || 'special session'})` : ''}: an MIS leg still open then is closed by the broker` : so.reason});
  return out;
}

/** An open leg's list card (see above): every figure is the Tracker's; nothing here is computed into a decision. */
export function openCardView(p = {}, ctx = {}, chip = {}) {
  const priceStatus = positionPriceStatus(p, ctx.priceQuote, ctx.now);
  const stop = stopDistance(p);
  // owner 5 Nov 03:08: an advice chip says what happened AND where the stop in force is now, with the card's numbers
  const advice = ['trailHit', 'planExitReached', 'targetHit', 'planRestarted'].includes(chip.why);
  const still = advice && stop.stop != null ? `You still hold it; your stop in force is now ${exactMoney(stop.stop)}${stop.where ? `, ${stop.where}` : ''}.` : '';
  return {
    urgent: chip.tier && chip.tier !== 'info' ? {word: sentenceCase(chip.word), tier: chip.tier, title: [chip.title, still].filter(Boolean).join(' ') || undefined} : null,
    // the price's own time (a trade time, or when it was read), said once: off-market the Tracker's label alone
    now: {text: isNum(p.ltp) ? exactMoney(p.ltp) : DASH, stale: Boolean(priceStatus.stale),
      title: titleJoin(isOption(p) ? 'Premium now' : 'Price now', priceStatus.closed && priceStatus.title ? null : priceStatus.text, priceStatus.title)},
    stop, risk: riskWords(stop.risk), atOpen: atOpenText(p.at_open, p), gift: giftLegText(p.gift_read), chips: cardChips(p, ctx, chip),
    pnl: pnlEstimate(p), booked: bookedWords(p, ctx.strip?.view), stateLine: stateLineOf(p, ctx.feed),
  };
}

/** T-3194 / T-3201: the position's one state line, with its exit read from the shell's alerts feed (one word; a sound only when it crosses into hard to exit). */
export function stateLineOf(p = {}, feed = null) {
  if (!p.state_line) return null;
  const rows = Array.isArray(feed?.data?.active) ? feed.data.active : [];
  const row = rows.find(r => r && r.position_id != null && r.position_id === p.position_id);
  return row?.exit_read ? `${p.state_line} · ${row.exit_read}` : p.state_line;
}

/** T-3177: what the page's figures are called: "Today", or off-market and before the open the session they belong to. */
export const figuresDay = view => (view?.is_today === false && view.words ? view.words : 'Today');

/** T-3178: the closed list's title and empty line for that session. */
export const closedLaneTitle = view => (view?.is_today === false && view.words ? `Closed · ${view.words}` : 'Closed today');
export const closedLaneEmpty = view => (view?.is_today === false && view.words ? `No trades closed on ${view.words}` : 'No trades closed today');

/**
 * T-3177: the money this open leg already booked from lots sold, in words (it is not in the open figure, and never lost).
 * `booked_today` is the session of the leg's last fills read: today's only while the page's figures are today's.
 */
export function bookedWords(p = {}, view = null) {
  const latest = num(p.booked_today) ?? 0, older = num(p.booked_earlier) ?? 0;
  const today = view?.is_today === false ? 0 : latest, earlier = view?.is_today === false ? latest + older : older;
  const parts = [today ? `${sentenceMoney(today)} today` : '', earlier ? `${sentenceMoney(earlier)} earlier` : ''].filter(Boolean);
  return parts.length ? `booked ${parts.join(', ')}` : '';
}

/** Owner 5 Nov 2026: a leg whose fills were never stored has its P&L ESTIMATED by the trades service from the average
 * entry at the row price (gross_since_entry_basis starts ESTIMATE); the card says so and names the net if closed now.
 * null for a fills-basis figure. */
export function pnlEstimate(p = {}) {
  if (!/^ESTIMATE/.test(String(p.gross_since_entry_basis || '')) || !isNum(p.gross_since_entry)) return null;
  const net = isNum(p.net_since_entry_estimate) ? `; if closed now about ${sentenceMoney(p.net_since_entry_estimate, {sign: true})} after estimated charges` : '';
  return {text: 'estimate', title: `Estimate from your average entry (fills not stored for this trade), before charges${net}`};
}

export function rowView(row, ctx = {}) {
  const p = row.p;
  const name = displayNameOf(p);
  const product = p.product ? String(p.product).toUpperCase() : null;
  const chip = rowChip(row, ctx);
  if (row.kind === 'open') {
    const qty = num(p.quantity), lot = num(p.lot_size);
    const lots = qty != null && lot ? `${fmtInt(Math.abs(qty) / lot)} lot${Math.abs(qty) / lot === 1 ? '' : 's'}` : qty != null ? `qty ${fmtInt(Math.abs(qty))}` : DASH;
    // owner 5 Nov 03:08: the card's own tooltip is the contract facts the card leaves out, nothing generic
    const expiry = /^\d{4}-\d{2}-\d{2}/.test(String(p.expiry || '')) ? istDateWeekday(String(p.expiry).slice(0, 10)) : '';
    const facts = [name, p.side, qty != null && lot ? `${lots} (${fmtInt(Math.abs(qty))})` : lots, product,
      isNum(p.avg_price) ? `avg ${exactMoney(p.avg_price)}` : null, expiry ? `expiry ${expiry}` : null];
    return {name, product, chip, metric: sentenceMoney(openPnlOf(p), {sign: true}), metricValue: openPnlOf(p),
      sub: [p.side, lots, product].filter(Boolean).join(' · '), title: titleJoin(facts), card: openCardView(p, ctx, chip)};
  }
  // net trade R (T-400); a Tracker without r_net still sends the gross multiple, labelled as gross
  const r = isNum(p.r_net) ? `${fmtTradeR(p.r_net)} net` : isNum(p.r_multiple) ? `${fmtTradeR(p.r_multiple)} gross` : `trade R ${UNKNOWN}`;
  const entryDay = istDay(p.entry_at), exitDay = istDay(p.exit_at);
  const when = `${exitDay === istDay(ctx.now ?? Date.now()) ? '' : `${exitDay?.slice(5) || ''} `}${entryDay && entryDay !== exitDay ? `${entryDay.slice(5)} ` : ''}${istHM(p.entry_at) || DASH}→${istHM(p.exit_at) || DASH}`;
  return {name, product, chip, metric: isNum(p.net_since_entry) ? exactMoney(p.net_since_entry, {sign: true}) : isNum(p.gross_since_entry) ? exactMoney(p.gross_since_entry, {sign: true}) : unavailableText(p.gross_since_entry_reason || 'your trade record did not send the profit or loss since entry'), metricValue: num(p.net_since_entry) ?? num(p.gross_since_entry),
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
  if (!checks) return {checks: [], broken: [], learn: unavailableText('your trade record has no rule review for this trade'), available: false};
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
      text: unavailableText(p.fills_reason || 'your trade record has the leg totals, not each fill')};
  }
  // T-2809: a carried leg's entry fills of an earlier session carry that session: shown with its date
  const rows = p.fills.map((f, i) => ({key: `${f.trade_id ?? 'fill'}-${i}`,
    time: (f.carried && istDate(f.time) ? `${istDate(f.time)} ` : '') + (istHMS(f.time) || DASH), side: f.side || DASH,
    qty: isNum(f.qty) ? fmtInt(f.qty) : DASH, price: fixed(f.price), tradeId: f.trade_id ?? DASH, orderId: f.order_id ?? DASH,
    effect: f.effect === 'OPEN' ? (f.carried ? `entry (${f.session ? istDate(`${f.session}T12:00:00+05:30`) : 'earlier'} session)` : 'entry')
      : f.effect === 'CLOSE' ? 'exit' : DASH}));
  const count = isNum(p.fill_count) ? Number(p.fill_count) : rows.length;
  return {available: true, rows, count, text: `${fmtInt(count)} Kite fill${count === 1 ? '' : 's'} (from your trade record, the same fills as the leg figures)`};
}

/** T-391.BE3 exit source of a closed leg, from the Tracker's order evidence only (Kite placed_by), never the exit time. */
export function exitSourceOf(t = {}) {
  const s = t.exit_source;
  if (!s) return null;   // older payload: the field is not sent
  if (s === 'YOUR_ORDER') return {source: s, broker: false, text: 'Exit by your order (Kite order placed by your account)'};
  if (s === 'BROKER_MIS_SQUARE_OFF' || s === 'BROKER_PLACED') {
    const c = t.square_off_charge;
    const charge = c && isNum(c.total)
      ? `square-off charge ${exactMoney(c.total)} (${fmtInt(c.orders)} order${c.orders === 1 ? '' : 's'} × ${sentenceMoney(Number(c.rupees_per_order))} + ${c.gst_pct}% GST, broker_rules.yaml) is in the net`
      : `square-off charge ${UNKNOWN}${c?.reason ? ` (${c.reason})` : ''}`;
    return {source: s, broker: true,
      text: `${s === 'BROKER_MIS_SQUARE_OFF' ? 'Exit by broker MIS square-off' : 'Exit order placed by the broker'} (Kite order placed by someone other than your account) · ${charge}`};
  }
  return {source: 'UNKNOWN', broker: null, text: `Exit source ${UNKNOWN}${t.exit_source_reason ? `: ${t.exit_source_reason}` : ''}`};
}

/** A closed MIS leg that ended at or after the MIS square-off time may be the broker square-off. With the Tracker's
 * exit source (T-391.BE3) the fact states it; without one (UNKNOWN or an older payload) it stays "possibly". */
export function squareOffFact(t = {}, config = {}) {
  const src = exitSourceOf(t);
  if (src?.broker === true) return src.text;
  if (src?.broker === false) return null;
  if (String(t.product || '').toUpperCase() !== 'MIS' || !t.exit_at) return null;
  const why = src ? src.text : unavailableText('exit source not recorded');
  // T-2181: a leg closed on a special session is judged only against that day's own cited Zerodha time (config/context
  // facts.misToday, T-2180); without one the square-off time is not known, never the regular-day time.
  const exitDay = istDay(t.exit_at), {time: mis, special, evidence} = squareOffOf(config, exitDay, t.kind);
  if (special && !mis) {
    return `Closed at ${istHM(t.exit_at)} on a special session (${special.name || exitDay}): the Zerodha MIS square-off time for it is ${UNKNOWN} (Zerodha has not published it; the regular-day time does not apply), so a broker square-off cannot be ruled out (${why}).`;
  }
  if (!mis) return null;
  if (istHM(t.exit_at) < mis) return null;
  const f = config.facts;
  return `Closed at ${istHM(t.exit_at)}, at or after the Zerodha MIS square-off ${mis}${evidence ? ` (${special.name || 'special session'}, ${evidence.title})` : ''}: possibly an exit by broker square-off (${why}). Charges model may be incomplete${isNum(f.squareOffCharge) ? ` (RMS ${sentenceMoney(f.squareOffCharge)} + ${f.squareOffGstPct ?? DASH}% GST per order is not in costs.yaml)` : ''}.`;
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
 * flagged as a data problem, not drawn as a normal day. T-3089: `cells` = analytics booked_calendar.days (booked after
 * charges); `openToday` = its open_today figure, drawn on that date only and only on a trading day.
 */
export function tradingMonth(month, schedule, cells = [], openToday = null) {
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
    const trading = kind !== 'weekend' && kind !== 'holiday';
    week.push({date, day: d, kind, net: c?.net_pnl ?? null, gross: c?.gross ?? null, charges: c?.charges ?? null, sells: c?.n_sells ?? 0, partSales: c?.n_part_sales ?? 0,
      unpriced: c?.n_unpriced ?? 0, chargesUnknown: c?.n_charges_unknown ?? 0, older: c?.n_older ?? 0, open: trading && openToday?.date === date ? openToday : null, recorded: Boolean(c), conflict: Boolean(c) && !trading});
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

export function readPlan({view}) {
  return {positions: true, trades: true, analytics: view === 'performance'};
}

/**
 * T-796 (user 15 Oct 12:50 "Trades values are completely mismatching"): Kite's Positions tab shows ONE row per contract,
 * averaged over every buy of the day and with P&L that includes lots already sold; MIA shows legs (FIFO), so an open leg's
 * average and P&L differ from Kite's on purpose. This puts Kite's own figures next to MIA's, labelled with their basis,
 * and compares the day totals. Read-only; nothing is corrected or hidden.
 * kiteBody: server GET /kite/positions ({net: [...]}); positionsBody: Tracker personal positions ({day, items}).
 */
export function kiteReconcile(kiteBody, positionsBody, read = {}) {
  const rows = Array.isArray(kiteBody?.net) ? kiteBody.net.filter(r => r && typeof r.tradingsymbol === 'string') : null;
  if (!rows) return {state: 'unavailable', text: `Reconcile: ${UNAVAILABLE}`, title: 'Kite positions could not be read.', bySymbol: {}};
  // T-825 (16 Oct 06:15: "Kite ₹15,100 · MIA ₹0 · MISMATCH" before the open): only the same session is ever compared.
  // (1) the latest Kite read failed: the kept rows are the last good read, not now; (2) that read is from another IST
  // day than MIA's day block; (3) before the open Kite can still list the previous session's closed positions while MIA's
  // figure for its book is already on the new day, with no trades. Each says why instead of a false MISMATCH.
  const readAt = isNum(read?.at) ? Number(read.at) : null;
  const miaDay = positionsBody?.day?.date || null;
  const notNow = (text, title) => ({state: 'not-comparable', bySymbol: {}, kiteTotal: null, miaTotal: null, text, title});
  if (read?.error) {
    return notNow('Reconcile: Kite not read now', `The latest Kite positions read failed (${read.error})${readAt ? `; the last good read was at ${istHM(readAt)}` : ''}. Nothing is compared until Kite answers again; reconnect Kite in Settings if this continues.`);
  }
  // T-3177 (owner 7 Nov 07:15: "match" while Kite's own book had reset to +29,073): a kept answer past its session's own
  // day is the last known book, not what Kite shows now, so nothing is compared with it (the broker says which)
  if (kiteBody.book_current === false) {
    const when = kiteBody.as_of ? `${istDateWeekday(istDay(kiteBody.as_of))} ${istHM(kiteBody.as_of)}` : UNKNOWN;
    return notNow(`Reconcile: Kite not read since ${when}`, `The last Kite read was at ${when}, on the book of ${kiteBody.book_session || 'an earlier session'}. Kite resets its book for the next session, so its screen may now show only the open lots; nothing is compared until the next read, at your Kite login or the pre-open.`);
  }
  if (readAt && miaDay && istDay(readAt) !== miaDay) {
    return notNow('Reconcile: not comparable', `Kite's last read is from ${istDay(readAt)} and your trade record's day is ${miaDay}: different sessions are never compared.`);
  }
  const day0 = positionsBody?.day || {};
  // T-3178: "before the open" is the Tracker's day.view (shared.session), not a clock here. A book still on the session of the
  // page's figures is compared: Saturday's flat Kite book against Friday's booked money is a real check.
  const beforeOpen = day0.view?.is_today === false && day0.kite_book?.session !== day0.view.session;
  if (beforeOpen && rows.length && rows.every(r => !Number(r.quantity)) && !Number(day0.trades) && !Number(day0.open_legs)) {
    return notNow('Reconcile: from the open', "Before the open Kite still lists the previous session's closed positions (cleared at its beginning-of-day reset) while today has no trades yet; the reconcile starts once today's trades exist.");
  }
  // Kite's positions API prices open quantity at its own last_price, which lags the tick stream by seconds (15 Oct:
  // 205.20 there vs 200.65 in a fresh quote). Comparing totals at two different prices is not a reconcile, so Kite's open
  // quantity is re-priced at the SAME live price MIA uses; what is left is fills and quantities only.
  const live = {};
  let miaOpen = 0, miaOpenKnown = true;
  for (const it of Array.isArray(positionsBody?.items) ? positionsBody.items : []) {
    if (String(it?.status || '').toUpperCase() !== 'OPEN' || !it.tradingsymbol) continue;
    if (isNum(it.ltp)) live[String(it.tradingsymbol).toUpperCase()] = Number(it.ltp);
    // MIA's open legs at the SAME live price (the Tracker's day total uses its own, older price). T-3043 (live 6 Nov:
    // "Δ ₹14,600", exactly M&M 3150 CE: 200 of 400 sold at 135, the rest open): Kite's P&L counts lots sold; T-3177:
    // those part exits are in day.kite_book.booked, with the closed legs, for the session Kite's book is on.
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
  // T-2260: a carried position is compared too. T-3177: MIA's side is the Tracker's figure for Kite's book (kite_book:
  // booked in that book's session + open lots), never the off-market day net of a session the book has left.
  const book = positionsBody?.day?.kite_book || {};
  const miaTotal = isNum(book.booked) && miaOpenKnown ? Number(book.booked) + miaOpen : isNum(book.gross) ? Number(book.gross) : null;
  if (miaTotal == null) return {state: 'unavailable', bySymbol, kiteTotal, text: `Reconcile: ${UNAVAILABLE}`, title: 'The day total in your trade record is not read yet.'};
  const diff = miaTotal - kiteTotal;
  const tolerance = 1 + rows.length * 0.5;   // rupee rounding only: both sides now use the same prices
  const ok = Math.abs(diff) <= tolerance;
  return {state: ok ? 'match' : 'mismatch', bySymbol, kiteTotal, miaTotal, diff,
    text: `Reconcile: Kite ${sentenceMoney(kiteTotal)} · MarketMind ${sentenceMoney(miaTotal)} · ${ok ? 'match' : `MISMATCH (Δ ${sentenceMoney(Math.abs(diff))})`}`,
    // the pill's words (live 23 Oct: "Reconcile: Kite ₹3,990 · N…" was cut in its 160 px slot): the verdict and the gap;
    // both totals are in its tooltip and the breakdown it opens
    short: ok ? 'Reconcile: match' : `Reconcile: Δ ${sentenceMoney(Math.abs(diff))}`,
    title: `Day P&L before charges at the same live prices${repriced ? ` (Kite's ${repriced} open position${repriced > 1 ? 's' : ''} re-priced from its lagging positions price)` : ''}. Kite sums its positions (includes lots sold today); MarketMind adds closed legs, open legs and the lots already sold from open legs. ${ok ? 'They agree.' : 'They differ by more than rounding: the fills or quantities differ; press Sync now and check the fills.'}`};
}

/** One line for an open leg: Kite's own position figures and why they differ from the leg's FIFO figures (T-796). */
export function kitePositionLine(kite, p) {
  const k = kite?.bySymbol?.[String(p?.tradingsymbol || '').toUpperCase()];
  if (!k || k.avg == null) return null;
  const sold = isNum(k.sold) && k.sold > 0 ? `; includes ${fmtInt(k.sold)} sold today` : '';
  // T-2228: a carried position's Kite average also counts the lots carried from an earlier session, never "today's buys" only
  const carried = Boolean(p?.carried) || (isNum(k.overnight) && k.overnight !== 0);
  const what = carried ? "the lots carried from an earlier session and today's buys" : "all of today's buys";
  return `Kite position: average ${exactMoney(k.avg)}${isNum(k.pnl) ? `, P&L ${exactMoney(k.pnl, {sign: true})}${k.repriced ? ' at the live price' : ''}` : ''} (${what}${sold}). MarketMind shows the lots still open (oldest lots sold first).`;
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
    const realised = (open ? num(p.booked_today) : num(p.realised)) ?? (open ? 0 : num(p.gross_pnl));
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
      open.length ? `MarketMind shows ${open.length} open FIFO leg${open.length === 1 ? '' : 's'}${open.map(leg => leg.avg === null ? '' : ` at ${fixed(leg.avg)}`).join('')}, after earlier lots were sold.` : 'MarketMind shows the closed FIFO legs separately.',
      'Day P&L adds closed legs and open lots at the same live prices, before charges.',
      row.kite?.repriced ? 'Kite P&L is re-priced from its lagging position quote to the live price in your trade record.' : '',
      !row.legs.length ? 'The leg details are not in your trade record yet; see the unallocated total below.' : '',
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


/**
 * T-2764 (owner 4 Nov; few words 5 Nov 02:00): a held leg's expected change at the GIFT NIFTY implied open, as the
 * Tracker served it (trades.at_open; every figure is the server's): ONE figure "At open ≈ +₹4,200" when valued (owner
 * 5 Nov 03:00: three figures on a card read as a sum), tone up/down. Owner 5 Nov 03:08: the tooltip is ONE plain
 * sentence with the same numbers: "If NIFTY opens ~+1.7% from its 4 Nov close (23,960.60), this option likely changes
 * by about +₹21,980 (between +₹8,217 and +₹37,170). Option model with IV 14.4% (from entry). ..." (the leg `p` names
 * the underlying and the kind); a beta-1 leg adds that it assumes the move of NIFTY. Not valued: {valued: false, text
 * "At open —"} with the reason as the tooltip (the list card then shows nothing). No estimate = null. Advisory only.
 */
const IV_WORDS = {'entry IV of the rule levels': 'from entry', 'IV from last option price': "from the option's last price"};
const gapWords = gap => (isNum(gap) ? `~${signedNumber(gap, 1, '%')}` : 'as GIFT NIFTY implies');
const researchEnd = label => `Research estimate${/APPROXIMATE/i.test(label || '') ? ' (approximate basis)' : ''}; advisory only.`;
export function atOpenText(a, p = {}) {
  if (!a || typeof a !== 'object') return null;
  const label = a.label || 'RESEARCH';
  if (!isNum(a.rupees)) {
    const why = a.unavailable || (a.legs_not_valued ? `${fmtInt(a.legs_not_valued)} held leg${a.legs_not_valued === 1 ? '' : 's'} could not be valued` : '');
    return why ? {valued: false, text: 'At open —', label, title: `At the open: not estimated (${plainText(why)}). ${researchEnd(label)}`} : null;
  }
  const r = Array.isArray(a.range_rupees) && a.range_rupees.length === 2 && a.range_rupees.every(isNum) ? a.range_rupees : null;
  const inp = a.inputs || {};
  const kindCode = String(p.kind || '').toUpperCase();
  const kind = isOption(p) ? 'option' : kindCode === 'FUTURE' ? 'future' : kindCode === 'EQUITY' ? 'stock' : 'position';
  const under = p.underlying || (kind === 'stock' ? displayNameOf(p) : '') || '';
  const nifty = !under || /^NIFTY( 50)?$/i.test(String(under));   // no underlying named: NIFTY's own move is the sentence
  const from = !isNum(inp.spot) ? '' : inp.spot_kind === 'close' && inp.spot_date ? ` from its ${istDate(inp.spot_date)} close (${fixed(inp.spot)})`
    : inp.spot_kind === 'live' ? ` from its live price (${fixed(inp.spot)})` : ` from its last traded price (${fixed(inp.spot)})`;
  // T-2813 (5 Nov gap study): a measured beta says how much of NIFTY's gap the underlying takes; none = assumed the same
  const measured = !nifty && isNum(a.beta) && a.beta !== 1;
  const how = measured ? `moves about ${fixed(a.beta, 2)}× as much` : 'moves the same';
  const move = nifty ? `If NIFTY opens ${gapWords(a.gap_pct)}${from}` : `If NIFTY opens ${gapWords(a.gap_pct)} and ${under} ${how}${from}`;
  const range = r ? ` (between ${sentenceMoney(r[0], {sign: true})} and ${sentenceMoney(r[1], {sign: true})})` : '';
  const model = kind === 'option' && isNum(inp.iv) ? ` Option model with IV ${fixed(Number(inp.iv) * 100, 1)}% (${IV_WORDS[inp.iv_source] || plainText(inp.iv_source || 'source not given')}).`
    : kind === 'future' ? ' A future moves point for point with its underlying.' : '';
  const note = measured ? ` Ratio measured from ${under}'s opens over 2 years (RESEARCH)${a.assumption ? `; ${plainText(a.assumption)}` : ''}.` : '';
  const low = /explains little/i.test(String(a.assumption || ''));
  const beta = measured ? note : !nifty && a.assumption ? (low ? ` ${plainText(a.assumption)}.` : ` Assumes ${under} moves like NIFTY (no beta is measured).`) : '';
  return {valued: true, text: `At open ≈ ${sentenceMoney(a.rupees, {sign: true})}`, label,
    tone: Number(a.rupees) > 0 ? 'up' : Number(a.rupees) < 0 ? 'down' : undefined,
    title: `${move}, this ${kind} likely changes by about ${sentenceMoney(a.rupees, {sign: true})}${range}.${model}${beta} ${researchEnd(label)}`};
}

/** Owner 5 Nov 03:08: the book's expected-open tooltip, ONE sentence with the line's numbers (the Tracker's at_open
 * block): "If NIFTY opens ~+1.7% (GIFT NIFTY, approximate): your 4 held legs change by about +₹1,03,424, likely between
 * +₹35,993 and +₹1,85,751. Research estimate, not scored yet; advisory only." No estimate: its reason. */
// T-2959: `noun` names what the block values: the Trades book's "held leg" or the Holdings page's "holding"
export function atOpenBookTitle(g, {noun = 'held leg'} = {}) {
  if (!g || typeof g !== 'object') return '';
  if (g.status !== 'OK' || !isNum(g.implied_gap_pct)) return plainText(g.reason || g.line || '');
  const approx = /APPROXIMATE/i.test(`${g.basis_source || ''} ${g.label || ''}`);
  const head = `If NIFTY opens ${gapWords(g.implied_gap_pct)} (GIFT NIFTY${approx ? ', approximate' : ''})`;
  const n = num(g.legs_valued) ?? 0, skipped = num(g.legs_not_valued) ?? 0, beta = num(g.legs_assumed_beta) ?? 0;
  const r = Array.isArray(g.range_rupees) && g.range_rupees.length === 2 && g.range_rupees.every(isNum) ? g.range_rupees : null;
  const one = String(noun).split(' ').pop();   // "leg" / "holding" for the could-not-be-valued count
  const money = isNum(g.rupees) ? `: your ${fmtInt(n)} ${noun}${n === 1 ? '' : 's'} change${n === 1 ? 's' : ''} by about ${sentenceMoney(g.rupees, {sign: true})}${r ? `, likely between ${sentenceMoney(r[0], {sign: true})} and ${sentenceMoney(r[1], {sign: true})}` : ''}.`
    : `: none of your ${noun}s could be valued.`;
  const s = g.summary || {};
  const scored = !isNum(s.sessions) || !s.sessions ? 'not scored yet'
    : isNum(s.proven_after_sessions) && s.sessions < s.proven_after_sessions ? `scored on ${fmtInt(s.sessions)} of ${fmtInt(s.proven_after_sessions)} sessions` : `scored on ${fmtInt(s.sessions)} sessions`;
  return [`${head}${money}`, beta ? `${fmtInt(beta)} of them assume${beta === 1 ? 's' : ''} the underlying moves like NIFTY.` : '',
    isNum(g.rupees) && skipped ? `${fmtInt(skipped)} ${one}${skipped === 1 ? '' : 's'} could not be valued.` : '',
    `Research estimate, ${scored}; advisory only.`].filter(Boolean).join(' ');
}
