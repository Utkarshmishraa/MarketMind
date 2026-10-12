// T-396 Session and checks: pure read models. Every check reads an EXISTING endpoint or MIA's own config (passed in by
// the server page); a missing input is UNKNOWN or UNAVAILABLE with its reason, never a guess and never 0. Nothing here
// approves, sizes, sends or orders anything, and no check changes the system ("I read the checks" only records a time).
import {istClock} from '@/lib/ist-format';
import {buildBanPayload, parseBanListText} from '@/lib/ban-list';
import {buildControls} from '@/lib/session-controls';
import {ageSeconds, ageText, eventsView, newestStamp, rupees, UNAVAILABLE} from '../dashboard-v2/model';
import {dayLabel, dayStatus, hm, hmText, istNow, nearestSession, phaseAt} from '../dashboard-v2/schedule';

export {UNAVAILABLE};
export const STATES = Object.freeze(['PASS', 'WARN', 'FAIL', 'UNKNOWN', 'UNAVAILABLE', 'N/A']);

// Kite Connect: "The access token ... expires at 6 AM on the next day" (https://kite.trade/docs/connect/v3/user/, read
// 8 Oct 2026). A broker fact, not an exchange timing, so it is not in session_schedule.yaml.
export const KITE_TOKEN = Object.freeze({expiresAt: '06:00', source: 'kite.trade/docs/connect/v3/user/ (read 8 Oct 2026)'});
export const ROUTINE_OPENS = KITE_TOKEN.expiresAt;   // the routine is live from the moment yesterday's token dies

const MONTHS = ['JAN', 'FEB', 'MAR', 'APR', 'MAY', 'JUN', 'JUL', 'AUG', 'SEP', 'OCT', 'NOV', 'DEC'];
/** "08-OCT-2026", the way NSE's fo_secban.csv header writes a trade date. */
export const nseDate = iso => (iso ? `${iso.slice(8, 10)}-${MONTHS[Number(iso.slice(5, 7)) - 1]}-${iso.slice(0, 4)}` : '');
const addDays = (iso, n) => new Date(Date.parse(`${iso}T00:00:00Z`) + n * 86400000).toISOString().slice(0, 10);
const time = value => istClock(value) || '';
const timeSec = value => istClock(value, true) || '';

// ── routine phase ───────────────────────────────────────────────────────────────────────────────────────────────────

/**
 * Where the morning routine stands at `now`.
 *   OVERNIGHT  trading day before 06:00: checks for today go live at 06:00
 *   LIVE       06:00 to the F&O close: checks run (phase = the exchange phase, from session_schedule.yaml)
 *   CLOSED     after the F&O close: today's readings stay for reference; tomorrow's checks go live at 06:00
 *   HOLIDAY / WEEKEND: no checks run; the calendar check says why and names the next session
 *   UNVERIFIED / UNAVAILABLE: the schedule or calendar cannot be trusted; checks still run, the calendar check FAILs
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
    return {...base, id: phase.id, live: true, text: `Session schedule ${phase.id} · ${phase.reason || 'unknown'} · checks run, no new alerts today`};
  }
  if (clock && clock.minutes < opens) {
    return {...base, id: 'OVERNIGHT', live: false, text: `Before ${ROUTINE_OPENS} · checks for ${dayLabel(clock.date)} go live at ${ROUTINE_OPENS}, when yesterday's Kite token expires`};
  }
  if (phase.id === 'CLOSED') {
    const next = nearestSession(config?.schedule, config?.calendar, clock.date, 1);
    return {...base, id: 'CLOSED', live: false, next,
      text: `Closed · today's readings stay below for the evening review · checks for ${next ? dayLabel(next) : 'the next session'} go live at ${ROUTINE_OPENS}`};
  }
  const t = phase.times || {};
  const where = phase.id === 'EARLY' ? `pre-open ${hmText(t.preopen?.[0])} · opens ${hmText(t.open)}`
    : phase.id === 'PREOPEN' ? `pre-open · opens ${hmText(t.open)}`
      : `in session · F&O to ${hmText(t.foCont?.[1])}`;
  return {...base, id: 'LIVE', live: true, text: `Checks live from ${ROUTINE_OPENS} · ${where}`};
}

const beforeMinute = (routine, minute) => minute !== null && minute !== undefined && Number.isFinite(routine?.minutes) && routine.minutes < minute;

// ── one check ───────────────────────────────────────────────────────────────────────────────────────────────────────

function check(id, title, fields) {
  return {id, title, state: 'UNKNOWN', detail: '', lines: [], readAt: null, why: '', consequence: '', fix: '', action: null, ...fields};
}

/** 1. Kite login: the profile call made by Athena's GET /broker/kite/status (cached up to 5 minutes there). */
export function kiteCheck({status, error = '', readAt = null, machine = null, routine}) {
  const why = `Kite allows one session per API key and the live machine owns it. The access token expires at ${KITE_TOKEN.expiresAt} the next day (${KITE_TOKEN.source}). A stored token can be dead; only a call proves it.`;
  const consequence = 'prices, fills and positions stop; start-of-day cash → 1R → lots read UNAVAILABLE';
  const fix = 'Settings → Zerodha Kite, step 2 (live PC only)';
  const base = {why, consequence, fix, readAt, action: {kind: 'link', label: 'Open Settings', href: '/settings', pcOnly: true}};
  if (machine?.role === 'dev') {
    return check('kite', 'Zerodha Kite login', {...base, state: 'N/A', consequence: '', action: null,
      detail: `Development PC (${machine.source}): never log in here. Kite allows one session per API key, so a login here would log the live machine out.`});
  }
  if (!status) {
    return check('kite', 'Zerodha Kite login', {...base, state: 'UNAVAILABLE', detail: `Kite status unreadable (${error || 'Athena did not answer'}) · 1R and lots UNAVAILABLE`});
  }
  const expiry = routine?.date ? `expires ${KITE_TOKEN.expiresAt} ${dayLabel(addDays(routine.date, 1))}` : `expires ${KITE_TOKEN.expiresAt} tomorrow`;
  const userLine = 'user ID: UNAVAILABLE (the status endpoint does not return a masked user ID)';
  if (status.tokenValid === true) {
    return check('kite', 'Zerodha Kite login', {...base, state: 'PASS', consequence: '', action: null,
      detail: `verified by a Kite profile call (Athena, cached up to 5 min) · read ${time(readAt)} · ${expiry}`, lines: [userLine]});
  }
  if (status.tokenUnverified) {
    return check('kite', 'Zerodha Kite login', {...base, state: 'UNKNOWN',
      detail: 'Kite did not answer the profile call (HTTP 5xx or rate limit): not an answer about the token; it is asked again on the next read'});
  }
  const detail = status.tokenExpired ? `token rejected by the Kite profile call (expired at ${KITE_TOKEN.expiresAt} or revoked) · log in before the pre-open so today's start-of-day cash can be read`
    : status.hasAccessToken ? 'token not accepted by Kite' : 'not logged in on this machine today';
  return check('kite', 'Zerodha Kite login', {...base, state: 'FAIL', detail: `${detail}${readAt ? ` · read ${time(readAt)}` : ''}`});
}

/** Paste fallback: refuses any text whose NSE header does not name today's trade date. Returns {ok, payload|error}. */
export function validateBanPaste(text, todayIso) {
  const parsed = parseBanListText(text);
  if (!parsed.headerDate) {
    return {ok: false, error: `Refused: paste the text of NSE's fo_secban.csv including its header ("Securities in Ban For Trade Date ${nseDate(todayIso)}:"); a list without its trade date cannot be checked.`};
  }
  if (parsed.headerDate !== todayIso) {
    return {ok: false, error: `Refused: the text is for trade date ${nseDate(parsed.headerDate)}, not today (${nseDate(todayIso)}).`};
  }
  const built = buildBanPayload({text, date: todayIso, noBans: parsed.symbols.length === 0});
  // T-396: the server refuses it too (require_today), so a page left open past midnight cannot load a stale list.
  return built.ok ? {ok: true, payload: {...built.payload, header_trade_date: parsed.headerDate, require_today: true}, summary: built.summary}
    : {ok: false, error: built.error};
}

const TRIGGER_LABEL = Object.freeze({TIMER: 'timer', BATCH: 'nightly job', RETRY: 'Retry NSE fetch'});
const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;

/** One recorded fetch attempt as a line: "08:05 timer: FAILED (ReadTimeout after 1 attempt(s))". */
export function attemptLine(a) {
  const file = a?.file_trade_date ? ` · file trade date ${nseDate(a.file_trade_date)}` : '';
  const names = a?.status === 'OK' && Number.isFinite(a?.count) ? ` · ${plural(a.count, 'name')}` : '';
  return `${time(a?.attempted_at) || '--:--'} ${TRIGGER_LABEL[a?.trigger] || a?.trigger || 'attempt'}: ${a?.status || 'UNKNOWN'}${a?.error ? ` (${a.error})` : ''}${file}${names}`;
}

/**
 * 2. F&O ban list for today. Prefers the Orchestrator's ban-list state (GET /api/orchestrator/ban-list/state, T-396:
 * source, the file's own trade date, fetched_at, names, every attempt with its error); falls back to batch-health and
 * the ban-list store when that route is not there. Only a list stored for today passes. User 9 Oct 2026: when
 * today's is missing the gates use the previous trading day's list (basis PREVIOUS_DAY), shown as WARN (amber) with
 * "previous day's ban list (DD Mon) — today's not loaded yet"; FAIL (closed) only with no list from the last 3 trading
 * days, at any time of the trading day.
 */
export function banCheck({state = null, stateError = '', health, healthError = '', banList, banError = '', routine, facts = {}, readAt = null}) {
  const today = routine?.date;
  const slots = Array.isArray(facts.banTimer) ? facts.banTimer : [];
  const exempt = Array.isArray(facts.banExempt) && facts.banExempt.length ? facts.banExempt.join(', ') : `${UNAVAILABLE} (risk.yaml idea_gate.ban_exempt_underlyings)`;
  const why = `mia-ban-list.timer fetches NSE fo_secban.csv${slots.length ? ` at ${slots.join(', ')}` : ''} (market_events.yaml nse_fo_ban), one request per slot. The file names its trade date; the evening list is for the next trading day. MWPL is also monitored intraday since 3 Nov 2025 (search-level, UNVERIFIED), so the morning list is "as of the file". Indices are exempt: ${exempt}.`;
  const consequence = 'stock-option ideas read UNAVAILABLE (the ban check fails closed and fo_ban is never overridable); indices are exempt';
  const fix = 'Retry NSE fetch (one request; refused within a minute of the last try), or "NSE unreachable? Paste" (refuses a list for any other date); on the machine: docs/OPERATIONS.md ban-list section';
  const base = {why, consequence, fix, readAt};
  const nextSlot = slots.find(s => Number.isFinite(routine?.minutes) && hm(s) > routine.minutes);
  const nextText = nextSlot ? ` · next automatic try ${nextSlot}${facts.banEveningCutoff && hm(nextSlot) >= hm(facts.banEveningCutoff) ? ' (that one is for the next trading day)' : ''}` : '';
  const retry = {kind: 'retry', label: 'Retry NSE fetch', paste: true};
  if (state && typeof state === 'object' && state.check) {
    const attempts = Array.isArray(state.attempts) ? state.attempts : [];
    if (state.check === 'N/A') return check('ban', 'F&O ban list for today', {...base, state: 'N/A', consequence: '', detail: state.reason || 'not a trading day'});
    const list = state.list;
    if (state.check === 'PASS' && list && list.as_of_date === today) {
      const names = Array.isArray(list.names) ? list.names : [];
      const count = Number.isFinite(list.count) ? list.count : names.length;
      const fromNse = String(list.source || '').toUpperCase() === 'NSE';
      const fileDate = list.file_trade_date ? ` · "Securities in Ban For Trade Date ${nseDate(list.file_trade_date)}"` : '';
      const when = fromNse && list.fetched_at ? ` · fetched ${time(list.fetched_at)}` : list.loaded_at ? ` · loaded ${time(list.loaded_at)}` : '';
      return check('ban', 'F&O ban list for today', {...base, state: 'PASS', consequence: '',
        detail: `source ${fromNse ? 'NSE fo_secban.csv' : `${list.source || 'stored list'} (pasted)`}${fileDate}${when} · ${plural(count, 'name')}${names.length ? `: ${names.join(', ')}` : ''}`,
        lines: [
          ...(list.file_trade_date ? [] : ['file trade date: not recorded with this load (loaded before T-396 or without the header)']),
          'published-by-NSE time: UNAVAILABLE (the file carries no publish time)',
        ]});
    }
    const lines = attempts.length ? attempts.map(attemptLine) : ['no fetch attempt recorded since the previous evening'];
    const wait = Number(state.retry?.wait_seconds) || 0;
    if (wait > 0) lines.push(`Retry NSE fetch possible in ${wait} s (one request at a time keeps NSE from blocking this machine)`);
    if (state.check === 'WARN' && state.fallback) {
      const fb = state.fallback.list || {};
      const names = Array.isArray(fb.names) ? fb.names : [];
      const count = Number.isFinite(fb.count) ? fb.count : names.length;
      return check('ban', 'F&O ban list for today', {...base, state: 'WARN',
        consequence: "stock-option ideas are checked against the previous trading day's list until today's loads; indices are exempt",
        detail: `${state.fallback.label || state.reason}${fb.source ? ` · source ${String(fb.source).toUpperCase() === 'NSE' ? 'NSE fo_secban.csv' : `${fb.source} (pasted)`}` : ''} · ${plural(count, 'name')}${names.length ? `: ${names.join(', ')}` : ''}${nextText}`,
        lines, action: retry});
    }
    return check('ban', 'F&O ban list for today', {...base, state: 'FAIL',
      detail: `not loaded for ${nseDate(today)}${state.reason ? ` · ${state.reason}` : ''}${nextText}`, lines, action: retry});
  }
  if (stateError && !health && !banList) {
    return check('ban', 'F&O ban list for today', {...base, state: 'UNAVAILABLE',
      detail: `ban list unreadable (${stateError}) · fails closed: stock-option ideas UNAVAILABLE`, action: {kind: 'retry', label: 'Retry'}});
  }
  const loads = Array.isArray(banList?.loads) ? banList.loads : null;
  const todayLoad = loads?.find(l => l.as_of_date === today) || null;
  const source = (health?.sources || []).find(s => s.source === 'nse_fo_ban') || null;
  const job = (health?.jobs || []).find(j => j.module === 'market_events.cli') || null;
  const ban = health?.ban_list || null;
  if (ban && ban.trading_day === false) return check('ban', 'F&O ban list for today', {...base, state: 'N/A', consequence: '', detail: 'not a trading day'});
  if (!todayLoad && ban?.loaded !== true && ban?.fallback?.label) {
    // user 9 Oct 2026: today's missing, the gates use the previous trading day's list (batch-health says which)
    return check('ban', 'F&O ban list for today', {...base, state: 'WARN',
      consequence: "stock-option ideas are checked against the previous trading day's list until today's loads; indices are exempt",
      detail: `${ban.fallback.label}${nextText}`, action: retry});
  }
  if (todayLoad || ban?.loaded === true) {
    // the load ledger carries a COUNT, not the names (T-396 state carries the names)
    const count = Number(todayLoad?.symbols);
    const names = todayLoad && Number.isFinite(count) ? plural(count, 'name') : 'names: see the ban list';
    const fromNse = (todayLoad?.source || '').toUpperCase() === 'NSE';
    const header = source?.meta?.trade_date === today ? ` · "Securities in Ban For Trade Date ${nseDate(today)}"` : '';
    const fetched = fromNse && source?.last_success_at ? ` · fetched ${time(source.last_success_at)}` : todayLoad?.loaded_at ? ` · loaded ${time(todayLoad.loaded_at)}` : '';
    return check('ban', 'F&O ban list for today', {...base, state: 'PASS', consequence: '',
      detail: `source ${fromNse ? 'NSE fo_secban.csv' : todayLoad?.source ? `${todayLoad.source} (pasted)` : 'stored list'} · trade date ${nseDate(today)}${header}${fetched} · ${names}`,
      lines: ['published-by-NSE time: UNAVAILABLE (the file carries no publish time)']});
  }
  if (!health && !loads) {
    return check('ban', 'F&O ban list for today', {...base, state: 'UNAVAILABLE',
      detail: `ban list unreadable (${healthError || banError || 'Orchestrator did not answer'}) · fails closed: stock-option ideas UNAVAILABLE`,
      action: {kind: 'retry', label: 'Retry'}});
  }
  const attempts = [];
  if (source?.last_attempt_at) attempts.push(`last NSE attempt ${time(source.last_attempt_at)}: ${source.status}${source.error ? ` (${source.error})` : ''}`);
  if (source?.meta?.trade_date && source.meta.trade_date !== today) attempts.push(`last file fetched was for trade date ${nseDate(source.meta.trade_date)}, not today`);
  if (job && ['FAILED', 'TIMEOUT'].includes(job.status)) attempts.push(`nightly ${job.job} for ${job.session}: ${job.status} after ${job.attempts ?? '?'} attempt(s)${job.reason ? ` (${job.reason})` : ''}`);
  if (!attempts.length) attempts.push('no fetch attempt reported for today');
  attempts.push('earlier attempt times: not reported by batch-health (only the last attempt is stored)');
  // T-396: fails closed at any hour of a trading day (no "UNKNOWN before 08:05"): the 17:30 fetch covers today.
  return check('ban', 'F&O ban list for today', {...base, state: 'FAIL',
    detail: `not loaded for ${nseDate(today)}${nextText}`, lines: attempts, action: retry});
}

/** "weekly" / "monthly" from Kite's own expiry list: the last listed expiry of a calendar month is the monthly. */
export function expiryKind(expiries, iso) {
  const month = String(iso).slice(0, 7);
  const same = (expiries || []).filter(e => String(e).slice(0, 7) === month).sort();
  return same.length && same[same.length - 1] === iso ? 'monthly' : 'weekly';
}

/** Trading days from today to `iso`, counting both (the calendar decides; null when it cannot). */
export function tradingDaysTo(config, today, iso) {
  if (!today || !iso || iso < today) return null;
  let n = 0;
  for (let d = today, i = 0; d <= iso && i < 400; d = addDays(d, 1), i += 1) {
    const st = dayStatus(config?.schedule, config?.calendar, d).state;
    if (st === 'UNVERIFIED') return null;
    if (st === 'OPEN') n += 1;
  }
  return n;
}

/** 3. Calendar, expiries and events: market_calendar.json + session_schedule.yaml (server), contract facts, the plan's events. */
export function calendarCheck({config, routine, facts: cf, factsError = '', plan, planError = '', readAt = null}) {
  const today = routine?.date;
  const f = config?.facts || {};
  const why = 'From market_calendar.json and session_schedule.yaml; expiry dates come from Kite\'s instrument list (GET /api/orchestrator/contract-facts), never inferred. A holiday Tuesday moves that expiry to the previous trading day.';
  const status = today ? dayStatus(config?.schedule, config?.calendar, today) : {state: 'UNVERIFIED', reasons: ['clock unreadable']};
  const lines = [];
  if (status.state === 'HOLIDAY' || status.state === 'WEEKEND') {
    const next = nearestSession(config?.schedule, config?.calendar, today, 1);
    return check('cal', 'Calendar, expiries and events', {why, readAt, state: 'N/A',
      detail: `${dayLabel(today)} is ${status.state === 'HOLIDAY' ? 'an exchange holiday (market_calendar.json)' : 'a weekend'} · next session ${next ? dayLabel(next) : `${UNAVAILABLE} (calendar)`}`});
  }
  if (status.state === 'UNVERIFIED') {
    return check('cal', 'Calendar, expiries and events', {why, readAt, state: 'FAIL', detail: `trading day NOT verified: ${status.reasons.join('; ')}`,
      consequence: 'no new alerts today (the session schedule fails closed, T-360)', fix: 'docs/OPERATIONS.md: update market_calendar.json / session_schedule.yaml from the NSE circular'});
  }
  const symbols = cf?.symbols && typeof cf.symbols === 'object' ? Object.values(cf.symbols) : null;
  const expiringToday = [];
  if (!symbols) lines.push(`expiries ${UNAVAILABLE} · contract facts unreadable (${factsError || 'Orchestrator did not answer'})`);
  else {
    for (const row of symbols.sort((a, b) => String(a.symbol).localeCompare(String(b.symbol)))) {
      const near = row.nearest_expiry;
      if (!near) { lines.push(`${row.symbol}: expiry ${UNAVAILABLE} (${row.state || 'no facts'})`); continue; }
      if (near === today) expiringToday.push(row.symbol);
      const kind = expiryKind(row.expiries, near);
      const days = tradingDaysTo(config, today, near);
      const after = (row.expiries || []).filter(e => e > near).sort()[0];
      lines.push(`${row.symbol} ${kind} ${dayLabel(near)}${days !== null ? ` · ${days} trading day${days === 1 ? '' : 's'} counting today and the expiry day` : ''}${after ? ` · then ${expiryKind(row.expiries, after)} ${dayLabel(after)}` : ''}${row.state && row.state !== 'FRESH' ? ` · facts ${row.state}` : ''}`);
    }
    lines.push(`stock F&O monthly: ${UNAVAILABLE} here (contract facts list index option roots only)`);
    lines.push(`min_days_to_expiry ${f.minDaysToExpiry ?? UNAVAILABLE} (risk.yaml) counts calendar days, not trading days`);
  }
  // holidays in the next two weeks, with the session after each
  for (let d = addDays(today, 1), i = 0; i < 14; d = addDays(d, 1), i += 1) {
    if (dayStatus(config?.schedule, config?.calendar, d).state === 'HOLIDAY') {
      const next = nearestSession(config?.schedule, config?.calendar, d, 1);
      lines.push(`${dayLabel(d)} is an exchange holiday · next session after it ${next ? dayLabel(next) : UNAVAILABLE}`);
    }
  }
  if (expiringToday.length) {
    const close = hmText(routine?.phase?.times?.foCont?.[1]) || UNAVAILABLE;
    lines.unshift(`${expiringToday.join(', ')} EXPIRES TODAY · no fresh entry on expiring contracts (risk.yaml min_days_to_expiry ${f.minDaysToExpiry ?? UNAVAILABLE}) · plan exit ${f.planExit || UNAVAILABLE} (early_exit.yaml) · Zerodha MIS ${f.misFo || UNAVAILABLE} (broker_rules.yaml) · F&O close ${close}`);
  }
  const ev = eventsView(plan, planError);
  lines.push(`events today: ${ev.text}`);
  return check('cal', 'Calendar, expiries and events', {why, readAt, lines, state: symbols ? 'PASS' : 'UNKNOWN',
    detail: `trading day verified (calendar ${config?.calendar?.year}, verified ${config?.calendar?.verified_on || '?'}; schedule era ${status.era?.id || '?'})`,
    consequence: symbols ? '' : 'option expiry facts unknown: expiry-based checks read UNAVAILABLE', fix: symbols ? '' : 'docs/OPERATIONS.md: marketmind status (Insight data / contract facts)'});
}

/** 4. Data health: instrument catalogue, holiday list, previous-session candles, Kite quote age, Insight chain. */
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
    const fetched = newestStamp(rows.map(r => r.kite_fetched_at));
    const drift = Object.keys(cf.config_drift || {});
    const bad = rows.length === 0 || fresh.length < rows.length;
    lines.push({state: bad ? (early ? 'UNKNOWN' : 'FAIL') : drift.length ? 'FAIL' : 'PASS',
      text: `instrument catalogue ${bad ? `${fresh.length}/${rows.length} fresh${early ? ` (refreshes after ${cf.ready_time_ist})` : ''}` : 'read today'}${fetched ? ` · Kite list ${time(fetched)}` : ''} · lots ${lots || '—'}${drift.length ? ` · config drift: ${drift.join(', ')}` : ''}`});
  }
  // holiday list for this year
  const year = date ? Number(date.slice(0, 4)) : null;
  const cal = config?.calendar;
  lines.push(cal && cal.year === year && (cal.sources || []).length
    ? {state: 'PASS', text: `holiday list ${year} verified ${cal.verified_on || ''} (a year without one fails closed)`.trim()}
    : {state: 'FAIL', text: `holiday list for ${year ?? '?'} NOT verified (market_calendar.json year ${cal?.year ?? UNAVAILABLE}): fails closed`});
  // previous-session candles: the minute_history batch job
  const prev = date ? nearestSession(config?.schedule, config?.calendar, date, -1) : null;
  const candles = (health?.jobs || []).find(j => j.job === 'minute_history');
  if (!health) lines.push({state: 'UNAVAILABLE', text: `previous-session candles ${UNAVAILABLE} (batch health unreadable)`});
  else if (!candles) lines.push({state: 'UNKNOWN', text: 'previous-session candles: no minute_history job in batch health'});
  else {
    const ok = prev && candles.last_success_session && candles.last_success_session >= prev;
    lines.push({state: ok ? 'PASS' : prev ? 'FAIL' : 'UNKNOWN',
      text: `previous-session candles (${prev ? dayLabel(prev) : 'previous session UNAVAILABLE'}) ${ok ? 'synced' : 'NOT synced'} · minute_history last success ${candles.last_success_session || 'never'}${candles.finished_at ? ` · ran ${time(candles.finished_at)}` : ''}`});
  }
  // Kite quote age (index quotes); no quote before the pre-open
  const preopen = t.preopen?.[0] ?? null;
  const limit = config?.staleSeconds;
  if (beforeMinute(routine, preopen)) lines.push({state: 'UNKNOWN', text: `Kite quote age: n/a before ${hmText(preopen)} (no quotes yet)`});
  else {
    const stamp = newestStamp((indices?.indices || []).map(r => r.timestamp));
    const age = stamp ? ageSeconds(stamp, now) : null;
    if (routine.id === 'CLOSED') lines.push({state: 'UNKNOWN', text: age === null
      ? `Kite quote closed · ${indicesError || 'no timestamped index quote'}`
      : `Kite quote closed · last ${timeSec(stamp)} · ${ageText(age)} old`});
    else if (age === null) lines.push({state: 'UNAVAILABLE', text: `Kite quote age ${UNAVAILABLE} (${indicesError || 'no timestamped index quote'})`});
    else lines.push({state: limit === null || limit === undefined ? 'UNKNOWN' : age > limit ? 'FAIL' : 'PASS',
      text: `Kite quote age ${ageText(age)} (quote ${timeSec(stamp)}; stale after ${limit ?? UNAVAILABLE} s, ideas.yaml monitoring.quote_stale_seconds)`});
  }
  // Insight option chain: read the latest persisted chain timestamp via its read-only status endpoint.
  const snapshotsMatchDate = chainSnapshots?.date === date;
  const latestChain = snapshotsMatchDate ? newestStamp(Object.values(chainSnapshots?.symbols || {}).map(row => row?.last)) : null;
  const chainAge = latestChain ? ageSeconds(latestChain, now) : null;
  const svc = (sessionToday?.checks || []).find(c => c.name === 'Services');
  const insight = /insight (\w+)/i.exec(svc?.detail || '');
  if (beforeMinute(routine, t.open)) lines.push({state: 'UNKNOWN', text: `Insight chain: first snapshot after ${hmText(t.open)} (UNKNOWN until then, not a failure)`});
  else if (routine.id === 'CLOSED') lines.push(latestChain
    ? {state: 'UNKNOWN', text: `Insight chain closed · last ${timeSec(latestChain)} · ${ageText(chainAge)} old${insight ? ` · data service ${insight[1]}` : ''}`}
    : {state: chainSnapshotsError ? 'UNAVAILABLE' : 'FAIL', text: `Insight chain ${chainSnapshotsError ? `${UNAVAILABLE} (${chainSnapshotsError})` : `not recorded for ${date || 'today'}`}`});
  else if (!snapshotsMatchDate) lines.push({state: chainSnapshotsError || !chainSnapshots ? 'UNAVAILABLE' : 'FAIL',
    text: `Insight chain status ${UNAVAILABLE} (${chainSnapshotsError || (chainSnapshots?.date ? `response is for ${chainSnapshots.date}, expected ${date}` : 'snapshot status unreadable')})`});
  else if (!latestChain) lines.push({state: 'FAIL', text: `Insight chain not recorded for ${date || 'today'}`});
  else if (limit === null || limit === undefined) lines.push({state: 'UNKNOWN', text: `Insight chain latest ${timeSec(latestChain)} · ${ageText(chainAge)} old (stale limit ${UNAVAILABLE})`});
  else lines.push({state: chainAge > limit ? 'FAIL' : 'PASS', text: `Insight data service ${insight?.[1] || UNAVAILABLE} · chain snapshot ${ageText(chainAge)} old (captured ${timeSec(latestChain)}; stale after ${limit} s)`});
  const state = lines.some(l => l.state === 'FAIL') ? 'FAIL' : lines.some(l => l.state === 'UNAVAILABLE') ? 'UNAVAILABLE'
    : lines.some(l => l.state === 'UNKNOWN') ? 'UNKNOWN' : 'PASS';
  const detail = state === 'PASS' ? 'catalogue, calendar and candles are today\'s'
    : state === 'UNKNOWN' ? routine.id === 'CLOSED' ? 'market closed; latest readings are reference only' : 'part of it waits for the open'
      : 'see the failing lines';
  return check('data', 'Data health', {state, detail, lines: lines.map(l => `${l.state === 'PASS' ? '✓' : l.state === 'FAIL' ? '✗' : '?'} ${l.text}`), readAt,
    why: 'Services can be up with yesterday\'s data: a lot-size or expiry change, or an unsynced previous session, silently corrupts levels and sizing.',
    consequence: state === 'FAIL' ? 'levels and sizing may be wrong; option ideas read UNAVAILABLE where a fact is missing' : '',
    fix: state === 'FAIL' ? 'docs/OPERATIONS.md: marketmind status, then the batch rerun for the failing job' : ''});
}

/** 5. Start-of-day cash read (T-400): GET /api/orchestrator/risk-budget. Waits for the first read at/after the pre-open. */
export function cashCheck({risk, riskError = '', routine, readAt = null}) {
  const why = '1R is frozen for the day from the first Kite margins read at or after the pre-open (T-400 section 4.1), so a morning win does not raise the afternoon 1R.';
  const preopen = routine?.phase?.times?.preopen?.[0] ?? null;
  const base = {why, readAt};
  if (!risk) return check('risk', 'Start-of-day cash read', {...base, state: 'UNAVAILABLE', detail: `risk budget unreadable (${riskError || 'Orchestrator did not answer'}) · 1R and lots UNAVAILABLE`});
  const cap = risk.capital || {};
  if (risk.equity !== null && risk.equity !== undefined) {
    return check('risk', 'Start-of-day cash read', {...base, state: 'PASS', detail: `first margins read ${time(cap.as_of || risk.equity_as_of)} · today's 1R frozen · source ${risk.equity_source || cap.source || '?'}`});
  }
  const reason = risk.unavailable?.base || 'not read yet today';
  if (beforeMinute(routine, preopen)) {
    return check('risk', 'Start-of-day cash read', {...base, state: 'UNKNOWN', detail: `waits for the first margins read at or after ${hmText(preopen)} (T-400 section 4.1)`});
  }
  return check('risk', 'Start-of-day cash read', {...base, state: 'FAIL', detail: `${reason} · 1R and lots UNAVAILABLE`,
    consequence: 'idea sizing (lots) and the daily budget read UNAVAILABLE', fix: 'log in to Kite (check 1); the base is read on the next request'});
}

const fromSessionCheck = (today, name) => (today?.checks || []).find(c => c.name === name) || null;
const asState = s => (s === 'PASS' || s === 'FAIL' ? s : 'UNKNOWN');

/** 6-8. Services, SHADOW/forwarding and the recorder: Athena GET /session/today. */
export function sessionChecks({today, error = '', readAt = null}) {
  const at = today?.checked_at || readAt;
  const svc = fromSessionCheck(today, 'Services');
  const mode = fromSessionCheck(today, 'Trading mode SHADOW');
  const fwd = fromSessionCheck(today, 'Telegram forwarding OFF');
  const rec = fromSessionCheck(today, 'Session recorder');
  const unread = !today;
  const services = check('services', 'Services healthy', {readAt: at,
    state: unread ? 'UNAVAILABLE' : svc ? asState(svc.status) : 'UNKNOWN',
    detail: unread ? `session checks unreadable (${error || 'Athena did not answer'})` : svc?.detail || 'not reported',
    why: 'Read from each service\'s health. A FAIL names the service. Services up does not mean the data is fresh: see Data health.',
    consequence: svc?.status === 'FAIL' ? 'data from a down service is never shown as live' : '', fix: svc?.status === 'FAIL' ? 'docs/OPERATIONS.md: marketmind status, then marketmind restart outside market hours' : '',
    action: {kind: 'retry', label: 'Re-check'}});
  const modeState = unread ? 'UNAVAILABLE' : mode?.status === 'FAIL' || fwd?.status === 'FAIL' ? 'FAIL' : mode?.status === 'PASS' && fwd?.status === 'PASS' ? 'PASS' : 'UNKNOWN';
  const safe = check('mode', 'SHADOW mode, forwarding OFF', {readAt: at, state: modeState,
    detail: unread ? 'unreadable' : `${mode?.detail || 'mode not reported'} · ${fwd?.detail || 'forwarding not reported'} · no orders in any mode`,
    why: 'Safe defaults that change only on the machine, never from a browser. SHADOW records and analyses; nothing is sent or traded.',
    consequence: modeState === 'FAIL' ? 'a safe default is not in place: treat every alert as unapproved until it is restored on the machine' : '',
    fix: modeState === 'FAIL' ? 'on the machine only (service environment); docs/OPERATIONS.md' : '', action: {kind: 'link', label: 'Open the desk', href: '/orchestrator'}});
  let recDetail = unread ? 'unreadable' : rec?.detail || 'not reported';
  const ago = /Last write (\d+) s ago/.exec(recDetail);
  const checkedT = Date.parse(today?.checked_at);
  if (ago && Number.isFinite(checkedT)) recDetail = recDetail.replace(ago[0], `last write ${timeSec(checkedT - Number(ago[1]) * 1000)}`);
  const recorder = check('rec', 'Session recorder', {readAt: at, state: unread ? 'UNAVAILABLE' : rec ? asState(rec.status) : 'UNKNOWN', detail: recDetail,
    why: 'Records the session (reads the Orchestrator inbox only) for the evening review and replay. It starts itself; the age is shown as a clock time.',
    consequence: rec?.status === 'FAIL' ? 'no timing evidence for the evening review; nothing else is affected' : '', fix: rec?.status === 'FAIL' ? 'docs/MONDAY_RUNBOOK.md section 12 (manual start)' : '',
    action: {kind: 'retry', label: 'Re-check'}});
  return [services, safe, recorder];
}

/** The ordered checklist. On a holiday or weekend only the calendar check is shown (it says why). */
export function buildChecks(input) {
  const {routine} = input;
  const cal = calendarCheck({...input, facts: input.contractFacts, factsError: input.contractFactsError});
  if (routine.id === 'HOLIDAY' || routine.id === 'WEEKEND') return [cal];
  return [
    kiteCheck({status: input.kite, error: input.kiteError, readAt: input.kiteAt, machine: input.config?.machine, routine}),
    banCheck({state: input.banState, stateError: input.banStateError, health: input.health, healthError: input.healthError, banList: input.banList, banError: input.banError, routine, facts: input.config?.facts, readAt: input.banAt}),
    cal,
    dataCheck({...input, facts: input.contractFacts, factsError: input.contractFactsError, today: input.sessionToday}),
    cashCheck({risk: input.risk, riskError: input.riskError, routine, readAt: input.riskAt}),
    ...sessionChecks({today: input.sessionToday, error: input.sessionTodayError, readAt: input.sessionTodayAt}),
  ];
}

/** Readiness, owned by this page (other pages link here). N/A never counts; UNKNOWN before the open is not a failure. */
export function readiness(checks, routine) {
  const counted = (checks || []).filter(c => c.state !== 'N/A');
  const pass = counted.filter(c => c.state === 'PASS').length;
  // WARN (e.g. the previous day's ban list in use, user 9 Oct 2026) is usable, not a failure, and is named in the text
  const warned = counted.filter(c => c.state === 'WARN');
  const failed = counted.filter(c => c.state === 'FAIL' || c.state === 'UNAVAILABLE');
  if (routine && !routine.live && routine.id !== 'CLOSED') return {state: 'NO CHECKS', text: routine.text, pass, total: counted.length, failed: []};
  const state = failed.length ? 'FAIL' : pass + warned.length === counted.length ? 'PASS' : 'WAITING';
  const warnText = warned.length ? ` · WARN ${warned.map(c => c.title).join(', ')}` : '';
  const text = state === 'PASS' ? `PASS · ${pass}/${counted.length} checks pass${warnText}`
    : state === 'FAIL' ? `FAIL · ${pass}/${counted.length} pass · ${failed.map(c => c.title).join(', ')}`
      : `${pass}/${counted.length} pass · ${counted.length - pass} waiting (UNKNOWN is not a failure)`;
  return {state, text, pass, total: counted.length, failed: failed.map(c => c.id)};
}

/** "I read the checks": one action that records the four steps Athena knows, with the time. */
export const READ_STEPS = Object.freeze(['zerodha_login', 'health_check', 'mode_check', 'recorder_check']);
export function readMark(today) {
  const c = today?.confirmations || {};
  if (!READ_STEPS.every(s => c[s]?.confirmed_at)) return null;
  return READ_STEPS.map(s => c[s].confirmed_at).sort().slice(-1)[0];
}

// ── risk settings (T-400), PC and phone ─────────────────────────────────────────────────────────────────────────────

const pct = v => (v === null || v === undefined ? UNAVAILABLE : `${Number(v)}%`);
const range = rec => (Array.isArray(rec?.range) && rec.range.length === 2 ? `${rec.range[0]}-${rec.range[1]}%` : null);

/** Rows for the PC. Every rupee figure carries where it came from; unknowns read UNAVAILABLE with the reason. */
export function riskRows(risk, day, {riskError = '', dayError = '', routine} = {}) {
  if (!risk) return [{k: 'Risk settings', v: `${UNAVAILABLE} · ${riskError || 'risk budget unreadable'}`, tone: 'critical'}];
  const cap = risk.capital || {};
  const un = risk.unavailable || {};
  const preopen = routine?.phase?.times?.preopen?.[0] ?? null;
  const waiting = beforeMinute(routine, preopen) && risk.equity == null;
  const relation = cap.collateral_relation || 'UNVERIFIED';
  let baseText;
  if (risk.equity == null) baseText = waiting ? `UNKNOWN until the first margins read at or after ${hmText(preopen)}` : `${UNAVAILABLE} · ${un.base || 'not read'}`;
  else {
    const kiteBase = cap.opening_balance != null ? `Kite opening balance ${rupees(cap.opening_balance)}${cap.collateral != null ? ` − collateral ${rupees(cap.collateral)}` : ''} (collateral relation ${relation})` : 'Kite opening balance';
    baseText = `${rupees(risk.equity)} = lower of ${kiteBase} and your cap ${cap.cap_rupees != null ? rupees(cap.cap_rupees) : 'not set'} · binding: ${cap.cap_binds ? 'your cap' : 'Kite'} · read ${time(cap.as_of)}`;
  }
  const rec = risk.recommended || {};
  const oneR = risk.one_r != null ? `${rupees(risk.one_r)} = your ${pct(risk.risk_pct)}${range(rec.risk_pct) ? ` (recommended ${range(rec.risk_pct)})` : ''}` : `${waiting ? 'UNKNOWN' : UNAVAILABLE} · ${un.one_r || 'no base yet'}`;
  const used = day && day.used != null ? `used ${rupees(day.used)}` : `used ${UNAVAILABLE}${day?.unavailable?.used ? ` (${day.unavailable.used})` : dayError ? ` (${dayError})` : ''}`;
  const budget = risk.daily_budget_rupees != null
    ? `${risk.daily_limit_r} R = ${rupees(risk.daily_budget_rupees)} · ${used} = realised net loss + loss if every stop fills, from entry, charges included`
    : `${risk.daily_limit_r ?? '?'} R · ${waiting ? 'UNKNOWN' : UNAVAILABLE} until 1R is known`;
  const capRow = risk.max_capital_per_trade_rupees != null ? `${pct(risk.max_capital_per_trade_pct)} = ${rupees(risk.max_capital_per_trade_rupees)} per trade` : `${pct(risk.max_capital_per_trade_pct)} of the base`;
  return [
    {k: 'Base for 1R', v: baseText, tone: risk.equity == null ? 'action' : ''},
    {k: '1R', v: oneR, tone: risk.one_r == null ? 'action' : ''},
    {k: 'Daily budget', v: budget, tone: risk.daily_budget_rupees == null ? 'action' : ''},
    {k: 'Capital cap', v: capRow},
  ];
}

/** The phone sees the check state and its time only: no rupee figure leaves this function (T-400 review M6). */
export function riskForPhone(risk) {
  if (!risk) return null;
  return {equity: risk.equity == null ? null : 'READ', equity_as_of: risk.equity_as_of || risk.capital?.as_of || null,
    equity_source: risk.equity_source || null, capital: {as_of: risk.capital?.as_of || null},
    unavailable: risk.unavailable?.base ? {base: risk.unavailable.base} : {}};
}
export function phoneRiskLine(check) {
  if (!check) return UNAVAILABLE;
  return `${check.state}${check.readAt ? ` · read ${time(check.readAt)}` : ''} · amounts on the PC only`;
}

// ── controls: all of today's rows, honest about who can change them ─────────────────────────────────────────────────

export const NEVER_FROM_BROWSER = Object.freeze(['engine', 'forwarding', 'trading-mode']);
const HOW = {safety: 'read-only on purpose', 'no-endpoint': 'no safe write endpoint', control: 'control (this PC)', phone: 'read-only on the phone'};

/** lib/session-controls buildControls rows, with the T-396 honesty fixes. Only the alert cap is ever writable, and only on the PC. */
export function controlRows(input, {phone = true} = {}) {
  const rows = buildControls(input);
  return rows.map(row => {
    const writable = row.id === 'alert-cap' && row.writable === true && !phone && !NEVER_FROM_BROWSER.includes(row.id);
    const out = {...row, writable, how: writable ? HOW.control : row.id === 'alert-cap' && row.writable ? HOW.phone : HOW[row.readOnly] || HOW['no-endpoint']};
    if (row.id === 'alert-cap') out.change = 'Here on the PC, or the Alerts/day selector on the Orchestrator dashboard (same saved value). Moves to Settings later (one place, design Q4).';
    if (row.id === 'alert-budget') out.affects = 'Approval queue: ideas past this per-session budget are tracked, never shown. Know that ideas can be withheld; the desk shows "N tracked, not shown".';
    if (row.id === 'lan') out.affects = 'Phones on the home Wi-Fi can open MIA (passcode login). They are read-only until HTTPS is set up (then writes are allowed).';
    if (row.id === 'lan' && input.remoteViewer === true) out.value = 'ON · this page is open over the home Wi-Fi · read-only until HTTPS';
    if (row.id === 'batches' && input.batch) {
      const bt = (input.batch.jobs || []).find(j => j.job === 'backtest_run');
      out.value = `${(input.batch.jobs || []).length} jobs · ${row.value}${bt ? ` · backtest cache: last success ${bt.last_success_session || 'never'}` : ''}`;
    }
    return out;
  });
}
