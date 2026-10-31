// T-2507 (design 8.1 Readiness and 8.4.4): "can I trade?" in one place.
//   1. The before-you-trade checks (moved here from System › Checks, components/session/model.js, with the SAME pass
//      rules; tests/t2507-readiness.test.js keeps one test per check): the routine of the day, the F&O ban list, the
//      calendar and expiries, today's data, the start-of-day cash read, services and the session recorder. The Kite
//      login check is lib/kite-state.js kiteState, worded by components/system/health-summary.js kiteItem.
//   2. checkItem: a check as a System › Health item (level act / watch / info, a short state, the full text, what to do).
//   3. readiness(items): the one verdict, "Ready" or "1 to fix: <worst item>", read by the header chip and the Health KPI.
// Pure; every input is a read body the System page already makes. Nothing here approves, sizes, sends or orders anything.
import {ageSeconds, ageText, istClock, timestampAge} from './ist-format.js';
import {serviceLabel} from './service-labels.js';
import {KITE_TOKEN} from './kite-state.js';
import {accountCash} from './account-cash.js';
import {newestTime} from './ui-core/viewer-prefs.js';
import {UNAVAILABLE} from './missing-words.js';
import {plainText} from './plain-words.js';
import {addDays, dayLabel, dayStatus, hm, hmText, istNow, misOfDay, nearestSession, specialSession, tradingSessions} from './market-calendar.js';
import {phaseAt} from './session-phase.js';
import {nseDate} from './ban-list.js';

const ROUTINE_OPENS = KITE_TOKEN.expiresAt;   // the routine is live from the moment yesterday's token dies
const MONTHS = ['JAN', 'FEB', 'MAR', 'APR', 'MAY', 'JUN', 'JUL', 'AUG', 'SEP', 'OCT', 'NOV', 'DEC'];
const time = value => istClock(value) || '';
const timeSec = value => istClock(value, true) || '';
const newestIso = stamps => { const t = newestTime(stamps); return t === null ? null : new Date(t).toISOString(); };
const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;

// ── routine phase ───────────────────────────────────────────────────────────────────────────────────────────────────
/**
 * Where the morning routine stands at `now`.
 *   OVERNIGHT  trading day before 06:00: checks for today go live at 06:00
 *   LIVE       06:00 to the F&O close: checks run (phase = the exchange phase, from the served session schedule)
 *   CLOSED     after the F&O close: today's readings stay for reference; tomorrow's checks go live at 06:00
 *   HOLIDAY / WEEKEND: no checks run; the calendar check says why and names the next session
 *   UNVERIFIED / UNAVAILABLE: the schedule or calendar cannot be trusted; checks still run, the calendar check fails
 */
export function routineAt(config, now) {
  const phase = phaseAt(config, now);
  const clock = istNow(now);
  const opens = hm(ROUTINE_OPENS);
  const base = {phase, date: clock?.date || null, minutes: clock?.minutes ?? null};
  if (phase.id === 'HOLIDAY' || phase.id === 'WEEKEND') {
    return {...base, id: phase.id, live: false,
      text: `${phase.id === 'HOLIDAY' ? 'Exchange holiday' : 'Weekend'} · no checks today · next session ${phase.next ? dayLabel(phase.next) : `${UNAVAILABLE} (calendar)`}${phase.next ? `, checks go live at ${ROUTINE_OPENS} that day` : ''}`};
  }
  if (phase.id === 'UNVERIFIED' || phase.id === 'UNAVAILABLE') {
    return {...base, id: phase.id, live: true, text: `Session schedule not verified · ${phase.reason || 'unknown'} · checks run, no new alerts today`};
  }
  if (clock && clock.minutes < opens) {
    return {...base, id: 'OVERNIGHT', live: false, text: `Before ${ROUTINE_OPENS} · checks for ${dayLabel(clock.date)} go live at ${ROUTINE_OPENS}, when yesterday's Kite login ends`};
  }
  if (phase.id === 'CLOSED') {
    const next = nearestSession(config?.schedule, clock.date, 1);
    return {...base, id: 'CLOSED', live: false, next,
      text: `Closed · today's readings stay for the evening review · checks for ${next ? dayLabel(next) : 'the next session'} go live at ${ROUTINE_OPENS}`};
  }
  const t = phase.times || {};
  const where = phase.id === 'EARLY' ? `pre-open ${hmText(t.preopen?.[0])} · opens ${hmText(t.open)}`
    : phase.id === 'PREOPEN' ? `pre-open · opens ${hmText(t.open)}`
      : `in session · F&O to ${hmText(t.foCont?.[1])}`;
  return {...base, id: 'LIVE', live: true, text: `Checks live from ${ROUTINE_OPENS} · ${where}`};
}

const beforeMinute = (routine, minute) => minute !== null && minute !== undefined && Number.isFinite(routine?.minutes) && routine.minutes < minute;

function check(id, title, fields) {
  return {id, title, state: 'UNKNOWN', detail: '', lines: [], readAt: null, why: '', consequence: '', fix: '', action: null, ...fields};
}

// ── F&O ban list ─────────────────────────────────────────────────────────────────────────────────────────────────
const TRIGGER_LABEL = Object.freeze({TIMER: 'timer', BATCH: 'nightly job', RETRY: 'Retry NSE fetch'});

/** One recorded fetch attempt as a line: "08:05 timer: FAILED (ReadTimeout after 1 attempt(s))". */
export function attemptLine(a) {
  const file = a?.file_trade_date ? ` · file trade date ${nseDate(a.file_trade_date)}` : '';
  const names = a?.status === 'OK' && Number.isFinite(a?.count) ? ` · ${plural(a.count, 'name')}` : '';
  return `${time(a?.attempted_at) || '--:--'} ${TRIGGER_LABEL[a?.trigger] || a?.trigger || 'attempt'}: ${a?.status || 'UNKNOWN'}${a?.error ? ` (${a.error})` : ''}${file}${names}`;
}

/**
 * The F&O ban list for today. Prefers the Orchestrator's ban-list state (GET /api/orchestrator/ban-list/state: source,
 * the file's own trade date, fetched_at, names, every attempt with its error); falls back to batch-health and the
 * ban-list store when that route is not there. Only a list stored for today passes. User 9 Oct 2026: when today's is
 * missing the gates use the previous trading day's list, shown as WARN; FAIL only with no list from the last 3 trading
 * days, at any time of the trading day.
 */
export function banCheck({state = null, stateError = '', health, healthError = '', banList, banError = '', routine, facts = {}, readAt = null}) {
  const today = routine?.date;
  const slots = Array.isArray(facts.banSlots) ? facts.banSlots : [];
  const exempt = Array.isArray(facts.banExempt) && facts.banExempt.length ? facts.banExempt.join(', ') : `${UNAVAILABLE} (risk.yaml idea_gate.ban_exempt_underlyings)`;
  const why = `The jobs scheduler fetches NSE fo_secban.csv${slots.length ? ` at ${slots.join(', ')}` : ''}, one request per slot. The file names its trade date; the evening list is for the next trading day. Indices are exempt: ${exempt}.`;
  const consequence = 'stock-option ideas are not available (the ban check fails closed and is never overridable); indices are exempt';
  const fix = 'Retry NSE fetch (one request; refused within a minute of the last try), or paste NSE’s list';
  const base = {why, consequence, fix, readAt};
  const nextSlot = slots.find(s => Number.isFinite(routine?.minutes) && hm(s) > routine.minutes);
  const nextText = nextSlot ? ` · next automatic try ${nextSlot}${facts.banEveningCutoff && hm(nextSlot) >= hm(facts.banEveningCutoff) ? ' (that one is for the next trading day)' : ''}` : '';
  const retry = {kind: 'ban', label: 'Fix the ban list'};
  if (state && typeof state === 'object' && state.check) {
    const attempts = Array.isArray(state.attempts) ? state.attempts : [];
    if (state.check === 'N/A') return check('ban', 'F&O ban list', {...base, state: 'N/A', consequence: '', detail: state.reason || 'not a trading day'});
    const list = state.list;
    if (state.check === 'PASS' && list && list.as_of_date === today) {
      const names = Array.isArray(list.names) ? list.names : [];
      const count = Number.isFinite(list.count) ? list.count : names.length;
      const fromNse = String(list.source || '').toUpperCase() === 'NSE';
      const fileDate = list.file_trade_date ? ` · trade date ${nseDate(list.file_trade_date)}` : '';
      const when = fromNse && list.fetched_at ? ` · fetched ${time(list.fetched_at)}` : list.loaded_at ? ` · loaded ${time(list.loaded_at)}` : '';
      return check('ban', 'F&O ban list', {...base, state: 'PASS', consequence: '',
        detail: `source ${fromNse ? 'NSE' : `${list.source || 'stored list'} (pasted)`}${fileDate}${when} · ${plural(count, 'name')}${names.length ? `: ${names.join(', ')}` : ''}`});
    }
    const lines = attempts.length ? attempts.map(attemptLine) : ['no fetch attempt recorded since the previous evening'];
    const wait = Number(state.retry?.wait_seconds) || 0;
    if (wait > 0) lines.push(`Retry NSE fetch possible in ${wait} s (one request at a time keeps NSE from blocking this machine)`);
    if (state.check === 'WARN' && state.fallback) {
      const fb = state.fallback.list || {};
      const names = Array.isArray(fb.names) ? fb.names : [];
      const count = Number.isFinite(fb.count) ? fb.count : names.length;
      return check('ban', 'F&O ban list', {...base, state: 'WARN',
        consequence: "stock-option ideas are checked against the previous trading day's list until today's loads; indices are exempt",
        detail: `${state.fallback.label || state.reason}${fb.source ? ` · source ${String(fb.source).toUpperCase() === 'NSE' ? 'NSE' : `${fb.source} (pasted)`}` : ''} · ${plural(count, 'name')}${names.length ? `: ${names.join(', ')}` : ''}${nextText}`,
        lines, action: retry});
    }
    return check('ban', 'F&O ban list', {...base, state: 'FAIL',
      detail: `not loaded for ${nseDate(today)}${state.reason ? ` · ${state.reason}` : ''}${nextText}`, lines, action: retry});
  }
  if (stateError && !health && !banList) {
    return check('ban', 'F&O ban list', {...base, state: 'UNAVAILABLE',
      detail: `ban list unreadable (${stateError}) · fails closed: stock-option ideas not available`, action: retry});
  }
  const loads = Array.isArray(banList?.loads) ? banList.loads : null;
  const todayLoad = loads?.find(l => l.as_of_date === today) || null;
  const source = (health?.sources || []).find(s => s.source === 'nse_fo_ban') || null;
  const job = (health?.jobs || []).find(j => j.module === 'market_events.cli') || null;
  const ban = health?.ban_list || null;
  if (ban && ban.trading_day === false) return check('ban', 'F&O ban list', {...base, state: 'N/A', consequence: '', detail: 'not a trading day'});
  if (!todayLoad && ban?.loaded !== true && ban?.fallback?.label) {
    // user 9 Oct 2026: today's missing, the gates use the previous trading day's list (batch-health says which)
    return check('ban', 'F&O ban list', {...base, state: 'WARN',
      consequence: "stock-option ideas are checked against the previous trading day's list until today's loads; indices are exempt",
      detail: `${ban.fallback.label}${nextText}`, action: retry});
  }
  if (todayLoad || ban?.loaded === true) {
    // the load ledger carries a COUNT, not the names (the ban-list state carries the names)
    const count = Number(todayLoad?.symbols);
    const names = todayLoad && Number.isFinite(count) ? plural(count, 'name') : 'names: see the ban list';
    const fromNse = (todayLoad?.source || '').toUpperCase() === 'NSE';
    const fetched = fromNse && source?.last_success_at ? ` · fetched ${time(source.last_success_at)}` : todayLoad?.loaded_at ? ` · loaded ${time(todayLoad.loaded_at)}` : '';
    return check('ban', 'F&O ban list', {...base, state: 'PASS', consequence: '',
      detail: `source ${fromNse ? 'NSE' : todayLoad?.source ? `${todayLoad.source} (pasted)` : 'stored list'} · trade date ${nseDate(today)}${fetched} · ${names}`});
  }
  if (!health && !loads) {
    return check('ban', 'F&O ban list', {...base, state: 'UNAVAILABLE',
      detail: `ban list unreadable (${healthError || banError || 'the Orchestrator did not answer'}) · fails closed: stock-option ideas not available`, action: retry});
  }
  const attempts = [];
  if (source?.last_attempt_at) attempts.push(`last NSE attempt ${time(source.last_attempt_at)}: ${source.status}${source.error ? ` (${source.error})` : ''}`);
  if (source?.meta?.trade_date && source.meta.trade_date !== today) attempts.push(`last file fetched was for trade date ${nseDate(source.meta.trade_date)}, not today`);
  if (job && ['FAILED', 'TIMEOUT'].includes(job.status)) attempts.push(`nightly ${job.job} for ${job.session}: ${job.status} after ${job.attempts ?? '?'} attempt(s)${job.reason ? ` (${job.reason})` : ''}`);
  if (!attempts.length) attempts.push('no fetch attempt reported for today');
  // fails closed at any hour of a trading day: the evening fetch covers today
  return check('ban', 'F&O ban list', {...base, state: 'FAIL', detail: `not loaded for ${nseDate(today)}${nextText}`, lines: attempts, action: retry});
}

// ── calendar and expiries ────────────────────────────────────────────────────────────────────────────────────────
/** "weekly" / "monthly" from Kite's own expiry list: the last listed expiry of a calendar month is the monthly. */
export function expiryKind(expiries, iso) {
  const month = String(iso).slice(0, 7);
  const same = (expiries || []).filter(e => String(e).slice(0, 7) === month).sort();
  return same.length && same[same.length - 1] === iso ? 'monthly' : 'weekly';
}

// T-2180: Zerodha's MIS square-off of the day per segment, as the server's one reader (market_contracts/broker_mis.py)
// answers it in config/context facts.misToday; segment-generic (F&O contracts, stocks with F&O, other stocks).
const MIS_SEGMENTS = [['fo', 'F&O contracts'], ['cas_stocks', 'stocks with F&O'], ['non_cas_stocks', 'other stocks']];

/** "Zerodha bulletin 461711, checked 29 Oct 2026" from the first evidence row. */
export function misCitation(m) {
  const e = m?.evidence?.[0] || {};
  const n = /\/bulletin\/(\d+)/.exec(String(e.url || ''))?.[1];
  const [y, mo, d] = String(e.retrieved || '').split('-').map(Number);
  const month = MONTHS[mo - 1];
  const when = y && month && d ? `${d} ${month[0]}${month.slice(1).toLowerCase()} ${y}` : e.retrieved;
  return `${n ? `Zerodha bulletin ${n}` : 'Zerodha notice'}${when ? `, checked ${when}` : ''}`;
}

/** The special-session line of the calendar check: each segment's cited time, or not known (never the regular time). */
export function specialMisLine(config, today, special) {
  const name = special?.name || 'special session';
  const m = misOfDay(config, today);
  if (!m || !MIS_SEGMENTS.some(([k]) => m[k])) {
    return `Zerodha MIS square-off today (${name}): ${UNAVAILABLE} · Zerodha has not published MIS square-off times for this session; do not assume the regular-day times`;
  }
  const parts = MIS_SEGMENTS.map(([k, label]) => `${label} ${m[k] || UNAVAILABLE}`);
  return `Zerodha MIS square-off today (${name}): ${parts.join(' · ')} (${misCitation(m)})`;
}

/** Calendar and expiries: the served schedule and calendar, contract facts (Kite's instrument list). Events are the
 *  Dashboard's (its Events card); this check does not repeat them. */
export function calendarCheck({config, routine, facts: cf, factsError = '', readAt = null}) {
  const today = routine?.date;
  const f = config?.facts || {};
  const why = 'From the exchange calendar and session schedule; expiry dates come from Kite’s instrument list, never inferred. A holiday Tuesday moves that expiry to the previous trading day.';
  const status = today ? dayStatus(config?.schedule, today) : {state: 'UNVERIFIED', reasons: ['clock unreadable']};
  const lines = [];
  if (status.state === 'HOLIDAY' || status.state === 'WEEKEND') {
    const next = nearestSession(config?.schedule, today, 1);
    return check('cal', 'Calendar and expiries', {why, readAt, state: 'N/A',
      detail: `${dayLabel(today)} is ${status.state === 'HOLIDAY' ? 'an exchange holiday' : 'a weekend'} · next session ${next ? dayLabel(next) : `${UNAVAILABLE} (calendar)`}`});
  }
  if (status.state === 'UNVERIFIED') {
    return check('cal', 'Calendar and expiries', {why, readAt, state: 'FAIL', detail: `trading day not verified: ${status.reasons.join('; ')}`,
      consequence: 'no new alerts today (the session schedule fails closed)', fix: 'update the exchange calendar and session schedule from the NSE circular (docs/OPERATIONS.md)'});
  }
  const symbols = cf?.symbols && typeof cf.symbols === 'object' ? Object.values(cf.symbols) : null;
  const expiringToday = [];
  if (!symbols) lines.push(`expiries ${UNAVAILABLE} · contract facts unreadable (${factsError || 'the Orchestrator did not answer'})`);
  else {
    for (const row of symbols.sort((a, b) => String(a.symbol).localeCompare(String(b.symbol)))) {
      const near = row.nearest_expiry;
      if (!near) { lines.push(`${row.symbol}: expiry ${UNAVAILABLE} (${row.state || 'no facts'})`); continue; }
      if (near === today) expiringToday.push(row.symbol);
      const kind = expiryKind(row.expiries, near);
      const days = near < today ? null : tradingSessions(today, near, config?.schedule?.session_days);   // T-2507 audit M3
      const after = (row.expiries || []).filter(e => e > near).sort()[0];
      lines.push(`${row.symbol} ${kind} ${dayLabel(near)}${days !== null ? ` · ${days} trading day${days === 1 ? '' : 's'} counting today and the expiry day` : ''}${after ? ` · then ${expiryKind(row.expiries, after)} ${dayLabel(after)}` : ''}${row.state && row.state !== 'FRESH' ? ` · facts ${row.state}` : ''}`);
    }
    lines.push(`minimum days to expiry ${f.minDaysToExpiry ?? UNAVAILABLE} counts calendar days, not trading days`);
  }
  // holidays in the next two weeks, with the session after each
  for (let d = addDays(today, 1), i = 0; i < 14; d = addDays(d, 1), i += 1) {
    if (dayStatus(config?.schedule, d).state === 'HOLIDAY') {
      const next = nearestSession(config?.schedule, d, 1);
      lines.push(`${dayLabel(d)} is an exchange holiday · next session after it ${next ? dayLabel(next) : UNAVAILABLE}`);
    }
  }
  const special = specialSession(config?.schedule, today);
  if (expiringToday.length) {
    const close = hmText(routine?.phase?.times?.foCont?.[1]) || UNAVAILABLE;
    // T-1652/T-2180: on a served special session only the day's own cited Zerodha time (server facts.misToday) counts,
    // never the regular-day value; no cited time = not available (fail closed)
    const day = special ? misOfDay(config, today) : null;
    const mis = !special ? `${f.misFo || UNAVAILABLE}`
      : day?.fo ? `${day.fo} (${misCitation(day)})`
        : `${UNAVAILABLE} (Zerodha has not published MIS square-off times for ${special.name || 'this special session'})`;
    lines.unshift(`${expiringToday.join(', ')} expires today · no fresh entry on expiring contracts (minimum days to expiry ${f.minDaysToExpiry ?? UNAVAILABLE}) · plan exit ${f.planExit || UNAVAILABLE} · Zerodha MIS ${mis} · F&O close ${close}`);
  }
  if (special) lines.push(specialMisLine(config, today, special));
  return check('cal', 'Calendar and expiries', {why, readAt, lines, state: symbols ? 'PASS' : 'UNKNOWN',
    detail: `trading day verified (calendar ${config?.calendar?.year}, verified ${config?.calendar?.verified_on || '?'}; schedule era ${status.era?.id || '?'})${expiringToday.length ? ` · ${expiringToday.join(', ')} expires today` : ''}`,
    consequence: symbols ? '' : 'option expiry facts unknown: expiry-based checks are not available', fix: symbols ? '' : 'check the contract facts (docs/OPERATIONS.md marketmind status)'});
}

// ── today's data ─────────────────────────────────────────────────────────────────────────────────────────────────
/** Today's data: instrument catalogue, holiday list, previous-session candles, Kite quote age, the option chain. */
export function dataCheck({config, routine, now, facts: cf, factsError = '', health, indices, indicesError = '',
  chainSnapshots, chainSnapshotsError = '', today: sessionToday, readAt = null}) {
  const lines = [];
  const date = routine?.date;
  const t = routine?.phase?.times || {};
  // catalogue
  const rows = cf?.symbols && typeof cf.symbols === 'object' ? Object.values(cf.symbols) : null;
  if (!rows) lines.push({state: 'UNAVAILABLE', text: `instrument catalogue ${UNAVAILABLE} (${factsError || 'contract facts unreadable'})`});
  else {
    const fresh = rows.filter(r => r.state === 'FRESH');
    const ready = hm(cf.ready_time_ist);
    const early = beforeMinute(routine, ready);
    const lots = rows.map(r => `${r.symbol} ${Array.isArray(r.lot_size) ? `${r.lot_size.join('/')} (ambiguous)` : r.lot_size ?? '?'}`).join(', ');
    const fetched = newestIso(rows.map(r => r.kite_fetched_at));
    const drift = Object.keys(cf.config_drift || {});
    const bad = rows.length === 0 || fresh.length < rows.length;
    lines.push({state: bad ? (early ? 'UNKNOWN' : 'FAIL') : drift.length ? 'FAIL' : 'PASS',
      text: `instrument catalogue ${bad ? `${fresh.length}/${rows.length} fresh${early ? ` (refreshes after ${cf.ready_time_ist})` : ''}` : 'read today'}${fetched ? ` · Kite list ${time(fetched)}` : ''} · lots ${lots || '—'}${drift.length ? ` · settings differ: ${drift.join(', ')}` : ''}`});
  }
  // holiday list for this year
  const year = date ? Number(date.slice(0, 4)) : null;
  const cal = config?.calendar;
  lines.push(cal && cal.year === year && (cal.sources || []).length
    ? {state: 'PASS', text: `holiday list ${year} verified ${cal.verified_on || ''} (a year without one fails closed)`.trim()}
    : {state: 'FAIL', text: `holiday list for ${year ?? '?'} not verified (calendar year ${cal?.year ?? UNAVAILABLE}): fails closed`});
  // previous-session candles: actual archive coverage wins over the scheduler ledger
  const prev = date ? nearestSession(config?.schedule, date, -1) : null;
  const candles = (health?.jobs || []).find(j => j.job === 'minute_history');
  if (!health) lines.push({state: 'UNAVAILABLE', text: `previous-session candles ${UNAVAILABLE} (nightly job status unreadable)`});
  else if (health.minute_history_data) {
    const archive = health.minute_history_data;
    const ok = !!prev && archive.session === prev && archive.state === 'SYNCED' && archive.files_total > 0;
    const gone = (archive.missing_symbols || []).map(x => String(x).replace(/_/g, ' '));
    const coverage = `${archive.files_with_session || 0}/${archive.files_total || 0} archive files${gone.length && !ok ? ` · missing: ${gone.slice(0, 8).join(', ')}${gone.length > 8 ? ` +${gone.length - 8} more` : ''}` : ''}`;
    lines.push({state: ok ? 'PASS' : prev && archive.state !== 'UNAVAILABLE' ? 'FAIL' : 'UNKNOWN',
      text: `previous-session candles (${prev ? dayLabel(prev) : `previous session ${UNAVAILABLE}`}) ${ok ? 'synced' : 'not synced'} · ${coverage}${archive.latest_candle_session ? ` · latest ${archive.latest_candle_session}` : ''}`});
  }
  else if (!candles) lines.push({state: 'UNKNOWN', text: 'previous-session candles: no minute history job reported'});
  else {
    const ok = prev && candles.last_success_session && candles.last_success_session >= prev;
    lines.push({state: ok ? 'PASS' : prev ? 'FAIL' : 'UNKNOWN',
      text: `previous-session candles (${prev ? dayLabel(prev) : `previous session ${UNAVAILABLE}`}) ${ok ? 'synced' : 'not synced'} · last success ${candles.last_success_session || 'never'}${candles.finished_at ? ` · ran ${time(candles.finished_at)}` : ''}`});
  }
  // Kite quote age (index quotes); no quote before the pre-open
  const preopen = t.preopen?.[0] ?? null;
  const limit = config?.staleSeconds;
  const quoteAt = newestIso((indices?.indices || []).map(r => r.timestamp));
  if (beforeMinute(routine, preopen)) lines.push({state: 'UNKNOWN', text: `Kite quote age: none before ${hmText(preopen)} (no quotes yet)`});
  else {
    const age = quoteAt ? ageSeconds(quoteAt, now) : null;
    if (routine.id === 'CLOSED') lines.push({state: 'UNKNOWN', text: age === null
      ? `Kite quotes closed · ${indicesError || 'no timestamped index quote'}`
      : `Kite quotes closed · last ${timeSec(quoteAt)} · ${ageText(age)} old`});
    else if (age === null) lines.push({state: 'UNAVAILABLE', text: `Kite quote age ${UNAVAILABLE} (${indicesError || 'no timestamped index quote'})`});
    else lines.push({state: limit === null || limit === undefined ? 'UNKNOWN' : age > limit ? 'FAIL' : 'PASS',
      text: `Kite quote age ${ageText(age)} (quote ${timeSec(quoteAt)}; old after ${limit ?? UNAVAILABLE} s)`});
  }
  // the option chain: the latest persisted chain time from its read-only status endpoint
  const snapshotsMatchDate = chainSnapshots?.date === date;
  const latestChain = snapshotsMatchDate ? newestIso(Object.values(chainSnapshots?.symbols || {}).map(row => row?.last)) : null;
  const chainAge = latestChain ? ageSeconds(latestChain, now) : null;
  const svc = (sessionToday?.checks || []).find(c => c.name === 'Services');
  const insight = /insight (\w+)/i.exec(svc?.detail || '');
  if (beforeMinute(routine, t.open)) lines.push({state: 'UNKNOWN', text: `option chain: first snapshot after ${hmText(t.open)} (waiting, not a failure)`});
  else if (routine.id === 'CLOSED') lines.push(latestChain
    ? {state: 'UNKNOWN', text: `option chain closed · last ${timeSec(latestChain)} · ${ageText(chainAge)} old${insight ? ` · data service ${insight[1]}` : ''}`}
    : {state: chainSnapshotsError ? 'UNAVAILABLE' : 'FAIL', text: `option chain ${chainSnapshotsError ? `${UNAVAILABLE} (${chainSnapshotsError})` : `not recorded for ${date || 'today'}`}`});
  else if (!snapshotsMatchDate) lines.push({state: chainSnapshotsError || !chainSnapshots ? 'UNAVAILABLE' : 'FAIL',
    text: `option chain status ${UNAVAILABLE} (${chainSnapshotsError || (chainSnapshots?.date ? `answer is for ${chainSnapshots.date}, expected ${date}` : 'snapshot status unreadable')})`});
  else if (!latestChain) lines.push({state: 'FAIL', text: `option chain not recorded for ${date || 'today'}`});
  else if (limit === null || limit === undefined) lines.push({state: 'UNKNOWN', text: `option chain latest ${timeSec(latestChain)} · ${ageText(chainAge)} old (old-after limit ${UNAVAILABLE})`});
  else lines.push({state: chainAge > limit ? 'FAIL' : 'PASS', text: `option chain snapshot ${ageText(chainAge)} old (captured ${timeSec(latestChain)}; old after ${limit} s)`});
  const state = lines.some(l => l.state === 'FAIL') ? 'FAIL' : lines.some(l => l.state === 'UNAVAILABLE') ? 'UNAVAILABLE'
    : lines.some(l => l.state === 'UNKNOWN') ? 'UNKNOWN' : 'PASS';
  const detail = state === 'PASS' ? 'catalogue, calendar and candles are today’s'
    : state === 'UNKNOWN' ? routine.id === 'CLOSED' ? 'market closed; the latest readings are for reference' : 'part of it waits for the open'
      : lines.filter(l => l.state === 'FAIL' || l.state === 'UNAVAILABLE').map(l => l.text.split(' · ')[0]).join('; ');
  const skewTitle = [...new Set([timestampAge(quoteAt, now).title, timestampAge(latestChain, now).title].filter(Boolean))].join('; ');
  return check('data', 'Today’s data', {state, detail, ...(skewTitle ? {skewTitle} : {}), lines: lines.map(l => `${l.state === 'PASS' ? '✓' : l.state === 'FAIL' ? '✗' : '?'} ${l.text}`), readAt,
    why: 'Services can be up with yesterday’s data: a lot-size or expiry change, or an unsynced previous session, silently corrupts levels and sizing.',
    consequence: state === 'FAIL' ? 'levels and sizing may be wrong; option ideas are not available where a fact is missing' : '',
    fix: state === 'FAIL' ? 'open Services and jobs and run the failing job again' : ''});
}

// ── start-of-day cash read ───────────────────────────────────────────────────────────────────────────────────────
/** Start-of-day cash read (GET /api/orchestrator/risk-budget): passes once the first margins read at or after the
 *  pre-open is in; waits for it before the pre-open. Says only whether and when it was read: the cash figure itself is
 *  the Desk Size card's (design 8.1). */
export function cashCheck({risk, riskError = '', routine, readAt = null}) {
  const why = 'The capital base is the first Kite margins read at or after the pre-open; the lots a card shows come from the Kite cash read with its time. Facts only: no personal risk percent or budget.';
  const preopen = routine?.phase?.times?.preopen?.[0] ?? null;
  const base = {why, readAt};
  if (!risk) return check('risk', 'Start-of-day cash read', {...base, state: 'UNAVAILABLE', detail: `account facts unreadable (${riskError || 'the Orchestrator did not answer'}) · Kite cash and lots not available`});
  const a = accountCash(risk);   // T-2507 audit M14: the one account reader
  if (risk.equity !== null && risk.equity !== undefined) {
    return check('risk', 'Start-of-day cash read', {...base, state: 'PASS', detail: `first margins read ${time(a.baseAsOf)}`});
  }
  const reason = risk.unavailable?.base || 'not read yet today';
  if (beforeMinute(routine, preopen)) {
    return check('risk', 'Start-of-day cash read', {...base, state: 'UNKNOWN', detail: `waits for the first margins read at or after ${hmText(preopen)}`});
  }
  return check('risk', 'Start-of-day cash read', {...base, state: 'FAIL', detail: `${reason} · Kite cash and lots not available`,
    consequence: 'the lots the cash allows are not available on idea cards', fix: 'log in to Kite; the base is read on the next request'});
}

// ── services and the session recorder (GET /session/today) ──────────────────────────────────────────────────────
const fromSessionCheck = (today, name) => (today?.checks || []).find(c => c.name === name) || null;
const asState = s => (s === 'PASS' || s === 'FAIL' ? s : 'UNKNOWN');

/** "insight healthy, orchestrator degraded" -> "Insight data healthy · Decisions degraded". */
export function serviceSummary(detail) {
  return String(detail || '').split(/,\s*/).map(part => {
    const match = /^([a-z][a-z0-9_-]*)\s+(healthy|degraded|unreachable|unconfigured|unknown)$/i.exec(part.trim());
    return match ? `${serviceLabel(match[1])} ${match[2]}` : part.trim();
  }).filter(Boolean).join(' · ');
}

/** Services healthy (the server's own check) and the session recorder. */
export function sessionChecks({today, error = '', readAt = null}) {
  const at = today?.checked_at || readAt;
  const svc = fromSessionCheck(today, 'Services');
  const rec = fromSessionCheck(today, 'Session recorder');
  const unread = !today;
  const services = check('services', 'Services healthy', {readAt: at,
    state: unread ? 'UNAVAILABLE' : svc ? asState(svc.status) : 'UNKNOWN',
    detail: unread ? `session checks unreadable (${error || 'the MarketMind server did not answer'})` : serviceSummary(svc?.detail) || 'not reported',
    why: 'Read from each service’s health. A failure names the service. Services up does not mean the data is fresh: see Today’s data.',
    consequence: svc?.status === 'FAIL' ? 'data from a down service is never shown as live' : '', fix: svc?.status === 'FAIL' ? 'restart it on Services and jobs (outside market hours)' : ''});
  let recDetail = unread ? 'unreadable' : rec?.detail || 'not reported';
  const ago = /Last write (\d+) s ago/.exec(recDetail);
  const checkedT = Date.parse(today?.checked_at);
  if (ago && Number.isFinite(checkedT)) recDetail = recDetail.replace(ago[0], `last write ${timeSec(checkedT - Number(ago[1]) * 1000)}`);
  const recorder = check('rec', 'Session recorder', {readAt: at, state: unread ? 'UNAVAILABLE' : rec ? asState(rec.status) : 'UNKNOWN', detail: recDetail,
    why: 'Records the session (reads the Orchestrator inbox only) for the evening review and replay. It starts itself.',
    consequence: rec?.status === 'FAIL' ? 'no timing evidence for the evening review; nothing else is affected' : '', fix: rec?.status === 'FAIL' ? 'start it by hand (docs/MONDAY_RUNBOOK.md section 12)' : ''});
  return [services, recorder];
}

// ── a check as a Health item ─────────────────────────────────────────────────────────────────────────────────────
/** The Health level of a check state: FAIL act now; WARN watch; UNAVAILABLE could not check; UNKNOWN (waiting for the
 *  open, a closed market), PASS and N/A fine. The same rule as the old readiness: only FAIL and UNAVAILABLE fail. */
export const CHECK_LEVEL = Object.freeze({FAIL: 'act', WARN: 'watch', UNAVAILABLE: 'unknown', UNKNOWN: 'info', PASS: 'info', 'N/A': 'info'});
const CHECK_STATE = Object.freeze({FAIL: 'Needs fixing', WARN: 'In use with a warning', UNAVAILABLE: 'Could not check', UNKNOWN: 'Waiting', PASS: 'Fine', 'N/A': 'Not needed today'});

/**
 * {id, title, level, state, text, lines, todo, action} from a check. `words` = per-check overrides of the short state
 * ({PASS: 'Loaded', FAIL: 'Not loaded'}); `action` = the fix ({kind: 'ban'} opens the ban-list fixes, {kind: 'link'}).
 */
export function checkItem(c, {words = {}, action = null, todo = null} = {}) {
  const level = CHECK_LEVEL[c.state] || 'info';
  const bad = level !== 'info';
  const text = plainText([c.detail, bad && c.consequence ? `Today: ${c.consequence}.` : ''].filter(Boolean).join('. ').replace(/\.\./g, '.'));
  return {id: c.id, title: c.title, level, state: words[c.state] || CHECK_STATE[c.state] || 'Not known', text, lines: (c.lines || []).map(plainText),
    why: plainText(c.why || ''), todo: bad ? plainText(todo || c.fix || '') || null : null, action: bad ? (action || c.action || null) : null, check: c.state};
}

// ── the header chip ──────────────────────────────────────────────────────────────────────────────────────────────
const UP = v => String(v || '').toUpperCase();
/**
 * The header's Ready chip from the shell's lean board view (lib/shell-health.js). Interim until T-2509: the board's
 * `header.readiness` when it is served ({word, tone, state, title}), else its `causes` (FAULT = to fix, WARN = to watch)
 * and `overall`. `pending` = not answered yet; `failed` = the read did not answer (never shown as ready).
 */
export function headerReadiness(lean, {pending = false, failed = false} = {}) {
  if (!lean || !lean.header || typeof lean.header !== 'object') {
    if (pending && !failed) return readiness([], {pending: true});
    return {state: 'unknown', word: 'Ready: not known', tone: 'act', fix: [], watch: [], title: 'The system status could not be read. Opens System › Health.'};
  }
  const served = lean.header?.readiness;
  let out;
  if (served && typeof served.word === 'string') {
    out = {state: served.state || 'served', word: served.word, tone: served.tone || 'info', fix: served.fix || [], watch: served.watch || [],
      title: served.title || `${served.word}. Opens System › Health.`};
  } else {
    const items = (lean.header?.causes || []).filter(c => ['FAULT', 'WARN'].includes(UP(c.status)))
      .map(c => ({id: c.id, title: c.label || c.id, level: UP(c.status) === 'FAULT' ? 'act' : 'watch'}));
    if (!items.some(x => x.level === 'act') && UP(lean.header?.overall) === 'FAULT') items.unshift({id: 'system', title: 'System', level: 'act'});
    out = readiness(items);
  }
  // the latest read failed: the last known answer stays, said as such (never a fresh "Ready")
  return failed ? {...out, stale: true, tone: out.tone === 'ok' ? 'act' : out.tone, title: `Last known status (the latest check failed). ${out.title}`} : out;
}

// ── the one verdict ──────────────────────────────────────────────────────────────────────────────────────────────
/**
 * "Ready" or "1 to fix: <worst>". `items` = [{id, title, short?, level}] (level act / watch / unknown / info). Act-now
 * items decide; with none, a watch item says "Ready · 1 to watch". `pending` = the reads have not answered yet.
 * -> {state: 'ready' | 'fix' | 'pending', word, tone, fix: [ids], watch: [ids], title}
 */
export function readiness(items, {pending = false} = {}) {
  const list = Array.isArray(items) ? items : [];
  const name = x => x.short || x.title;
  const fix = list.filter(x => x.level === 'act');
  const watch = list.filter(x => x.level === 'watch' || x.level === 'unknown');
  if (pending && !fix.length) return {state: 'pending', word: 'Checking…', tone: 'info', fix: [], watch: [], title: 'Reading the checks'};
  if (fix.length) {
    return {state: 'fix', word: `${fix.length} to fix: ${name(fix[0])}${fix.length > 1 ? ` +${fix.length - 1}` : ''}`, tone: 'crit',
      fix: fix.map(x => x.id), watch: watch.map(x => x.id), title: `To fix: ${fix.map(name).join(', ')}${watch.length ? `. To watch: ${watch.map(name).join(', ')}` : ''}. Opens System › Health.`};
  }
  return {state: 'ready', word: watch.length ? `Ready · ${watch.length} to watch` : 'Ready', tone: watch.length ? 'act' : 'ok', fix: [], watch: watch.map(x => x.id),
    title: watch.length ? `Ready to trade. To watch: ${watch.map(name).join(', ')}. Opens System › Health.` : 'Ready to trade: nothing needs fixing. Opens System › Health.'};
}
