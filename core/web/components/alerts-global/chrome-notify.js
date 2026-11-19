'use client';
// T-3102 (owner 6 Nov 2026: "web view is the current target on chrome"): a Chrome system notification for an alert, on the
// desktop, while Chrome runs with an app tab open (visible or in the background). new Notification only: no service worker
// (T-480 UD-6 stands), no server sender, nothing reaches a closed browser or a phone.
//   which      what rings (T-3092: model soundsToPlay over alerts-fx plan and applyFlow, the list drainRings' queue is made
//              from): one per ringing alert or idea, one for a window's group notice, whose members are recorded as shown
//              in that group. It does not wait for drainRings' audio unlock: a background tab nobody clicked has no audio
//   one        only the tab that owns sound asks (coordinator.js), and the browser-wide day set stops a second one after
//              the owner tab changes; the alert id as tag lets Chrome replace rather than stack
//   words      kind, symbol and a plain status (notificationText): nothing from the alert's title, no price, no P&L
//   record     POST /api/ideas/alerts/delivery (owner only): shown, clicked, or why not shown; Seen is the alert's own ack
// A viewer's or tester's tab never asks (readOnly). Places, modifies or cancels no order.
import {ideasBaseUrl} from '@/lib/backend-transport';
import {ALERT_FOCUS_EVENT, DESK_PATH, alertsHref, tradeLinkOf} from './alert-count';
import fx from './fx';
import {soundsToPlay} from './model';
import {eventWords, raisedAtOf, raisedInSession, spokenContract, spokenLine} from './alert-voice';
import {effectContractName} from './surfaces';
import {LAYOUT} from '@/lib/ui-layout.js';

export const PREF_KEY = 'mm-chrome-notify';
export const NOTIFIED_KEY = 'mm-chrome-notified';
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
  const symbol = String(e.symbol || '').trim();
  const words = WORDS[e.event] || 'Alert';
  const status = e.verified ? 'Every check passed.' : e.everyEvent ? 'Not verified yet. Check it in Ideas.'
    : e.severity === 'critical' ? 'Needs you now.' : 'Look at it soon.';
  const body = e.priority?.label ? `${e.priority.label}. ${status}` : status;   // owner 12 Nov 2026: the paper priority list
  // T-3885 (owner's paste 17 Nov: 'PERSISTENT26NOV6100CE' in a notice): a contract is named as the cards name it
  // ("Stop hit · NIFTY NOV 25200 CE"), never by its raw trading code; other alerts keep the spoken line's words
  const name = effectContractName(e);
  if (name) return {title: `${eventWords(e)} · ${name}`, body};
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
 *  the rest share one "+N more alerts" notice. Owner 19 Nov 2026: an alert in `outside` (raised outside the market session: the
 *  banner shows it, nothing pops up or rings) is not shown. Pure. */
export function chromePlan(effects, now, freshMs, {done = new Set(), max = LAYOUT.alerts.notifyMax, outside = new Set()} = {}) {
  const due = [], quiet = [];
  for (const e of soundsToPlay(effects)) {
    if (done.has(e.id) && memberIds(e).every((id) => done.has(id))) continue;
    const at = e.firedAt ?? e.at;
    if (outside.has(e.id)) quiet.push({id: e.id, reason: 'raised outside the market session'});
    else if (e.severity === 'info') quiet.push({id: e.id, reason: 'information never pops up'});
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

/** The hook's one call, in the alert read (useGlobalAlerts ingest). `plays` = this tab owns sound; `readOnly` must be false. */
export function offerToChrome(effects, {plays, readOnly, monitor = null, now = Date.now(), session = null, received = null}) {
  if (!plays || readOnly !== false) return;
  const state = chromeState();
  if (state === 'unsupported') return;
  const day = fx.istDayOf(now), done = readNotified(day);
  // false only when the shell said the alert was raised outside the session; an unread market state never silences a notice
  const outside = new Set((effects || []).filter((e) => raisedInSession(e, session, raisedAtOf(e, received?.get?.(e.id), now)) === false).map((e) => e.id));
  const {show: fresh, quiet} = chromePlan(effects, now, fx.CONFIG.fresh_seconds * 1000, {done, outside});
  for (const q of quiet) if (!done.has(q.id)) { done.add(q.id); record(q.id, 'NOTIFY_NOT_SHOWN', q.reason); }
  for (const e of fresh) {
    const members = memberIds(e);
    done.add(e.id); members.forEach((id) => done.add(id));
    if (state !== 'on') { members.forEach((id) => record(id, 'NOTIFY_NOT_SHOWN', state === 'blocked' ? 'blocked by Chrome' : 'Chrome notifications off')); continue; }
    try {
      const {title, body} = notificationText(e, (monitor?.active || []).map((r) => r?.tradingsymbol)), focus = deskFocus(e, monitor);
      const n = new Notification(title, {body, tag: e.id, icon: '/icon-192.png', requireInteraction: e.severity === 'critical'});
      live.set(e.id, n);
      n.onclose = () => live.delete(e.id);
      n.onclick = () => { members.forEach((id) => record(id, 'NOTIFY_CLICKED')); flushDelivery(); n.close(); openAlert(e, focus); };
      members.forEach((id) => record(id, 'NOTIFY_SHOWN', members.length > 1 || e.flow === 'group' || e.flow === 'summary' ? 'grouped' : ''));
    } catch (err) {
      console.warn('Chrome refused a notification', err);
      members.forEach((id) => record(id, 'NOTIFY_NOT_SHOWN', 'Chrome refused it'));
    }
  }
  if (fresh.length || quiet.length) writeNotified(day, done);
  flushDelivery();
}
