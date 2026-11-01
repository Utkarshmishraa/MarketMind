// T-2507 wave 1 (audit M3): the ONE web calendar of exchange days. Pure ES module, no imports, so the Desk's CommonJS
// logic (lib/desk-logic) can require it too. Whether a day is a session is never decided here: it is the server's one
// schedule reader's answer (core/market_schedule.py), served with the schedule in the Orchestrator's config/context payload
// as schedule.session_days ({days: {ISO date: OPEN | WEEKEND | HOLIDAY | SPECIAL_PENDING}, special: {...}}, T-1641), so a
// served special session (Muhurat Sun 8 Nov 2026) is a session and the browser holds no weekday or holiday rule. A day the
// answers do not cover is unknown: walks stop and counts are null (shown as not available), never a guess.
// Replaces: dashboard/schedule.js (calendar half), market-insight/model.js (addDays, dayLabel, an unused isTradingDay,
// tradingSessions, expiryInfo), session/model.js (addDays, tradingDaysTo), desk-day.js tradingDaysBetween.

const IST_OFFSET_MS = 5.5 * 3600 * 1000;
const DAY_MS = 86400000;
const ISO_DAY = /^\d{4}-\d{2}-\d{2}$/;
const DAY_NAMES = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

export const isIsoDay = v => typeof v === 'string' && ISO_DAY.test(v);

/** {date: 'YYYY-MM-DD', minutes (fractional, with seconds), weekday 0=Sun} in IST, or null. */
export function istNow(value) {
  const t = value instanceof Date ? value.getTime() : typeof value === 'number' ? value : Date.parse(value);
  if (!Number.isFinite(t)) return null;
  const ist = new Date(t + IST_OFFSET_MS);
  return {date: ist.toISOString().slice(0, 10), weekday: ist.getUTCDay(),
    minutes: ist.getUTCHours() * 60 + ist.getUTCMinutes() + ist.getUTCSeconds() / 60};
}

/** "HH:MM" -> minutes after midnight, or null. */
export const hm = text => {
  const m = /^(\d{1,2}):(\d{2})$/.exec(String(text ?? '').trim());
  return m ? Number(m[1]) * 60 + Number(m[2]) : null;
};
/** Minutes after midnight -> "HH:MM" ('' when not a number). */
export const hmText = minutes => (Number.isFinite(minutes)
  ? `${String(Math.floor(minutes / 60)).padStart(2, '0')}:${String(Math.floor(minutes % 60)).padStart(2, '0')}` : '');

/** The ISO day `n` calendar days after (before, when negative) `iso`. */
export const addDays = (iso, n) => new Date(Date.parse(`${iso}T00:00:00Z`) + n * DAY_MS).toISOString().slice(0, 10);

/** "Tue 13 Oct" (the same words as lib/ist-format.js istDateWeekday); '' for a value that is not an ISO day. */
export const dayLabel = iso => {
  if (!isIsoDay(iso)) return '';
  const d = new Date(`${iso}T00:00:00Z`);
  return `${DAY_NAMES[d.getUTCDay()]} ${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]}`;
};

/** The answers map from either the whole session_days block or its `days` map. */
const answersOf = sessionDays => {
  const a = sessionDays && typeof sessionDays === 'object' ? (sessionDays.days && typeof sessionDays.days === 'object' ? sessionDays.days : sessionDays) : null;
  return a;
};
/** The reader's answer for one day (OPEN | WEEKEND | HOLIDAY | SPECIAL_PENDING), or null when it is not covered. */
export const dayState = (sessionDays, iso) => {
  const a = answersOf(sessionDays);
  return a && typeof a[iso] === 'string' ? a[iso] : null;
};
const CLOSED = new Set(['WEEKEND', 'HOLIDAY']);

/**
 * Sessions from `from` to `to`, both included (today counts while it is a session); null when a day on the way is not
 * covered or not settled (SPECIAL_PENDING), so a count is never a guess. The one walk behind the Options expiry count,
 * the Checks expiry line and the Desk's carried-idea days to expiry (which counts from the day after today).
 */
export function tradingSessions(from, to, sessionDays) {
  if (!isIsoDay(from) || !isIsoDay(to) || !answersOf(sessionDays) || to < from) return null;
  let n = 0;
  for (let d = from, i = 0; d <= to && i < 400; d = addDays(d, 1), i += 1) {
    const state = dayState(sessionDays, d);
    if (state === 'OPEN') n += 1;
    else if (!CLOSED.has(state)) return null;
  }
  return n;
}

/** The served special session on `iso` (its own era, e.g. Muhurat Sun 8 Nov 2026), or null: the server reader's answer. */
export const specialSession = (schedule, iso) => schedule?.session_days?.special?.[iso] || null;

/** T-2180: the server's cited special-session Zerodha MIS answer (config/context facts.misToday, the one reader
 *  market_contracts/broker_mis.py) for ``iso``, else null (fail closed: no citation, another day or not special). */
export function misOfDay(config, iso) {
  const m = config?.facts?.misToday;
  return m && m.day === iso && m.special === true && Array.isArray(m.evidence) && m.evidence.length ? m : null;
}

/** T-2507: the Zerodha MIS square-off time that applies to a leg of `kind` (OPTION, FUTURE or a stock) on `iso`:
 *  on a served special session only that day's own cited answer counts (T-2181; stocks only when both stock times
 *  agree), else the regular-day time the server serves (config/context facts.misFo). {time, special, evidence?} or
 *  {time: null, special, reason}. */
export function squareOffOf(config, iso, kind) {
  const special = specialSession(config?.schedule, iso);
  const fo = ['OPTION', 'FUTURE'].includes(String(kind || '').toUpperCase());
  if (special) {
    const day = misOfDay(config, iso);
    if (!day) return {time: null, special, reason: 'Zerodha has not published the square-off time for this special session'};
    const time = fo ? day.fo || null : day.cas_stocks && day.cas_stocks === day.non_cas_stocks ? day.cas_stocks : null;
    return time ? {time, special, evidence: day.evidence[0]} : {time: null, special, reason: 'no square-off time for this kind of leg'};
  }
  const time = config?.facts?.misFo || null;
  return time ? {time, special: null} : {time: null, special: null, reason: 'square-off time not served'};
}

/** T-2507: days to expiry in plain words from expiryInfo(): "Expires today", "Expires tomorrow", "Expires in 3
 *  sessions", or the date when the session count is not known. Null when the expiry is not known. */
export function expiryWords(info) {
  if (!info?.known) return null;
  if (info.isExpiryDay) return 'Expires today';
  const left = info.sessionsLeft;   // the sessions from today to the expiry, both included (today only when it is one)
  // 1 Nov (owner: "it says tomorrow, expiry is on 3rd"): on a weekend or holiday today is not a session, so every
  // session in the count is still ahead; "tomorrow" only when the expiry is tomorrow's date, and the date is shown
  const after = Number.isInteger(left) ? left - (info.todayOpen === false ? 0 : 1) : null;
  const date = info.label ? ` · ${info.label}` : '';
  if (after === 1) return info.calendarDaysLeft === undefined || info.calendarDaysLeft === 1 ? `Expires tomorrow${date}` : `Expires next session${date}`;
  if (Number.isInteger(after) && after >= 2) return `Expires in ${after} sessions${date}`;
  return `Expires ${info.label}`;
}

/** The era whose windows apply on `iso`: a served special session's own era, else the effective-dated era. */
export function eraFor(schedule, iso) {
  const special = specialSession(schedule, iso);
  if (special) return special;
  const eras = Array.isArray(schedule?.eras) ? schedule.eras : [];
  return eras.find(e => e && typeof e.valid_from === 'string' && e.valid_from <= iso && (!e.valid_to || iso <= e.valid_to)) || null;
}

const SERVED_STATES = new Set(['OPEN', 'HOLIDAY', 'WEEKEND']);
const UNVERIFIED_WHY = {
  SPECIAL_PENDING: iso => `special session ${iso} has timings pending (not a trading day until they are verified)`,
  UNKNOWN: iso => `holiday calendar not verified for ${iso.slice(0, 4)}`,
};

/** OPEN | HOLIDAY | WEEKEND | UNVERIFIED with reasons, as the server's schedule reader answered for `iso`. */
export function dayStatus(schedule, iso) {
  const reasons = [];
  const era = eraFor(schedule, iso);
  if (!schedule) reasons.push('session schedule unreadable (config/session_schedule.yaml)');
  else if (!era) reasons.push(`no session schedule row covers ${iso}`);
  else if (!era.verified_on || !(era.sources || []).length) reasons.push(`schedule era ${era.id} has no verified_on/sources`);
  const answer = schedule?.session_days?.days?.[iso];
  if (!schedule?.session_days) reasons.push('session days unreadable (config/session_days.json)');
  else if (!answer) reasons.push(UNVERIFIED_WHY.UNKNOWN(iso));
  else if (!SERVED_STATES.has(answer)) reasons.push((UNVERIFIED_WHY[answer] || UNVERIFIED_WHY.UNKNOWN)(iso));
  if (reasons.length) return {state: 'UNVERIFIED', reasons, era};
  return {state: answer, reasons, era};
}

/** The next (step +1) or previous (step -1) trading day after/before `iso`; null when the calendar cannot say. */
export function nearestSession(schedule, iso, step = 1) {
  let day = iso;
  for (let n = 0; n < 15; n += 1) {
    day = addDays(day, step);
    const st = dayStatus(schedule, day);
    if (st.state === 'OPEN') return day;
    if (st.state === 'UNVERIFIED') return null;
  }
  return null;
}

/** The next (step 1) or previous (step -1) session from `iso` in the reader's day answers: {day}, or {day: null,
 *  missing: the first day the answers do not cover or settle}. The Desk's carry and earlier-alert walks. */
export function sessionStep(sessionDays, iso, step = 1) {
  let d = iso;
  for (let i = 0; i < 20; i += 1) {
    d = addDays(d, step);
    const st = dayState(sessionDays, d);
    if (st === 'OPEN') return {day: d, missing: null};
    if (!CLOSED.has(st)) return {day: null, missing: d};
  }
  return {day: null, missing: d};
}

/** The previous OPEN session in the server's day answers; null when the calendar stops covering the walk. */
export function previousSessionDay(iso, sessionDays, maxDays = 15) {
  const answers = answersOf(sessionDays);
  if (!answers || !isIsoDay(String(iso || ''))) return null;
  let day = iso;
  for (let n = 0; n < maxDays; n += 1) {
    day = addDays(day, -1);
    const state = answers[day];
    if (state === 'OPEN') return day;
    if (typeof state !== 'string') return null;
  }
  return null;
}

/**
 * Expiry as Kite lists it (the contract's real date; never inferred from a weekday rule, instruments.yaml) with the
 * holiday it was moved for: when the next calendar day is an exchange holiday (the reader's HOLIDAY: a weekday that is
 * not a session), the series expires on the previous trading day (NSE/FAOP/68747: Mon 19 Oct because 20 Oct is a
 * holiday). `sessionDays`: the reader's day answers (config route `session_days`). `sessionsLeft` counts today.
 */
export function expiryInfo({expiry, today, sessionDays, nextExpiry = null}) {
  if (!isIsoDay(expiry)) return {known: false, reason: 'expiry not in the Insight payload'};
  const covered = dayState(sessionDays, expiry) !== null;
  const next = addDays(expiry, 1);
  const shift = covered && dayState(sessionDays, next) === 'HOLIDAY' ? {holiday: next, label: dayLabel(next)} : null;
  const sessionsLeft = covered && isIsoDay(today) ? tradingSessions(today, expiry, sessionDays) : null;
  return {
    known: true, date: expiry, label: dayLabel(expiry), isExpiryDay: today === expiry, shift, sessionsLeft,
    todayOpen: isIsoDay(today) && covered ? dayState(sessionDays, today) === 'OPEN' : undefined,
    calendarDaysLeft: isIsoDay(today) ? Math.round((Date.parse(`${expiry}T00:00:00Z`) - Date.parse(`${today}T00:00:00Z`)) / 86400000) : undefined,
    holidaysKnown: covered,
    holidaysReason: !covered ? `the verified session calendar does not cover ${expiry} (session_days.json)`
      : sessionsLeft === null && isIsoDay(today) ? `the verified session calendar does not cover every day from ${today}`
        : sessionsLeft === null ? "today's date is not known" : '',
    next: isIsoDay(nextExpiry) ? {date: nextExpiry, label: dayLabel(nextExpiry)} : null,
  };
}

/** The next listed expiry after `expiry`, from any loaded payload that lists expiries (never invented). */
export function nextListedExpiry(expiry, ...lists) {
  const all = lists.flat().filter(isIsoDay).sort();
  return all.find(d => d > expiry) || null;
}
