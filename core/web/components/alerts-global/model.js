import {ageLabel as sharedAgeLabel, clampAge, timestampAge} from '@/lib/ist-format';
// T-394.3 global critical banner: pure model (unit-tested in tests/global-alerts.test.jsx). Everything here is derived from
// the Orchestrator /monitor payload. T-1181: every alert RULE (classify, plan, banner, sound, mute) lives in the Desk's
// alerts-fx.js, imported through ./fx; this file only adapts its output to the shell banner and stores nothing secret.
import fx from './fx';
import deskPoll from '@/lib/desk-logic/desk-poll.js';
import {sessionPeriod} from '@/lib/poll-cadence';
import {planServiceEffects} from './service-alerts';
import {actNowEffect} from '@/lib/alert-view.js';
// The /monitor URLs: ./monitor-paths.js (the web app's one GET /monitor module).
export const ACKS_PATH = '/api/ideas/alerts/acks';
export const ACK_PATH = '/api/ideas/alerts/ack';
export const ALERTS_POLL_MS = 15000;
/** The alerts poll period now: PUSH_SAFETY_MS while the event stream is open, else ALERTS_POLL_MS; off-market (the shell's
 *  session/mode answer, lib/poll-cadence) at least PUSH_SAFETY_MS, a hidden tab included (time-awareness G10 #10: a hidden
 *  tab polled every 15 s all night while the stream was down). The poll footer's stale mark uses the same period. */
export const alertsPollMs = (pushOpen = false, session = undefined) =>
  sessionPeriod(pushOpen ? deskPoll.PUSH_SAFETY_MS : ALERTS_POLL_MS, session, deskPoll.PUSH_SAFETY_MS);
// T-3092: a hidden owner tab with the stream open still reads this often (a lost change hint never costs a whole safety period)
export const HIDDEN_OWNER_SAFETY_MS = 60000;
/** How long the shell waits between alert reads: visible tabs as before; a hidden owner tab at the safety period. */
export const shellPollMs = (hidden, pushOpen) => (hidden && pushOpen ? HIDDEN_OWNER_SAFETY_MS : alertsPollMs(pushOpen));
/** T-3092: a stream frame that says an alert was raised: it wakes a hidden owner tab at once. */
export function isAlertRaised(ev) {
  let hint = ev?.data;
  if (typeof hint === 'string') { try { hint = JSON.parse(hint); } catch { return false; } }
  return Boolean(hint) && hint.type === 'alert_raised';
}
export const FIRED_KEY = 'mm-alert-fired';   // ids an owner tab (or the desk) already handled, per IST day, same origin
export const ACKED_KEY = 'mm-alert-acked';   // ids acknowledged in this browser, per IST day (server acks are read too)
export const RECEIVED_KEY = 'mm-alert-received';   // T-2404: id -> ms this browser first received the alert, per IST day
export const PREFS_KEY = fx.PREFS_KEY;       // T-909: the one sound on / off (shared with /orchestrator-ui on this origin)
// The shell's sound families for your trades (siren = stop / money at risk, coins = exit as planned, T-3111 consider = a
// stale price or a failed monitoring pass: nothing is watching this trade; it was marked handled with no sound, so "not
// being watched" was silent); an idea's notification (everyEvent, T-3092) plays its own sound.
export const SHELL_SOUNDS = Object.freeze(['siren', 'coins', 'consider']);

const num = (v) => (v === null || v === undefined || v === '' ? NaN : Number(v));
const str = (v) => (v === null || v === undefined ? '' : String(v));

/** CRITICAL for the global banner: the rule lives in alerts-fx.js (T-1181: no copy here). */
export const isBannerEffect = fx.isBannerEffect;

// T-909 (owner 17 Oct): sound on / off only, read and written exactly as the desk does (alerts-fx readSoundPrefs): an old
// saved volume is ignored, an old mute is honoured. Sounds play at full level; the system volume decides loudness.
export function readPrefs(storage) {
  let raw = null;
  try { raw = storage?.getItem(PREFS_KEY) ?? null; } catch { raw = null; }
  return fx.readSoundPrefs(raw);
}
export function writePrefs(storage, muted) {
  try { storage?.setItem(PREFS_KEY, fx.soundPrefsValue(muted)); } catch { /* preference store blocked */ }
}

/** A per-day id set from storage (an earlier day's set is empty). */
export function readDaySet(storage, key, day) {
  try {
    const v = JSON.parse(storage?.getItem(key) || 'null');
    return new Set(v && v.day === day && Array.isArray(v.ids) ? v.ids.map(String) : []);
  } catch { return new Set(); }
}
const DAY_SET_MAX = 500;
/** T-3114: the ids a day set keeps past its cap: every id still in the payload (``listed``), else the alert would ring
 *  again; only ids no longer listed are pruned, oldest first. */
export function dayIdsToKeep(set, listed = new Set()) {
  const ids = [...set];
  if (ids.length <= DAY_SET_MAX) return ids;
  const gone = ids.filter((id) => !listed.has(id));
  const drop = new Set(gone.slice(0, Math.min(gone.length, ids.length - DAY_SET_MAX)));
  return ids.filter((id) => !drop.has(id));
}
export function writeDaySet(storage, key, day, set, listed) {
  try { storage?.setItem(key, JSON.stringify({day, ids: dayIdsToKeep(set, listed)})); } catch { /* preference store blocked */ }
}

/** T-2404: id -> ms when this browser first received each alert (per IST day, kept across reloads and shared by the
 *  tabs of this origin). A payload's alerts not seen before are stamped `now` and written back; the map is returned. */
export function readReceipts(storage, day) {
  try {
    const v = JSON.parse(storage?.getItem(RECEIVED_KEY) || 'null');
    return new Map(v && v.day === day && v.at && typeof v.at === 'object'
      ? Object.entries(v.at).filter(([, ms]) => Number.isFinite(ms)) : []);
  } catch { return new Map(); }
}
export function stampReceipts(storage, day, monitor, now) {
  const got = readReceipts(storage, day);
  let added = false;
  for (const a of Array.isArray(monitor?.alerts) ? monitor.alerts : []) {
    const id = fx.alertId(a);
    if (id && !got.has(id)) { got.set(id, now); added = true; }
  }
  if (added) {
    try { storage?.setItem(RECEIVED_KEY, JSON.stringify({day, at: Object.fromEntries([...got].slice(-500))})); }
    catch { /* preference store blocked: the receipt is now on every read, as before */ }
  }
  return got;
}

/** The alerts-fx context for a payload (quiet window and flood mode come from the server's alerts_policy). */
export function fxContext({monitor, now, fired, acked, prefs, soundReady}) {
  const policy = monitor?.alerts_policy?.enabled ? monitor.alerts_policy : null;
  const quiet = Boolean(policy && policy.quiet_from && policy.quiet_until && now >= Date.parse(policy.quiet_from) && now < Date.parse(policy.quiet_until));
  const flood = Boolean(policy && monitor?.alert_stats?.flood);
  return {fired, acked, quiet, flood, reduced: false, muted: Boolean(prefs?.muted), soundReady: Boolean(soundReady)};
}

/** alerts-fx classify + plan for one payload. */
export function evaluate({monitor, now, fired = new Set(), acked = () => false, prefs = {muted: false}, soundReady = true,
  received = null}) {
  if (!monitor) return {effects: [], ctx: null};
  const ctx = fxContext({monitor, now, fired, acked, prefs, soundReady});
  // T-911: the Desk checks come from the one alert service (monitor.alerts_derived), with the ids the desk uses
  const planned = fx.plan(fx.classify({now, alerts: monitor.alerts || [], active: monitor.active || [], day: fx.istDayOf(now), derived: monitor.alerts_derived,
    receivedAt: received ? (id) => received.get(id) : undefined}), ctx);
  const effects = fx.applyFlow(planned, monitor.alerts_policy?.idea_flow);   // T-3092: how loudly ideas arrive; every row stays
  // T-2126: the watchdog's service alerts (all CRITICAL) and T-3190's lost-data alerts (warn), planned by the same
  // alerts-fx rules (./service-alerts); they join after the trade CRITICALs, ahead of the rest
  const service = planServiceEffects(monitor, now, ctx);
  if (!service.length) return {effects, ctx};
  const crit = effects.filter((e) => e.severity === 'critical');
  return {effects: [...crit, ...service, ...effects.filter((e) => e.severity !== 'critical')], ctx};
}

/** T-1181: the CRITICAL-tier alert ids of a /monitor payload (the Dashboard's count looks their acknowledgements up). */
export const criticalAlertKeys = (monitor) => (monitor?.alerts || [])
  .filter((a) => String(a?.tier || '').toLowerCase() === 'critical' && a.event_id).map((a) => String(a.event_id));

/** Banner items (most severe first) with the contract, the stop and the LTP of the held position when the payload has them. */
export function bannerItems(effects, monitor, now) {
  const rows = new Map((monitor?.active || []).map((r) => [str(r.position_id || r.key), r]));
  const at = new Map((monitor?.alerts || []).map((a) => [str(a.alert_key || a.event_id), Date.parse(a.event_at)]));   // T-911: effect ids are alert keys
  return (effects || []).filter(isBannerEffect).map((e) => {
    const row = rows.get(str(e.positionId)) || null;
    const t = at.get(e.id);
    return {
      id: e.id, event: e.event, severity: e.severity, source: e.source, label: e.label, text: e.text,
      // T-1115: alerts-fx sets a STOP_HIT's detail only after a trail ("Trailing stop reached: … · Trail history: …")
      ...(e.event === 'STOP_HIT' && e.detail ? {trail: e.detail} : {}),
      ...(e.everyEvent && e.detail ? {verification: e.detail} : {}),   // T-3092: 'Not verified: ...' or 'Ready, verified'
      contract: str(e.tradingsymbol || row?.tradingsymbol || e.symbol), symbol: e.symbol,
      stop: num(row ? fx.rowStop(row) : null), ltp: num(row?.ltp),   // T-2050: the stop in force (alerts-fx rowStop)
      ...(timestampAge(t, now).title ? {ageTitle: timestampAge(t, now).title} : {}),
      ageS: Number.isFinite(t) ? clampAge(Math.round((now - t) / 1000)) : null,
    };
  });
}

const price = (v) => (Number.isFinite(v) ? v.toFixed(2) : null);
export const ageLabel = (seconds, now = Date.now()) => Number.isFinite(seconds) ? sharedAgeLabel(seconds, now) : null;

/** "contract · rule stop 184.00 reached · LTP 182.40 · 3 s · your decision" (design §5). */
export function bannerLine(item) {
  const stop = price(item.stop);
  const what = item.event === 'STOP_HIT' && item.trail ? item.trail
    : item.event === 'STOP_HIT' && stop ? `rule stop ${stop} reached`
    : item.event === 'STOP_APPROACHING' && stop ? `stop ${stop} approaching`
    : item.verification ? `${item.label}: ${item.verification}` : item.label;
  return [item.contract, what, price(item.ltp) ? `LTP ${price(item.ltp)}` : null, ageLabel(item.ageS), 'your decision']
    .filter(Boolean).join(' · ');
}

/** Acknowledge = seen. Offered only when the server said this session may write (not read-only, flag known). */
export const canAcknowledge = (readOnly) => readOnly === false;

/** T-3523: one click's own reference (the server's idempotency key, T-3503): made once per click, sent again on a retry. */
export function newClientRef(rand = globalThis.crypto) {
  if (rand && typeof rand.randomUUID === 'function') return rand.randomUUID();
  return `c-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
}

/** The body of POST /alerts/ack for one banner item (the desk's alerts-fx sends the same fields); ``ref`` = the click's
 *  client_ref (T-3523). */
export const ackBody = (item, ref) => ({key: item.id, symbol: item.symbol || '', kind: item.event,
  tier: item.severity === 'critical' ? 'critical' : 'action', source: 'web-shell', ...(ref ? {client_ref: String(ref)} : {})});

/** T-3523: POST one click's body; a lost request or a 5xx is tried again (``tries`` in all) with the SAME body, so the
 *  server answers the retry ``replayed`` instead of writing a second row. A 4xx answer is final. Returns the last response
 *  (null when every try failed to reach the server). */
export async function postClick(fetchFn, url, body, tries = 2) {
  const init = {method: 'POST', headers: {'content-type': 'application/json'}, body: JSON.stringify(body)};
  let res = null;
  for (let i = 0; i < tries; i += 1) {
    try { res = await fetchFn(url, init); } catch { res = null; continue; }
    if (res && res.status < 500) return res;
  }
  return res;
}

// ── T-2037: snooze, dismiss and Clear all (the one place these rules live; the Desk imports them from here) ─────────
export const SNOOZE_PATH = '/api/ideas/alerts/snooze';
export const DISMISS_PATH = '/api/ideas/alerts/dismiss';
export const SESSION_END = 'session_end';   // POST /alerts/snooze minutes: until today's session end (server: market_schedule)

/** An alert the one alert service holds (an id it can snooze / dismiss), not a browser-only check or a data notice. */
export const isServerAlert = (item) => Boolean(item && item.id) && (item.source === 'alert'
  || (item.source === 'derived' && !String(item.id).startsWith('d:')));
// T-2037: the server's snooze rule (alert_acks CriticalSnoozeRefused: a critical alert is acknowledged, never snoozed),
// not the banner rule (that is alerts-fx.isBannerEffect, T-1181): one lookup of the two critical spellings on the wire.
const CRITICAL_WIRE = new Set(['critical', 'crit']);
const isCritical = (item) => CRITICAL_WIRE.has(item?.severity) || CRITICAL_WIRE.has(item?.tier);
const onPosition = (item) => Boolean(item?.positionId || item?.quick?.positionId);

/** Snooze: a writable session, a server alert, never a CRITICAL one (the server refuses it too). */
export const canSnooze = (item, readOnly) => canAcknowledge(readOnly) && isServerAlert(item) && !isCritical(item);
/** Dismiss: a writable session, a server alert, never a CRITICAL one on a position (that one is acknowledged only). */
export const canDismiss = (item, readOnly) => canAcknowledge(readOnly) && isServerAlert(item) && !(isCritical(item) && onPosition(item));

/** The snooze lengths offered now: the server's minutes, plus "until the session ends" while the server offers it. */
export function snoozeChoices(acks, now) {
  const minutes = Array.isArray(acks?.snooze_minutes) && acks.snooze_minutes.length ? acks.snooze_minutes : [5, 15];
  const out = minutes.map((m) => ({minutes: Number(m), label: `${Number(m)} min`}));
  const end = Date.parse(acks?.snooze_session_end || '');
  if (Number.isFinite(end) && end > now) out.push({minutes: SESSION_END, label: 'Until close'});
  return out;
}

export const snoozeBody = (item, minutes, ref) => ({...ackBody(item, ref), minutes});
export const dismissBody = (ids, source = 'web-shell') => ({alert_ids: [...new Set((ids || []).map(String))], source});

/** "Clear all" for one listed section: dismiss what may be dismissed, acknowledge a CRITICAL alert on a position. */
export function clearAllPlan(items, readOnly) {
  const plan = {dismiss: [], ack: []};
  if (!canAcknowledge(readOnly)) return plan;
  for (const item of items || []) {
    if (canDismiss(item, false)) plan.dismiss.push(item.id);
    else if (isServerAlert(item)) plan.ack.push(item);
  }
  return plan;
}

/** The ack read's snoozes still running: id -> snooze end (ms). */
export function activeSnoozes(acks, now) {
  const out = new Map();
  for (const a of acks?.acks || []) {
    const until = Date.parse(a?.snooze_until || '');
    if (a && a.snoozed !== false && Number.isFinite(until) && until > now) out.set(String(a.key), until);
  }
  return out;
}

/** What rings for this evaluation: new effects with a siren / coins sound (alerts-fx decided mute etc.); Chrome's
 *  notices follow it (chrome-notify.js). */
export const soundsToPlay = (effects) => (effects || []).filter((e) => e.isNew && e.sound && (e.everyEvent || SHELL_SOUNDS.includes(e.sound)));

/** Owner 16 Nov 2026: what the shell's speaker plays: sounds follow the banner rule only (lib/alert-view.js
 *  actNowEffect), so a new or watch idea, a near level or a service alert is silent (still listed and notified). */
export const shellSounds = (effects) => soundsToPlay(effects).filter(actNowEffect);

export const handledIds = fx.handledIds;

/** T-3092: what the sound queue does now. Ready, verified first, then by rank, the group's notice last; one sound at a time
 *  (coalesce spaces them). {drop: acknowledged, no sound; merged: older than ``freshMs`` (a tab that just opened or unlocked):
 *  one sound for them all; next: the next idea to ring}. Pure. */
export function nextRings(queue, now, isAcked, freshMs) {
  const rank = (e) => (e.flow === 'group' ? -Infinity : e.verified ? Infinity : e.rank ?? -1);
  const list = [...queue].sort((a, b) => rank(b) - rank(a));
  const drop = list.filter((e) => isAcked(e.id));
  const open = list.filter((e) => !isAcked(e.id));
  const old = (e) => now - (e.firedAt ?? e.at ?? now) > freshMs;
  return {drop, merged: open.filter(old), next: open.find((e) => !old(e)) || null};
}

/** T-3114: the sound queues of a tab that no longer plays are empty (the owner tab plays them: they are not handled), and so
 *  are yesterday's. q = {pending, rings, queueDay}. */
export function rollSoundQueues(q, owner, day) {
  if (!owner || (q.queueDay && q.queueDay !== day)) { q.pending.clear(); q.rings.clear(); }
  q.queueDay = day;
}

/** T-3114: on each payload a queued sound stays only while its alert is still open and not handled elsewhere: not resolved,
 *  acknowledged, snoozed, dismissed (plan: visual 'none') or played by another tab (the fired set). */
export function pruneSoundQueue(queue, effects, fired) {
  const open = new Set((effects || []).filter(fx.isOpenEffect).map((e) => e.id));
  for (const id of [...queue.keys()]) if (!open.has(id) || fired.has(id)) queue.delete(id);
  return queue;
}

/** T-3114: one pass of the sound queues. q.pending = id -> {eff, at}: sounds about your trades, first, and marked handled only
 *  once played (or when past ``freshMs``, acknowledged or muted); q.rings = the ideas (nextRings). ``play(eff)`` -> played;
 *  ``fired`` is updated in place; returns whether it changed. */
export function drainSounds(q, {fired, isAcked, muted, now, freshMs, play, onPlayed = () => {}}) {
  const before = fired.size;
  const done = (queue, id) => { queue.delete(id); fired.add(id); };
  const gone = (id) => muted || fired.has(id) || isAcked(id);
  for (const [id, p] of [...q.pending]) {
    // T-3111: a critical sound is never silenced for being late (plan's Q-009 rule): it plays once unless acknowledged
    if (gone(id) || (now - p.at > freshMs && p.eff?.severity !== 'critical')) done(q.pending, id);
    else if (play(p.eff)) { done(q.pending, id); onPlayed(p.eff); }
  }
  const {drop, merged, next} = nextRings(q.rings.values(), now, gone, freshMs);
  drop.forEach((e) => done(q.rings, e.id));
  if (merged.length) { if (play(merged[0])) merged.forEach((e) => done(q.rings, e.id)); }
  else if (next && play(next)) done(q.rings, next.id);
  return fired.size !== before;
}
