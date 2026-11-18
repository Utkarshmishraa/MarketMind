// T-2507 wave 1 (audit M2, M4): the ONE web reader of the session state. CLAUDE.md "every process is time-aware": the
// owner of session rules is core/market_schedule.py; the web never holds a clock rule of its own. Every boundary here is
// read from the schedule the Orchestrator serves (config/context payload: session_schedule.yaml eras with their segments,
// and schedule.session_days, the reader's day answers, T-1208 / T-1641); the browser clock gives only "now". A missing
// input makes the phase UNAVAILABLE / UNVERIFIED, never a guess.
//   phaseAt / phaseOf  the phase at `now` from the served schedule (was dashboard/schedule.js phaseAt, settings phaseFor)
//   shellPhase         the header's session state: the Orchestrator's session mode first, the schedule to split phases
//                      the server reports as one (was shell/model.js shellPhase)
//   closingAuctionNote the one closing-auction note (was dashboard freezeNote and market-insight frozenInfo)
import {dayLabel, dayStatus, hm, hmText, istNow, nearestSession} from './market-calendar.js';
import {KITE_TOKEN} from './kite-state';

// A served JSON body: its fields are read as the server sends them.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Served = Record<string, any>;
type Window = [number, number];
export type SessionTimes = {preopen: Window | null; foPreopen: Window | null; open: number | null; cmClose: number | null;
  auction: Window | null; indexFrozen: Window | null; foCont: Window | null; indexCloseKnown: number | null; cmCloseKnown: number | null;
  foCloseKnown: number | null; lastEntry: number | null};
export type Phase = {id: string; frozen?: boolean; reason?: string; date?: string; minutes?: number; status?: string; reasons?: string[];
  era?: string | null; times?: SessionTimes; next?: string | null; last?: string | null; indexFrozen?: boolean; closeOf?: string | null};
const win = (segments: Served | null | undefined, seg: string, key: string): Window | null => {
  const w = segments?.[seg]?.[key];
  if (!Array.isArray(w) || w.length !== 2) return null;
  const a = hm(w[0]), b = hm(w[1]);
  return a === null || b === null ? null : [a, b];
};
const at = (segments: Served | null | undefined, seg: string, key: string): number | null => hm(segments?.[seg]?.[key]);

/**
 * T-873 / T-874: a config time is either 'HH:MM' (a policy literal) or a session-schedule anchor such as 'INDEX.close',
 * 'CM_CAS.open' or 'CM_CAS.close-15m' (the server's market_schedule.resolve_time grammar), resolved in ``era``.
 * Returns minutes after midnight, or null when the anchor's segment / boundary is missing (shown as UNAVAILABLE).
 */
export function resolveTime(era: Served | null | undefined, text: unknown): number | null {
  const m = /^([A-Z_]+)\.(open|close|official_close)(?:([+-])(\d+)m)?$/.exec(String(text ?? '').trim());
  if (!m) return hm(text);
  const s = era?.segments || {};
  const base: number | null | undefined = m[2] === 'official_close' ? at(s, m[1], 'official_close_known_at') : (win(s, m[1], 'continuous') || [])[m[2] === 'open' ? 0 : 1];
  if (!Number.isFinite(base)) return null;
  return (base as number) + (m[4] ? Number(m[4]) * (m[3] === '-' ? -1 : 1) : 0);
}

/** T-2867 (live 5 Nov: the System session card named holidays and expiries but no pre-open, open or close time): the
 *  day's session times in the one wording, from the schedule block of the session answer (the session owner's
 *  core/market_schedule.py, never a coded time): "Pre-open 09:00 to 09:08 · opens 09:15 · closes 15:30 (F&O 15:30)".
 *  '' when the schedule has no continuous session (holiday, unread). */
export function sessionDayLine(era: Served | null | undefined): string {
  const t = sessionTimes(era);
  if (t.open === null) return '';
  const pre = t.preopen ? `Pre-open ${hmText(t.preopen[0])} to ${hmText(t.preopen[1])}` : '';
  // T-2867 (live 6 Nov: "closes 15:15"): 15:15 is where continuous trading of F&O stocks ends, before their closing
  // auction; the cash market's close is the other stocks' (CM_NONCAS). All from the schedule, none coded.
  const other = win(era?.segments, 'CM_NONCAS', 'continuous');
  const close = other ? other[1] : t.cmClose;
  const inBrackets = [t.auction ? `F&O stocks: auction ${hmText(t.auction[0])} to ${hmText(t.auction[1])}` : '',
    t.foCont && t.foCont[1] !== close ? `F&O ${hmText(t.foCont[1])}` : ''].filter(Boolean).join('; ');
  return [pre, `${pre ? 'opens' : 'Opens'} ${hmText(t.open)}`, close !== null ? `closes ${hmText(close)}${inBrackets ? ` (${inBrackets})` : ''}` : ''].filter(Boolean).join(' · ');
}

/** T-2867: the session answer (GET session/mode schedule) names its era but sends only the continuous windows; the full
 *  era (pre-open, auction) is in the served schedule (config/context). The full era only when its windows are the answer's:
 *  a special session keeps the answer's own times, nothing borrowed from a regular day. */
export function sessionDayEra(answer: Served | null | undefined, schedule: Served | null | undefined): Served | null | undefined {
  const era = (schedule?.eras || []).find((e: Served) => e.id === answer?.era);
  const cont = (segs: Served | null | undefined) => win(segs, 'CM_CAS', 'continuous');
  const a = cont(answer?.segments), b = cont(era?.segments);
  return a && b && a[0] === b[0] && a[1] === b[1] ? era : answer;
}

/** Every boundary the pages label, from the era (null when the era does not define it). */
export function sessionTimes(era: Served | null | undefined, rules: Served = {}): SessionTimes {
  const s = era?.segments || {};
  const cmCont = win(s, 'CM_CAS', 'continuous');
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
    lastEntry: resolveTime(era, rules.lastEntry),   // T-874: 'INDEX.close' (the spot freezes then), resolved per era
  };
}

/**
 * The phase at `now`.
 *   EARLY       trading day, before the pre-open (gap UNAVAILABLE, VIX = previous close)
 *   PREOPEN     CM pre-open window (the gap appears once the F&O pre-open ends and a pre-open price arrives)
 *   SESSION     continuous trading
 *   AUCTION     CM_CAS closing auction: stock and index spot frozen (options still trade)
 *   POSTAUCTION auction over, official index/stock close known, F&O still trading
 *   CLOSED      after the F&O close
 * `config` = {schedule (with session_days), rules: {lastEntry}}. T-2122: no OPENING phase (the opening window is deleted).
 */
export function phaseAt(config: Served | null | undefined, now?: unknown): Phase {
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
  let id: string;
  if (m < t.preopen[0]) id = 'EARLY';
  else if (m < t.open) id = 'PREOPEN';
  else if (t.auction ? m < t.auction[0] : m < (t.cmClose as number)) id = 'SESSION';
  else if (t.auction && m < t.auction[1]) id = 'AUCTION';
  else if (m < t.foCont[1]) id = t.auction ? 'POSTAUCTION' : 'SESSION';
  else id = 'CLOSED';
  const indexFrozen = Boolean(t.indexFrozen && m >= t.indexFrozen[0] && m < t.indexFrozen[1]);
  return {...base, id, times: t, frozen: id === 'AUCTION', indexFrozen, last,
    // the session whose close the quotes show: today once it is over, else the previous trading day
    closeOf: id === 'CLOSED' || id === 'POSTAUCTION' ? clock.date : id === 'EARLY' || id === 'PREOPEN' ? last : null};
}

/** phaseAt for a config/context body that may be missing or malformed: null instead of a throw. */
export function phaseOf(config: Served | null | undefined, now?: unknown): Phase | null {
  if (!config || !config.schedule) return null;
  try { return phaseAt({schedule: config.schedule, rules: config.rules || {}}, now); } catch { return null; }
}


export const isBeforeOpen = (id: unknown): boolean => id === 'EARLY' || id === 'PREOPEN';
export const isAfterClose = (id: unknown): boolean => id === 'CLOSED' || id === 'HOLIDAY' || id === 'WEEKEND';

// ── the header's session state ──────────────────────────────────────────────────────────────────────────────────────
// T-394.2: the Orchestrator's session mode (GET /api/ideas/session/mode, the exchange calendar) is preferred; the
// served schedule prints the boundaries and splits phases the server reports as one (auction vs after-auction, early vs
// overnight). Phase model: EARLY · PRE-OPEN · IN SESSION · [LAST HOUR] · AUCTION · AFTER AUCTION · CLOSED · HOLIDAY ·
// NO CALENDAR (id UNVERIFIED). A failure reads NO CALENDAR, never "open" (T-1728).
const TONE: Record<string, string> = {EARLY: 'decide', PREOPEN: 'decide', SESSION: 'ok', LASTHOUR: 'action', AUCTION: 'action',
  POSTAUCTION: 'action', CLOSED: 'info', HOLIDAY: 'info', UNVERIFIED: 'critical'};
const KITE_EXPIRY_MIN = hm(KITE_TOKEN.expiresAt);

function nextSession(config: Served | null | undefined, iso: string | null): string | null {
  if (!config?.schedule || !iso) return null;
  try { return nearestSession(config.schedule, iso, 1); } catch { return null; }
}
/** LAST HOUR only when config names where it starts (rules.lastHourStart "HH:MM"); otherwise it is not shown. */
const lastHourStart = (config: Served | null | undefined): number | null => hm(config?.rules?.lastHourStart);

/**
 * The header phase. `server` = the session-mode body (null when unreachable), `config` = the config/context body (null
 * when unreadable), `now` = epoch ms. Returns {id, label, tone, reason, times, date, next}.
 */
type PhaseExtra = {next?: string | null; weekend?: boolean; overnight?: boolean; afterClose?: boolean; reason?: string};
export type ShellPhase = PhaseExtra & {id: string; tone: string; times: Partial<SessionTimes>; date: string | null; label: string};
export function shellPhase({server, config, now}: {server: Served | null | undefined; config: Served | null | undefined; now?: unknown}): ShellPhase {
  const local = phaseOf(config, now);
  const t: Partial<SessionTimes> = local?.times || {};
  const clock = istNow(now);
  const date = clock?.date || null;
  const minutes = clock?.minutes ?? null;
  const out = (id: string, extra: PhaseExtra = {}): ShellPhase => ({id, tone: TONE[id], times: t, date, ...extra, label: phaseText(id, {...extra, t, date, minutes, config})});

  if (!server || typeof server.mode !== 'string') {
    return out('UNVERIFIED', {reason: 'the exchange calendar (ideas service session mode) could not be read'});
  }
  if (server.mode === 'UNKNOWN' || server.calendar_verified === false) {
    return out('UNVERIFIED', {reason: server.label || 'the exchange calendar is not verified for today'});
  }
  if (server.mode === 'HOLIDAY') return out('HOLIDAY', {next: nextSession(config, date)});
  if (server.trading_day === false) return out('CLOSED', {weekend: true, next: nextSession(config, date)});
  // A trading day according to the server. If core/config says holiday or weekend, the two calendars disagree: unverified.
  if (local && (local.id === 'HOLIDAY' || local.id === 'WEEKEND')) {
    return out('UNVERIFIED', {reason: `the ideas service calendar says trading day, core/config says ${local.id.toLowerCase()}`});
  }
  const session = String(server.session || '');
  if (session === 'PRE_MARKET') return out('PREOPEN');
  if (session === 'ACTIVE' || session === 'LATE_SESSION' || session === 'CLOSING') {
    const lh = lastHourStart(config);
    return out(lh !== null && minutes !== null && minutes >= lh ? 'LASTHOUR' : 'SESSION');
  }
  if (session === 'CLOSING_AUCTION') return out(local?.id === 'POSTAUCTION' ? 'POSTAUCTION' : 'AUCTION');
  if (session === 'POST_MARKET') return out('CLOSED', {afterClose: true, next: nextSession(config, date)});
  // Before the open (server PRE_OPEN from its own pre-open hour, or CLOSED overnight).
  const beforeOpen = server.mode === 'PRE_OPEN' || local?.id === 'EARLY' || local?.id === 'PREOPEN';
  if (beforeOpen) {
    if (minutes !== null && minutes >= (KITE_EXPIRY_MIN as number)) return out('EARLY');
    return out('CLOSED', {overnight: true});
  }
  return out('CLOSED', {afterClose: local?.id === 'CLOSED', next: nextSession(config, date)});
}

function phaseText(id: string, {t = {}, date, minutes, next, weekend, overnight, afterClose, reason, config}: PhaseExtra & {t?: Partial<SessionTimes>;
  date: string | null; minutes: number | null; config: Served | null | undefined}): string {
  const at = (v: unknown): string => hmText(v);
  switch (id) {
    case 'EARLY':
      return `EARLY · Kite token expires ${KITE_TOKEN.expiresAt} · log in on the live PC after ${KITE_TOKEN.expiresAt}`
        + (t.preopen ? ` · pre-open ${at(t.preopen[0])}` : '');
    case 'PREOPEN':
      return 'PRE-OPEN' + (t.foPreopen ? ` · F&O pre-open ${at(t.foPreopen[0])}–${at(t.foPreopen[1])}` : '')
        + (t.open !== null && t.open !== undefined ? ` · opens ${at(t.open)}` : '');
    case 'SESSION':
    case 'LASTHOUR': {
      const head = id === 'LASTHOUR' ? `LAST HOUR from ${at(lastHourStart(config))}` : 'IN SESSION';
      const parts: string[] = [head];
      if (t.lastEntry !== null && t.lastEntry !== undefined) {
        parts.push(minutes !== null && minutes >= t.lastEntry ? `entries closed ${at(t.lastEntry)}` : `entries to ${at(t.lastEntry)}`);
      }
      if (t.auction) parts.push(`auction ${at(t.auction[0])}`);
      if (t.foCont) parts.push(`F&O to ${at(t.foCont[1])}`);
      return parts.join(' · ');
    }
    case 'AUCTION':
      return `AUCTION${t.auction ? ` ${at(t.auction[0])}–${at(t.auction[1])}` : ''} · cash and index frozen`
        + (t.foCont ? ` · options trade to ${at(t.foCont[1])}` : ' · options still trade');
    case 'POSTAUCTION':
      return `AFTER AUCTION · index close known${t.foCont ? ` · F&O to ${at(t.foCont[1])}` : ''}`;
    case 'HOLIDAY':
      return `HOLIDAY · next session ${next ? dayLabel(next) : 'not known (calendar unread)'}`;
    case 'CLOSED':
      if (overnight) return `CLOSED · session today ${dayLabel(date)}${t.preopen ? ` · pre-open ${at(t.preopen[0])}` : ''}`;
      if (weekend) return `CLOSED · weekend · next session ${next ? dayLabel(next) : 'not known (calendar unread)'}`;
      return `CLOSED${afterClose ? ` · session of ${dayLabel(date)} over` : ''} · next session ${next ? dayLabel(next) : 'not known (calendar unread)'}`;
    default:
      return `NO CALENDAR · no new alerts${reason ? ` · ${reason}` : ''}`;
  }
}

// ── the closing auction (review must-fix 4) ─────────────────────────────────────────────────────────────────────────
/**
 * The ONE closing-auction note. From the CM_CAS auction start every CAS stock's continuous price and the index spot stop
 * (NSE closing auction session; session_schedule.yaml INDEX frozen / CM_CAS auction). `frozen`: the spot is frozen now
 * (the phase's AUCTION, or the Insight service's own session flag); `window`: [from, to] of the freeze as minutes or
 * 'HH:MM'; `closeAfter`: when the official close is known; `optionsTo`: the F&O close. Times come from the served
 * schedule only. -> {frozen, since, text}; text '' while not frozen.
 */
export function closingAuctionNote({frozen = false, window = null, closeAfter = null, optionsTo = null}: {frozen?: boolean; window?: readonly unknown[] | null;
  closeAfter?: unknown; optionsTo?: unknown} = {}): {frozen: boolean; since: string | null; text: string} {
  const t = (v: unknown): string => (typeof v === 'string' ? v : hmText(v));
  const w = Array.isArray(window) && window.length === 2 ? window.map(t) : null;
  if (!frozen) return {frozen: false, since: w ? w[0] : null, text: ''};
  const close = closeAfter === null || closeAfter === undefined ? '' : t(closeAfter);
  const fo = optionsTo === null || optionsTo === undefined ? '' : t(optionsTo);
  const text = [`Closing auction${w ? ` ${w[0]}–${w[1]}` : ''}: index and stock prices are frozen, not live.`,
    close ? `Official close after ${close}.` : '', fo ? `Options trade to ${fo}.` : ''].filter(Boolean).join(' ');
  return {frozen: true, since: w ? w[0] : null, text};
}

/** The note for a phase from phaseAt (the Dashboard's auction window). */
export const phaseAuctionNote = (phase: Phase | null | undefined) => {
  const t: Partial<SessionTimes> = phase?.times || {};
  return closingAuctionNote({frozen: phase?.id === 'AUCTION', window: t.auction || null,
    closeAfter: t.cmCloseKnown ?? t.auction?.[1] ?? null, optionsTo: t.foCont?.[1] ?? null});
};
