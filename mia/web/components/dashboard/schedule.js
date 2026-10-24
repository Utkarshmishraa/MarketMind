// T-395 Dashboard: the session phase from the exchange schedule (config/session_schedule.yaml, T-360/D-003). Pure
// functions, no clock literals: every boundary is read from the schedule era that covers the day. T-1641: whether a day
// is a session is NOT decided here: it is the server's one schedule reader's answer (mia/market_schedule.py, written to
// config/session_days.json and attached by the server loader as schedule.session_days), so a served special session
// (Muhurat Sun 8 Nov 2026) is a session with its own windows and the browser holds no weekday / holiday rule.
// A missing input makes the phase UNAVAILABLE / UNVERIFIED, never a guess.

// ── a parser for the small YAML subset the schedule file uses (its header: quoted strings, inline lists) ─────────────

function stripComment(line) {
  let quote = '';
  for (let i = 0; i < line.length; i += 1) {
    const ch = line[i];
    if (quote) { if (ch === quote) quote = ''; continue; }
    if (ch === '"' || ch === "'") { quote = ch; continue; }
    if (ch === '#' && (i === 0 || /\s/.test(line[i - 1]))) return line.slice(0, i);
  }
  return line;
}

function splitFlow(body) {
  const out = [];
  let quote = '', current = '';
  for (const ch of body) {
    if (quote) { current += ch; if (ch === quote) quote = ''; continue; }
    if (ch === '"' || ch === "'") { quote = ch; current += ch; continue; }
    if (ch === ',') { out.push(current.trim()); current = ''; continue; }
    current += ch;
  }
  if (current.trim()) out.push(current.trim());
  return out;
}

export function yamlScalar(raw) {
  const v = String(raw ?? '').trim();
  if (v === '' || v === 'null' || v === '~') return null;
  if (v.startsWith('[') && v.endsWith(']')) return splitFlow(v.slice(1, -1)).map(yamlScalar);
  if ((v.startsWith('"') && v.endsWith('"')) || (v.startsWith("'") && v.endsWith("'"))) return v.slice(1, -1);
  if (v === 'true') return true;
  if (v === 'false') return false;
  if (/^-?\d+(\.\d+)?$/.test(v)) return Number(v);
  return v;
}

const KEY = /^("[^"]*"|'[^']*'|[^:"'\s][^:]*?):(\s+|$)/;

export function parseYamlSubset(text) {
  const lines = String(text || '').split(/\r?\n/).map(stripComment)
    .filter(l => l.trim())
    .map(l => ({indent: l.length - l.trimStart().length, text: l.trim()}));
  let i = 0;
  function block(indent) {
    if (i >= lines.length) return null;
    return lines[i].text.startsWith('-') ? seq(indent) : map(indent);
  }
  function map(indent) {
    const out = {};
    while (i < lines.length && lines[i].indent === indent && !lines[i].text.startsWith('- ') && lines[i].text !== '-') {
      const m = KEY.exec(lines[i].text);
      if (!m) { i += 1; continue; }
      const key = yamlScalar(m[1]);
      const rest = lines[i].text.slice(m[0].length);
      i += 1;
      if (rest.trim()) { out[key] = yamlScalar(rest); continue; }
      if (i < lines.length && (lines[i].indent > indent || (lines[i].indent === indent && lines[i].text.startsWith('-')))) {
        out[key] = block(lines[i].indent);
      } else out[key] = null;
    }
    return out;
  }
  function seq(indent) {
    const out = [];
    while (i < lines.length && lines[i].indent === indent && (lines[i].text.startsWith('- ') || lines[i].text === '-')) {
      const rest = lines[i].text.slice(1).trim();
      if (!rest) { i += 1; out.push(i < lines.length && lines[i].indent > indent ? block(lines[i].indent) : null); continue; }
      if (KEY.test(rest) && !/^["'[]/.test(rest)) {
        // "- key: value" opens a mapping whose keys sit two columns in
        lines[i] = {indent: indent + 2, text: rest};
        out.push(map(indent + 2));
        continue;
      }
      out.push(yamlScalar(rest));
      i += 1;
    }
    return out;
  }
  return lines.length ? block(lines[0].indent) : null;
}

// ── IST clock ───────────────────────────────────────────────────────────────────────────────────────────────────────

const IST_OFFSET_MS = 5.5 * 3600 * 1000;
const DAY_MS = 86400000;

/** {date: 'YYYY-MM-DD', minutes (fractional, with seconds), weekday 0=Sun} in IST, or null. */
export function istNow(value) {
  const t = value instanceof Date ? value.getTime() : typeof value === 'number' ? value : Date.parse(value);
  if (!Number.isFinite(t)) return null;
  const ist = new Date(t + IST_OFFSET_MS);
  return {date: ist.toISOString().slice(0, 10), weekday: ist.getUTCDay(),
    minutes: ist.getUTCHours() * 60 + ist.getUTCMinutes() + ist.getUTCSeconds() / 60};
}

export const hm = text => {
  const m = /^(\d{1,2}):(\d{2})$/.exec(String(text ?? '').trim());
  return m ? Number(m[1]) * 60 + Number(m[2]) : null;
};
export const hmText = minutes => (Number.isFinite(minutes)
  ? `${String(Math.floor(minutes / 60)).padStart(2, '0')}:${String(Math.floor(minutes % 60)).padStart(2, '0')}` : '');

const addDays = (iso, n) => new Date(Date.parse(`${iso}T00:00:00Z`) + n * DAY_MS).toISOString().slice(0, 10);
const weekdayOf = iso => new Date(`${iso}T00:00:00Z`).getUTCDay();
const DAY_NAMES = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
/** "Wed 21 Oct" */
export const dayLabel = iso => (iso ? `${DAY_NAMES[weekdayOf(iso)]} ${String(Number(iso.slice(8, 10))).padStart(2, '0')} ${MONTHS[Number(iso.slice(5, 7)) - 1]}` : '');

// ── schedule era and day status: the server reader's answer (schedule.session_days, T-1641) ───────────────────────

/** The served special session on `iso` (its own era, e.g. Muhurat Sun 8 Nov 2026), or null: the server reader's answer. */
export const specialSession = (schedule, iso) => schedule?.session_days?.special?.[iso] || null;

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

const win = (segments, seg, key) => {
  const w = segments?.[seg]?.[key];
  if (!Array.isArray(w) || w.length !== 2) return null;
  const a = hm(w[0]), b = hm(w[1]);
  return a === null || b === null ? null : [a, b];
};
const at = (segments, seg, key) => hm(segments?.[seg]?.[key]);
/**
 * T-873 / T-874: a config time is either 'HH:MM' (a policy literal) or a session-schedule anchor such as 'INDEX.close',
 * 'CM_CAS.open' or 'CM_CAS.close-15m' (the server's market_schedule.resolve_time grammar), resolved in ``era``.
 * Returns minutes after midnight, or null when the anchor's segment / boundary is missing (shown as UNAVAILABLE).
 */
export function resolveTime(era, text) {
  const m = /^([A-Z_]+)\.(open|close|official_close)(?:([+-])(\d+)m)?$/.exec(String(text ?? '').trim());
  if (!m) return hm(text);
  const s = era?.segments || {};
  const base = m[2] === 'official_close' ? at(s, m[1], 'official_close_known_at') : (win(s, m[1], 'continuous') || [])[m[2] === 'open' ? 0 : 1];
  if (!Number.isFinite(base)) return null;
  return base + (m[4] ? Number(m[4]) * (m[3] === '-' ? -1 : 1) : 0);
}

/** Every boundary the dashboard labels, from the era (null when the era does not define it). */
export function sessionTimes(era, rules = {}) {
  const s = era?.segments || {};
  const cmCont = win(s, 'CM_CAS', 'continuous');
  const openingMinutes = Number.isFinite(rules.openingMinutes) ? rules.openingMinutes : null;
  return {
    preopen: win(s, 'CM_CAS', 'preopen'),
    foPreopen: win(s, 'FO', 'preopen'),
    open: cmCont ? cmCont[0] : null,
    cmClose: cmCont ? cmCont[1] : null,
    auction: win(s, 'CM_CAS', 'auction'),
    indexFrozen: win(s, 'INDEX', 'frozen'),
    foCont: win(s, 'FO', 'continuous'),
    indexCloseKnown: at(s, 'INDEX', 'official_close_known_at'),
    cmCloseKnown: at(s, 'CM_CAS', 'official_close_known_at'),
    foCloseKnown: at(s, 'FO', 'official_close_known_at'),
    openingMinutes,
    openingEnd: cmCont && openingMinutes !== null ? cmCont[0] + openingMinutes : null,
    lastEntry: resolveTime(era, rules.lastEntry),   // T-874: 'INDEX.close' (the spot freezes then), resolved per era
  };
}

/**
 * The dashboard phase at `now`.
 *   EARLY       trading day, before the pre-open (gap UNAVAILABLE, VIX = previous close)
 *   PREOPEN     CM pre-open window (the gap appears once the F&O pre-open ends and a pre-open price arrives)
 *   OPENING     the first risk.yaml opening_session_no_trade_minutes after the open
 *   SESSION     continuous trading
 *   AUCTION     CM_CAS closing auction: stock and index spot frozen (options still trade)
 *   POSTAUCTION auction over, official index/stock close known, F&O still trading
 *   CLOSED      after the F&O close
 * `config` = {schedule (with session_days), rules: {openingMinutes, lastEntry}}.
 */
export function phaseAt(config, now) {
  const clock = istNow(now);
  const schedule = config?.schedule || null;
  if (!clock) return {id: 'UNAVAILABLE', reason: 'clock unreadable', frozen: false};
  const status = dayStatus(schedule, clock.date);
  const base = {date: clock.date, minutes: clock.minutes, status: status.state, reasons: status.reasons, era: status.era?.id || null};
  if (status.state === 'WEEKEND' || status.state === 'HOLIDAY') {
    return {...base, id: status.state, frozen: false, times: sessionTimes(status.era, config?.rules),
      next: nearestSession(schedule, clock.date, 1), last: nearestSession(schedule, clock.date, -1)};
  }
  if (status.state === 'UNVERIFIED') return {...base, id: 'UNVERIFIED', frozen: false, reason: status.reasons.join('; ')};
  const t = sessionTimes(status.era, config?.rules);
  if (!t.preopen || t.open === null || !t.foCont) {
    return {...base, id: 'UNAVAILABLE', frozen: false, times: t,
      reason: `schedule era ${status.era?.id || '?'} lacks the CM_CAS pre-open/continuous or FO continuous window`};
  }
  const m = clock.minutes;
  const last = nearestSession(schedule, clock.date, -1);
  let id;
  if (m < t.preopen[0]) id = 'EARLY';
  else if (m < t.open) id = 'PREOPEN';
  else if (t.openingEnd !== null && m < t.openingEnd) id = 'OPENING';
  else if (t.auction ? m < t.auction[0] : m < t.cmClose) id = 'SESSION';
  else if (t.auction && m < t.auction[1]) id = 'AUCTION';
  else if (m < t.foCont[1]) id = t.auction ? 'POSTAUCTION' : 'SESSION';
  else id = 'CLOSED';
  const indexFrozen = Boolean(t.indexFrozen && m >= t.indexFrozen[0] && m < t.indexFrozen[1]);
  return {...base, id, times: t, frozen: id === 'AUCTION', indexFrozen, last,
    // the session whose close the quotes show: today once it is over, else the previous trading day
    closeOf: id === 'CLOSED' || id === 'POSTAUCTION' ? clock.date : id === 'EARLY' || id === 'PREOPEN' ? last : null};
}

/** One line for the phase pill: every time is printed from the schedule / risk.yaml. */
export function phaseLabel(phase) {
  const t = phase.times || {};
  switch (phase.id) {
    case 'EARLY': return `EARLY · pre-open from ${hmText(t.preopen?.[0])} · opens ${hmText(t.open)}`;
    case 'PREOPEN': return `PRE-OPEN · opens ${hmText(t.open)}${t.foPreopen ? ` · pre-open prices from about ${hmText(t.foPreopen[1])}` : ''}`;
    case 'OPENING': return `OPENING · no new entries until ${hmText(t.openingEnd)} (risk.yaml opening_session_no_trade_minutes ${t.openingMinutes})`;
    case 'SESSION': return `IN SESSION${t.lastEntry !== null ? ` · entries to ${hmText(t.lastEntry)}` : ' · entry cut-off UNAVAILABLE'} · F&O to ${hmText(t.foCont?.[1])}`;
    case 'AUCTION': return `CLOSING AUCTION ${hmText(t.auction?.[0])}–${hmText(t.auction?.[1])} · options trade to ${hmText(t.foCont?.[1])} · spot frozen`;
    case 'POSTAUCTION': return `CLOSING · index close known ${hmText(t.indexCloseKnown)} · options trade to ${hmText(t.foCont?.[1])}`;
    case 'CLOSED': return `CLOSED · session of ${dayLabel(phase.date)} · index close ${hmText(t.indexCloseKnown)} · F&O ${hmText(t.foCloseKnown)}`;
    case 'HOLIDAY': return `HOLIDAY · next session ${phase.next ? dayLabel(phase.next) : 'UNAVAILABLE (calendar)'}`;
    case 'WEEKEND': return `WEEKEND · next session ${phase.next ? dayLabel(phase.next) : 'UNAVAILABLE (calendar)'}`;
    case 'UNVERIFIED': return `SCHEDULE UNVERIFIED · ${phase.reason}`;
    default: return `SESSION SCHEDULE UNAVAILABLE · ${phase.reason || 'unknown'}`;
  }
}

export const isBeforeOpen = id => id === 'EARLY' || id === 'PREOPEN';
export const isAfterClose = id => id === 'CLOSED' || id === 'HOLIDAY' || id === 'WEEKEND';
