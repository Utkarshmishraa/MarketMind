import {istClock as formatIstClock, timestampAge} from '@/lib/ist-format';
// T-394.2 status strip model (pure; unit-tested). Everything the strip prints comes from:
//   - the Orchestrator's session mode (GET /api/orchestrator/session/mode, the exchange calendar) -- preferred;
//   - mia/config read by this server (GET /api/shell/context: session_schedule.yaml, market_calendar.json, risk.yaml,
//     ideas.yaml) -- to print the boundaries and to split phases the server reports as one (auction vs after-auction,
//     early vs overnight);
//   - the browser clock -- for the countdown and the IST clock only.
// The review's must-fix 1 phase model: EARLY · PRE-OPEN · OPENING (quiet) · IN SESSION · [LAST HOUR] · AUCTION ·
// AFTER AUCTION · CLOSED · HOLIDAY · UNVERIFIED. A failure reads UNVERIFIED, never "open".
import {buildControls} from '@/lib/session-controls';
import {providerLabel} from '@/lib/data-sources';
import {ageSeconds, ageText} from '../dashboard/model';
import {dayLabel, hm, hmText, istNow, nearestSession, phaseAt} from '../dashboard/schedule';
import {KITE_TOKEN} from '../session/model';

export {KITE_TOKEN};

const TONE = {EARLY: 'decide', PREOPEN: 'decide', OPENING: 'action', SESSION: 'ok', LASTHOUR: 'action', AUCTION: 'action',
  POSTAUCTION: 'action', CLOSED: 'info', HOLIDAY: 'info', UNVERIFIED: 'critical'};

const KITE_EXPIRY_MIN = hm(KITE_TOKEN.expiresAt);

function localPhase(config, now) {
  if (!config || !config.schedule) return null;
  try { return phaseAt({schedule: config.schedule, calendar: config.calendar, rules: config.rules || {}}, now); } catch { return null; }
}

function nextSession(config, iso) {
  if (!config?.schedule || !config?.calendar || !iso) return null;
  try { return nearestSession(config.schedule, config.calendar, iso, 1); } catch { return null; }
}

/** LAST HOUR only when config names where it starts (rules.lastHourStart "HH:MM"); otherwise it is not shown. */
const lastHourStart = (config) => hm(config?.rules?.lastHourStart);

/**
 * The shell phase. `server` = the session-mode body (null when unreachable), `config` = /api/shell/context body (null
 * when unreadable), `now` = epoch ms. Returns {id, label, tone, reason, times, date, next}.
 */
export function shellPhase({server, config, now}) {
  const local = localPhase(config, now);
  const t = local?.times || {};
  const clock = istNow(now);
  const date = clock?.date || null;
  const minutes = clock?.minutes ?? null;
  const out = (id, extra = {}) => ({id, tone: TONE[id], times: t, date, ...extra, label: phaseText(id, {...extra, t, date, minutes, config})});

  if (!server || typeof server.mode !== 'string') {
    return out('UNVERIFIED', {reason: 'the exchange calendar (Orchestrator session mode) could not be read'});
  }
  if (server.mode === 'UNKNOWN' || server.calendar_verified === false) {
    return out('UNVERIFIED', {reason: server.label || 'the exchange calendar is not verified for today'});
  }
  if (server.mode === 'HOLIDAY') return out('HOLIDAY', {next: nextSession(config, date)});
  if (server.trading_day === false) return out('CLOSED', {weekend: true, next: nextSession(config, date)});
  // A trading day according to the server. If mia/config says holiday or weekend, the two calendars disagree: unverified.
  if (local && (local.id === 'HOLIDAY' || local.id === 'WEEKEND')) {
    return out('UNVERIFIED', {reason: `the Orchestrator calendar says trading day, mia/config says ${local.id.toLowerCase()}`});
  }
  const session = String(server.session || '');
  if (session === 'PRE_MARKET') return out('PREOPEN');
  if (session === 'OPENING') return out('OPENING');
  if (session === 'ACTIVE' || session === 'LATE_SESSION' || session === 'CLOSING') {
    const lh = lastHourStart(config);
    return out(lh !== null && minutes !== null && minutes >= lh ? 'LASTHOUR' : 'SESSION');
  }
  if (session === 'CLOSING_AUCTION') return out(local?.id === 'POSTAUCTION' ? 'POSTAUCTION' : 'AUCTION');
  if (session === 'POST_MARKET') return out('CLOSED', {afterClose: true, next: nextSession(config, date)});
  // Before the open (server PRE_OPEN from its own pre-open hour, or CLOSED overnight).
  const beforeOpen = server.mode === 'PRE_OPEN' || local?.id === 'EARLY' || local?.id === 'PREOPEN';
  if (beforeOpen) {
    if (minutes !== null && minutes >= KITE_EXPIRY_MIN) return out('EARLY');
    return out('CLOSED', {overnight: true});
  }
  return out('CLOSED', {afterClose: local?.id === 'CLOSED', next: nextSession(config, date)});
}

function phaseText(id, {t = {}, date, minutes, next, weekend, overnight, afterClose, reason, config}) {
  const at = (v) => hmText(v);
  switch (id) {
    case 'EARLY':
      return `EARLY · Kite token expires ${KITE_TOKEN.expiresAt} · log in on the live PC after ${KITE_TOKEN.expiresAt}`
        + (t.preopen ? ` · pre-open ${at(t.preopen[0])}` : '');
    case 'PREOPEN':
      return 'PRE-OPEN' + (t.foPreopen ? ` · F&O pre-open ${at(t.foPreopen[0])}–${at(t.foPreopen[1])}` : '')
        + (t.open !== null && t.open !== undefined ? ` · opens ${at(t.open)}` : '');
    case 'OPENING':
      return 'OPENING (quiet)' + (t.openingEnd !== null && t.openingEnd !== undefined ? ` · no new entries until ${at(t.openingEnd)}` : '');
    case 'SESSION':
    case 'LASTHOUR': {
      const head = id === 'LASTHOUR' ? `LAST HOUR from ${at(lastHourStart(config))}` : 'IN SESSION';
      const parts = [head];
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
      return `HOLIDAY · next session ${next ? dayLabel(next) : 'UNAVAILABLE (calendar)'}`;
    case 'CLOSED':
      if (overnight) return `CLOSED · session today ${dayLabel(date)}${t.preopen ? ` · pre-open ${at(t.preopen[0])}` : ''}`;
      if (weekend) return `CLOSED · weekend · next session ${next ? dayLabel(next) : 'UNAVAILABLE (calendar)'}`;
      return `CLOSED${afterClose ? ` · session of ${dayLabel(date)} over` : ''} · next session ${next ? dayLabel(next) : 'UNAVAILABLE (calendar)'}`;
    default:
      return `UNVERIFIED · no new alerts${reason ? ` · ${reason}` : ''}`;
  }
}

/**
 * Countdown to the server's next boundary: the server's opens_in/closes_in seconds less the time since it was read.
 * The browser clock is used here only. null when the server gave no boundary.
 */
export function countdown(server, serverAt, now) {
  if (!server || !Number.isFinite(serverAt)) return null;
  const elapsed = Math.max(0, Math.floor((now - serverAt) / 1000));
  const pick = (v) => (Number.isFinite(v) ? Math.max(0, v - elapsed) : null);
  const opens = pick(server.opens_in_seconds);
  if (opens !== null) return {kind: 'opens', seconds: opens, text: `opens in ${ageText(opens)}`};
  const closes = pick(server.closes_in_seconds);
  if (closes !== null) return {kind: 'closes', seconds: closes, text: `${server.session === 'CLOSING_AUCTION' ? 'F&O closes' : 'continuous session ends'} in ${ageText(closes)}`};
  return null;
}

const AFTER = new Set(['CLOSED', 'HOLIDAY', 'EARLY', 'PREOPEN']);

/** The oldest of a list of ISO stamps (the strip shows the oldest index quote: a newest one would hide a stale one). */
export function oldestStamp(stamps) {
  let best = null, bestT = Infinity;
  for (const s of stamps || []) { const t = Date.parse(s); if (Number.isFinite(t) && t < bestT) { best = s; bestT = t; } }
  return best;
}

/**
 * The Kite pill. `kite` = {connected, hasCredentials, tokenExpired, tokenUnverified} (undefined while checking, null
 * when unreadable); `machine` = 'live' | 'dev' | null; `stamps` = index quote timestamps.
 */
/** HH:MM in IST for an ISO time, or null (T-839). */
export function istClock(iso) {
  return formatIstClock(iso) || null;
}

export function kiteView({kite, machine, phase, stamps, staleSeconds, now}) {
  if (machine === 'dev') return {text: 'dev PC · never logs in to Kite', short: 'dev PC · no Kite', tone: 'info', kind: 'dev'};
  if (kite === undefined) return {text: 'Kite …', short: 'Kite …', tone: 'info', kind: 'checking'};
  if (kite === null) return {text: 'Kite status unreadable', short: 'Kite status unreadable', tone: 'action', kind: 'unknown'};
  if (kite.connected) {
    const oldest = oldestStamp(stamps);
    const age = oldest ? ageSeconds(oldest, now) : null;
    const reading = timestampAge(oldest, now);
    const skew = reading.title ? {title: reading.title} : {};
    const pid = phase?.id;
    const since = istClock(kite.connectedSince);
    const connected = reading.title ? `Kite · ${ageText(age)}` : since ? `Kite connected · ${since}` : 'Kite connected';
    if (phase?.afterClose || pid === 'CLOSED' || pid === 'POST_MARKET') {
      // T-913: the F&O close of the day's schedule era (15:40 since 3 Aug 2026), never the old constant 15:30
      const close = Array.isArray(phase?.times?.foCont) ? hmText(phase.times.foCont[1]) : '';
      return close
        ? {text: `Kite logged in · closed · last ${close}`, short: connected, tone: 'info', kind: 'closed', age, ...skew}
        : {text: 'Kite logged in · closed · close time UNAVAILABLE (session schedule)', short: connected, tone: 'info', kind: 'closed', age, ...skew};
    }
    if (age === null) return {text: 'Kite logged in · quote age unavailable', short: connected, tone: 'info', kind: 'ok'};
    if (pid === 'AUCTION') return {text: 'Kite logged in · quotes frozen (auction)', short: connected, tone: 'info', kind: 'frozen', age, ...skew};
    if (AFTER.has(pid)) {
      const when = pid === 'EARLY' || pid === 'PREOPEN' ? 'before the open' : 'market closed';
      return {text: `Kite logged in · last quotes ${ageText(age)} old (${when})`, short: connected, tone: 'info', kind: 'closed', age, ...skew};
    }
    const limit = Number.isFinite(staleSeconds) && staleSeconds > 0 ? staleSeconds : null;
    if (limit === null) return {text: `Kite logged in · quotes ${ageText(age)} · stale limit unavailable`, short: `Kite · ${ageText(age)} · limit unavailable`, tone: 'action', kind: 'stale', age, ...skew};
    if (age > limit) return {text: `Kite logged in · quotes ${ageText(age)} · STALE (over ${limit} s)`, short: `Kite STALE ${ageText(age)}`, tone: 'action', kind: 'stale', age, ...skew};
    // T-839 (owner 16 Oct): the short chip counted the index-quote age (2-15 s, reset by every poll), which read as a
    // connection timer restarting on each page; with the login time known it shows that instead, steady across pages.
    if (since) return {text: `Kite connected · ${since} IST · quotes ${ageText(age)}`, short: connected, tone: 'ok', kind: 'ok', age, since, ...skew};
    return {text: `Kite connected · quotes ${ageText(age)}`, short: connected, tone: 'ok', kind: 'ok', age, ...skew};
  }
  if (kite.tokenUnverified) return {text: 'Kite unverified (Kite unreachable)', short: 'Kite unverified', tone: 'action', kind: 'unverified'};
  if (kite.tokenExpired) {
    const live = phase && !['CLOSED', 'HOLIDAY', 'UNVERIFIED'].includes(phase.id);
    return {text: `Kite token expired at ${KITE_TOKEN.expiresAt} next day · log in on the live PC`, short: `Kite: log in (expired ${KITE_TOKEN.expiresAt})`, tone: live ? 'critical' : 'action', kind: 'expired'};
  }
  return {text: 'Kite not logged in · log in on the live PC', short: 'Kite not logged in', tone: 'action', kind: 'none'};
}

/** The data-source pill, only while some family's source is not Kite (review must-fix 2). null when all Kite / unknown. */
export function dataSourcePill(selection) {
  const names = [...new Set(Object.values(selection && typeof selection === 'object' ? selection : {}).filter(Boolean))];
  if (!names.length || names.every((n) => n === 'KITE')) return null;
  // owner 20 Oct: the remote (Fyers-backed) Insight server is decommissioned; any non-Kite source (replay, a test
  // source) is named and kept in view
  const label = names.map((n) => providerLabel(n).short).join(' + ');
  const detail = Object.entries(selection).map(([family, name]) => `${family.replace(/_/g, ' ')}: ${providerLabel(name).long}`).join(' · ');
  return {text: `Data: ${label}`, label, short: 'Data: not Kite', detail, tone: 'action'};
}

/** The mode pill from the Orchestrator settings overview (read-only). "no orders" is a fixed fact of the system. */
export function modeView(overview) {
  if (!overview) return {text: 'Mode not reported · no orders', short: 'Mode not reported', phone: 'Mode not reported', tone: 'action', mode: null};
  const rows = buildControls({overview});
  const tm = rows.find((r) => r.id === 'trading-mode');
  const mode = tm && tm.value && tm.value !== 'not reported' ? String(tm.value).toUpperCase() : null;
  return modePill(mode);
}

/** One mode pill for a reported trading mode (null = not reported). */
function modePill(mode) {
  // T-607: the one-row header shows the short form. T-1183: nothing is forwarded, so the pill names no forwarding.
  const modeText = mode || 'Mode not reported';
  return {text: `${modeText} · no orders`, short: modeText, phone: modeText, tone: mode === 'SHADOW' ? 'info' : 'action', mode};
}

/**
 * T-1291: the trading mode as the readiness read reports it. GET /session/today is already polled by the shell on every
 * page (once a minute); the server's "Trading mode SHADOW" check carries the Orchestrator's own mode as "Mode <MODE>"
 * (mia/server session_controller). Copied, never inferred: null when the check or its mode is missing or unknown.
 */
export function readinessMode(today) {
  const check = (Array.isArray(today?.checks) ? today.checks : []).find((c) => /^trading mode\b/i.test(String(c?.name || '')));
  const match = /^Mode\s+([A-Z_]+)$/i.exec(String(check?.detail || '').trim());
  const mode = match ? match[1].toUpperCase() : null;
  return mode && mode !== 'UNKNOWN' ? mode : null;
}

/** T-1291: the mode pill on pages without the settings overview (T-1266), from the readiness read. */
export function readinessModeView(today) {
  if (today === undefined) return {text: 'mode …', tone: 'info'};
  const mode = readinessMode(today);
  return mode ? modePill(mode) : {text: 'mode UNAVAILABLE', tone: 'info'};
}

/** T-607: the phase pill's short form for the one-row header (the head of the label, e.g. "IN SESSION", "UNVERIFIED"). */
export const phaseShort = (phase) => String(phase?.label || '').split(' · ')[0];

/** The browser tab title: "Page · MarketMind". */
export const tabTitle = (pageName) => (pageName ? `${pageName} · MarketMind` : 'MarketMind');
