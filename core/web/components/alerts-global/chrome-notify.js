'use client';
// T-3102 (owner 6 Nov 2026: "web view is the current target on chrome"): a Chrome system notification for an alert, on the
// desktop, while Chrome runs with an app tab open (visible or in the background). new Notification only: no service worker
// (T-480 UD-6 stands), no server sender, nothing reaches a closed browser or a phone.
//   which      what rings (T-3092: model soundsToPlay over alerts-fx plan and applyFlow, the list drainRings' queue is made
//              from): one per ringing alert or idea, one for a window's group notice, whose members are recorded as shown
//              in that group. It does not wait for drainRings' audio unlock: a background tab nobody clicked has no audio
//   one        only the tab that owns sound asks (coordinator.js), and the browser-wide day set stops a second one after
//              the owner tab changes; the alert id as tag lets Chrome replace rather than stack
//   words      alert-notice.js alertMessage, the one message every surface reads (T-4239): a verified idea is its evidence (name,
//              direction, rule; entry, stop in force, targets; signal and alert time; our record), any other alert its words and
//              contract with no status filler, no price and no P&L of the owner's own trades
//   rules      one notice per alert id; a protective alert (alert-voice REPEATING_TRADE_EVENTS) repeats as the voice does and no other
//              kind ever; target hits and entries found are information: none unless the owner switches them on (INFO_PREF_KEY); a
//              takeable idea only inside the session window (the server's notice.live: core/shared/session.py); at most
//              LAYOUT.alerts.notifyPerMinute a minute (every critical one always)
//   record     POST /api/ideas/alerts/delivery (owner only): shown, clicked, or why not shown; Seen is the alert's own ack
// A viewer's or tester's tab never asks (readOnly). Places, modifies or cancels no order.
import {ideasBaseUrl} from '@/lib/backend-transport';
import {ALERT_FOCUS_EVENT, DESK_PATH, alertsHref, tradeLinkOf} from './alert-count';
import fx from './fx';
import {soundsToPlay} from './model';
import {REPEAT_MAX, REPEAT_MS, repeatsWhileOpen, repeatsInMarket, soundsInMarket, spokenContract, spokenLine} from './alert-voice';
import {alertMessage} from './alert-notice';
import {LAYOUT} from '@/lib/ui-layout.js';

export const PREF_KEY = 'mm-chrome-notify';
export const NOTIFIED_KEY = 'mm-chrome-notified';
export const INFO_PREF_KEY = 'mm-chrome-notify-info';   // 'on' = target hits and entries found get a notice too (off by default)
/** Information, never a notice unless the owner switches it on: a target hit or near, a stop moved, an entry found. */
const INFORMATIONAL_EVENTS = new Set(['TARGET_HIT', 'TARGET_APPROACHING', 'TRAIL_PROFIT', 'ENTRY_DETECTED']);
export const isInformational = (e) => INFORMATIONAL_EVENTS.has(e?.event);
export const DELIVERY_PATH = '/api/ideas/alerts/delivery';
export const NEEDS_TAB = 'This needs Chrome running with a MarketMind tab open, visible or in the background. With every tab closed nothing arrives.';
const MAX_PENDING = 200;
const OPS_EVENTS = new Set(['SERVICE_DOWN', 'CAPTURE_LOSS', 'BACKUP_DRIVE_MISSING', 'WATCH_LOST', 'MONITORING_FAILED', 'QUOTE_STALE']);
const WORDS = {STOP_HIT: 'Stop hit', STOP_APPROACHING: 'Stop approaching', EARLY_EXIT_WARNING: 'Early exit warning',
  TARGET_HIT: 'Target reached', TARGET_APPROACHING: 'Target approaching', TRAIL_PROFIT: 'Stop moved', QUOTE_STALE: 'Price not updating',
  PLAN_EXIT_REACHED: 'Plan exit reached', PLAN_EXIT_NEAR: 'Plan exit near', PLAN_EXIT_OVERDUE: 'Still holding after plan end',
  TIME_EXIT: 'Time exit', EXPIRY_EXIT: 'Expiry exit', WATCH_LOST: 'Not being watched', MONITORING_FAILED: 'Not being watched',
  APPROACHING: 'Approaching its level', NEW_IDEA: 'New idea', ENTRY_REACHED: 'Entry reached', READY_VERIFIED: 'Ready, verified',
  ENTRY_AGAINST_EVIDENCE: 'Bought against the evidence', SERVICE_DOWN: 'A service is down',
  CAPTURE_LOSS: 'Live data lost', BACKUP_DRIVE_MISSING: 'Backup drive not attached'};
// a name or contract, never a sentence: an alert with no name falls back to its title, which may carry a price
const SYMBOL_SHAPE = /^[A-Z0-9][A-Z0-9 &._-]{0,39}$/;

/** {title, body} of one effect: T-3832: the title is the spoken line's words (alert-voice spokenLine: "Stop hit. NIFTY
 *  25200 call", no price), with the kind and symbol as before when the alert names no contract; a plain status body; a
 *  group's words are the alert box's own (fx.groupWords). `held` = your open positions' symbols. Pure. */
export function notificationText(e, held = []) {
  if (e.flow === 'group') return {title: fx.groupWords(e.members || []), body: 'Each has its own row in the alert list.'};
  if (e.flow === 'summary') return {title: `+${e.members.length} more alert${e.members.length === 1 ? '' : 's'}`, body: 'Each is in the alert list.'};
  const msg = alertMessage(e, held);
  if (msg.title && msg.lines.length) return {title: msg.title, body: msg.body};   // T-4239: a verified idea is its evidence
  const symbol = String(e.symbol || '').trim();
  const words = WORDS[e.event] || 'Alert';
  // T-4239: no status filler ("Needs you now.", "Look at it soon.", "Every check passed."): the title is the event; the only
  // things worth a line under it are that an idea is not verified yet and the paper priority list's label
  const status = e.everyEvent && !e.verified ? 'Not verified yet.' : '';
  const body = [e.priority?.label ? `${e.priority.label}.` : '', status].filter(Boolean).join(' ');
  // T-3885 (owner's paste 17 Nov: 'PERSISTENT26NOV6100CE' in a notice): a contract is named as the cards name it
  // ("Stop hit · NIFTY NOV 25200 CE"), never by its raw trading code; other alerts keep the spoken line's words
  if (msg.title) return {title: msg.title, body};
  const said = spokenContract(e, held) || ['SERVICE_DOWN', 'CAPTURE_LOSS', 'KITE_LOGIN'].includes(e.event) ? spokenLine(e, held).replace(/\.$/, '') : '';
  return {title: said || (SYMBOL_SHAPE.test(symbol) ? `${words} - ${symbol}` : words), body};
}

/** Every alert id a notice stands for (a group or summary notice: its members; a folded repeat: all its repeats). */
export const memberIds = (e) => (Array.isArray(e.members) && e.members.length ? e.members.map((m) => m.id) : [e.id]);

/** What this evaluation does in Chrome. What rings is the sound step's own answer (model soundsToPlay over alerts-fx plan and
 *  applyFlow): one per ringing alert or idea, one per group notice, never a second rule. {show: effects, quiet: [{id, reason}]}:
 *  `quiet` = new alerts not shown, with the reason for the record. Owner 10 Nov 2026 ("make sure the window is not flooded
 *  with alerts"): an alert already notified today (`done`) never pops again; an information alert never pops; repeats of one
 *  alert kind on one contract are ONE notice; at most LAYOUT.alerts.notifyMax notices per read (every critical one always),
 *  the rest share one "+N more alerts" notice. Owner 19 Nov 2026 (market state, ./alert-session.js): an alert in `outside` (the
 *  market is closed: the panel lists it, nothing pops up or rings) is not shown and is recorded; one in `hold` (the market state is
 *  not known yet) is neither shown nor marked, so it is judged again when the schedule arrives. Pure. */
export function chromePlan(effects, now, freshMs, {done = new Set(), max = LAYOUT.alerts.notifyMax, informational = false, outside = new Set(), hold = new Set()} = {}) {
  const due = [], quiet = [];
  for (const e of soundsToPlay(effects)) {
    if (done.has(e.id) && memberIds(e).every((id) => done.has(id))) continue;
    if (hold.has(e.id)) continue;
    const at = e.firedAt ?? e.at;
    if (outside.has(e.id)) quiet.push({id: e.id, reason: 'market closed: listed in the panel only'});
    else if (e.severity === 'info' || (isInformational(e) && !informational)) quiet.push({id: e.id, reason: 'information never pops up'});
    // T-4239: a takeable idea notifies only inside the session window (the server's own answer, core/shared/session.py) AND, with
    // the market state above, only while the market is open; an alert that protects money (alert-voice REPEATING_TRADE_EVENTS)
    // never waits for the server's flag, but it too only while the market is open (outside / hold above)
    else if (e.everyEvent && e.notice && e.notice.live === false && !repeatsWhileOpen(e)) quiet.push({id: e.id, reason: 'outside the session window'});
    else if (Number.isFinite(at) && now - at > freshMs) quiet.push({id: e.id, reason: 'too old when a tab read it'});
    else due.push(e);
  }
  for (const e of effects || []) {
    if (e.isNew && !done.has(e.id) && e.why?.some(w => /^flood/.test(w))) quiet.push({id: e.id, reason: 'many alerts at once: critical only'});
  }
  const folded = [], byKey = new Map();
  for (const e of due) {
    const contract = String(e.tradingsymbol || e.symbol || '').trim();
    const key = e.flow === 'group' || !contract ? null : `${e.event}|${contract}`;
    const head = key ? byKey.get(key) : null;
    if (head) { head.members.push({id: e.id}); continue; }
    const row = key ? {...e, members: [{id: e.id}]} : e;
    if (key) byKey.set(key, row);
    folded.push(row);
  }
  // owner 12 Nov 2026: a setup on the paper priority list always gets its own notice, like a critical alert
  const must = (e) => e.severity === 'critical' || Boolean(e.priority);
  const crit = folded.filter(must), rest = folded.filter((e) => !must(e));
  if (crit.length + rest.length <= max) return {show: [...crit, ...rest], quiet};
  const room = Math.max(0, max - 1 - crit.length);
  const members = rest.slice(room).flatMap((e) => memberIds(e).map((id) => ({id})));
  const summary = {id: `more:${members[0].id}`, event: 'MORE_ALERTS', severity: 'warn', flow: 'summary', symbol: '', members};
  return {show: [...crit, ...rest.slice(0, room), summary], quiet};
}

/** Where a click goes: the alerted trade, the service list, or the Desk card. Pure. */
export function clickTarget(e, focus = e.id) {
  if (e.flow === 'group' || e.flow === 'summary') return DESK_PATH;
  if (OPS_EVENTS.has(e.event)) return '/system';
  return tradeLinkOf(e) || alertsHref(focus);
}

/** The Desk finds an idea by its card's event id, the alert box's rule (alert-box.js focus); any other alert by its id. Pure. */
export function deskFocus(e, monitor) {
  if (!e.everyEvent || !e.ideaId) return e.id;
  const card = (Array.isArray(monitor?.queue?.items) ? monitor.queue.items : []).find((i) => String(i?.payload?.idea_id ?? '') === String(e.ideaId));
  return String(card?.event_id || e.id);
}

const store = () => { try { return window.localStorage; } catch { return null; } };   // private window: no remembered choice

/** A touch phone: Chrome there has no page notifications at all (new Notification throws); never offered. */
const isTouch = () => { try { return window.matchMedia('(pointer: coarse)').matches; } catch { return false; } };

/** on | off | blocked | unsupported, for this browser. */
export function chromeState() {
  if (typeof window === 'undefined' || typeof Notification === 'undefined' || isTouch()) return 'unsupported';
  if (Notification.permission === 'denied') return 'blocked';
  return Notification.permission === 'granted' && store()?.getItem(PREF_KEY) === 'on' ? 'on' : 'off';
}
const listeners = new Set();
const changed = () => listeners.forEach((l) => l());
export function onChromeState(l) {
  listeners.add(l);
  window.addEventListener('storage', l);
  let perm = null;
  try { navigator.permissions?.query({name: 'notifications'}).then((p) => { perm = p; p.onchange = l; }, () => {}); } catch { perm = null; }
  return () => { listeners.delete(l); window.removeEventListener('storage', l); if (perm) perm.onchange = null; };
}

/** The press on System: Chrome asks only from a press. */
export async function enableChrome() {
  if (chromeState() === 'unsupported') return 'unsupported';
  if (Notification.permission !== 'granted') await Notification.requestPermission();
  if (Notification.permission === 'granted') store()?.setItem(PREF_KEY, 'on');
  changed();
  return chromeState();
}
export function disableChrome() { store()?.setItem(PREF_KEY, 'off'); changed(); }
/** T-4239: whether target hits and entries found also get a notice in this browser (off until the owner turns it on). */
export const informationOn = () => store()?.getItem(INFO_PREF_KEY) === 'on';
export function setInformation(on) { store()?.setItem(INFO_PREF_KEY, on ? 'on' : 'off'); changed(); }
export function sendChromeTest() {
  if (chromeState() !== 'on') return false;
  new Notification('MarketMind test', {body: 'Chrome notifications work in this browser.', icon: '/icon-192.png', tag: 'mm-test'});
  return true;
}

const pending = [];
let warned = false;
/** Sends the queued records; a failed send keeps them for the next alert read (bounded), and says so once. */
export async function flushDelivery(post = fetch) {
  if (!pending.length) return;
  const records = pending.splice(0, 50);
  try {
    const res = await post(`${ideasBaseUrl()}${DELIVERY_PATH}`, {method: 'POST', headers: {'content-type': 'application/json'}, body: JSON.stringify({records})});
    if (res && !res.ok && res.status < 500) return;   // a refusal will not change on a retry
    if (!res || !res.ok) throw new Error(`HTTP ${res?.status}`);
    warned = false;
  } catch (err) {
    if (!warned) { warned = true; console.warn('chrome notification record not saved; kept for the next read', err); }
    pending.unshift(...records);
    pending.length = Math.min(pending.length, MAX_PENDING);
  }
}
const record = (key, action, reason = '') => { pending.push({key, action, reason}); if (pending.length > MAX_PENDING) pending.shift(); };

const live = new Map();   // a Notification with no reference can be collected before its click
function openAlert(e, focus, win = window) {
  win.focus();
  const target = clickTarget(e, focus);
  if (win.location.pathname === DESK_PATH && target === alertsHref(focus)) win.dispatchEvent(new CustomEvent(ALERT_FOCUS_EVENT, {detail: {id: focus}}));
  else win.location.assign(target);
}

function readNotified(day) {
  try { const v = JSON.parse(store()?.getItem(NOTIFIED_KEY) || '{}'); return new Set(v.day === day ? v.ids : []); } catch { return new Set(); }
}
function writeNotified(day, ids) {
  try { store()?.setItem(NOTIFIED_KEY, JSON.stringify({day, ids: [...ids]})); } catch { /* private window: this tab's reads only repeat its tag */ }
}

const repeats = new Map();   // T-4239: a protective alert's repeats, id -> {plays, next}, in this tab's memory (the voice's rule: REPEAT_MS, REPEAT_MAX)
const sentAt = [];           // when this tab showed its notices, for the per-minute cap

/** How many more notices this minute allows (LAYOUT.alerts.notifyPerMinute). Pure on `times`. */
export function minuteRoom(times, now, cap = LAYOUT.alerts.notifyPerMinute) {
  return Math.max(0, cap - times.filter((at) => now - at < 60000).length);
}

/** Which protective alerts say themselves again now: still listed, not acknowledged, under REPEAT_MAX plays, REPEAT_MS after
 *  the last notice. An alert that is no longer in `effects`, is acknowledged or has had its plays leaves `repeats`. Owner 19 Nov 2026
 *  (market state, ./alert-session.js): a trade alert repeats only while the market is open (paused otherwise, dropped with its day);
 *  a system alert at any hour; no `market` = not open. Pure on `repeats`. */
export function dueRepeats(map, effects, now, isAcked = () => false, market = 'unknown') {
  const due = [], day = fx.istDayOf(now);
  for (const [id, r] of [...map]) {
    const e = (effects || []).find((x) => x.id === id);
    if (!e || (e.why || []).includes('acknowledged') || isAcked(id) || r.plays >= REPEAT_MAX || (!repeatsInMarket(e, 'closed') && r.day && r.day !== day)) { map.delete(id); continue; }
    if (now >= r.next && repeatsInMarket(e, market)) due.push(e);
  }
  return due;
}

function popup(e, monitor, repeat = false) {
  const members = memberIds(e);
  const {title, body} = notificationText(e, (monitor?.active || []).map((r) => r?.tradingsymbol)), focus = deskFocus(e, monitor);
  const n = new Notification(title, {body, tag: e.id, icon: '/icon-192.png', requireInteraction: e.severity === 'critical', ...(repeat ? {renotify: true} : {})});
  live.set(e.id, n);
  n.onclose = () => live.delete(e.id);
  n.onclick = () => { members.forEach((id) => record(id, 'NOTIFY_CLICKED')); flushDelivery(); n.close(); openAlert(e, focus); };   // the idea's card in Ideas
  return members;
}

/** The hook's one call, in the alert read (useGlobalAlerts ingest). `plays` = this tab owns sound; `readOnly` must be false.
 *  `isAcked(id)` = the owner has seen it (a protective alert stops repeating). `market` = 'open' | 'closed' | 'unknown'
 *  (./alert-session.js marketState; owner 19 Nov 2026): only system health notifies while the market is closed; while the state is
 *  not known a protective trade alert (stop, plan exit ...) notifies once and never repeats (a silent stop is worse than one needless
 *  notice), and the rest wait unmarked until the state is known (judged again on the next read). */
export function offerToChrome(effects, {plays, readOnly, monitor = null, now = Date.now(), isAcked = () => false, market = 'unknown'}) {
  if (!plays || readOnly !== false) return;
  const state = chromeState();
  if (state === 'unsupported') return;
  const day = fx.istDayOf(now), done = readNotified(day);
  const informational = informationOn();
  const idsOf = (m) => new Set(market === m ? (effects || []).filter((e) => !soundsInMarket(e, market)).map((e) => e.id) : []);
  const {show: fresh, quiet} = chromePlan(effects, now, fx.CONFIG.fresh_seconds * 1000, {done, informational, outside: idsOf('closed'), hold: idsOf('unknown')});
  for (const q of quiet) if (!done.has(q.id)) { done.add(q.id); record(q.id, 'NOTIFY_NOT_SHOWN', q.reason); }
  let room = minuteRoom(sentAt, now);
  let wrote = false;
  for (const e of fresh) {
    const members = memberIds(e);
    // T-4239: past the per-minute cap only a critical alert still shows; the rest wait for the next read (not marked done)
    if (e.severity !== 'critical' && !e.priority && room <= 0) continue;
    wrote = true;
    done.add(e.id); members.forEach((id) => done.add(id));
    if (state !== 'on') { members.forEach((id) => record(id, 'NOTIFY_NOT_SHOWN', state === 'blocked' ? 'blocked by Chrome' : 'Chrome notifications off')); continue; }
    try {
      popup(e, monitor);
      sentAt.push(now); room -= 1;
      if (repeatsWhileOpen(e) && e.flow !== 'group' && e.flow !== 'summary') repeats.set(e.id, {plays: 0, next: now + REPEAT_MS, day});
      members.forEach((id) => record(id, 'NOTIFY_SHOWN', members.length > 1 || e.flow === 'group' || e.flow === 'summary' ? 'grouped' : ''));
    } catch (err) {
      console.warn('Chrome refused a notification', err);
      members.forEach((id) => record(id, 'NOTIFY_NOT_SHOWN', 'Chrome refused it'));
    }
  }
  if (state === 'on') {
    for (const e of dueRepeats(repeats, effects, now, isAcked, market)) {   // protective alerts only (repeats holds no other kind)
      if (room <= 0 && e.severity !== 'critical') continue;
      try { popup(e, monitor, true); sentAt.push(now); room -= 1; const r = repeats.get(e.id); r.plays += 1; r.next = now + REPEAT_MS; } catch { repeats.delete(e.id); }
    }
  }
  while (sentAt.length && now - sentAt[0] >= 60000) sentAt.shift();
  if (wrote) writeNotified(day, done);
  else if (quiet.length) writeNotified(day, done);
  flushDelivery();
}
