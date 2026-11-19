// T-3832 (owner 17 Nov 2026: "we should not sound generic, it is becoming difficult to understand what alert sound is
// coming"): how an alert SOUNDS, never which alert is raised or when. Each alert that reaches the speaker (the act-now
// rule, lib/alert-view.js actNowEffect through model.shellSounds; see SPEAKER_FAMILIES_BEYOND_ACT_NOW below) plays its
// family's own short tone and then a few spoken words by the browser's own voice (speechSynthesis: offline, free):
// what happened and on which contract, as a trader says it ("Stop hit. NIFTY 25200 call."). Never a price, never advice.
//   family   who                                                         tone (rhythm + contour, never pitch alone)
//   trade    your open trades needing action: stop, exit time, target,    three quick FALLING notes, played twice
//            positions not watched
//   idea     a new idea ready to take (Ready, verified)                   two RISING notes
//   watch    watch-level changes: near a level, a new unverified idea     ONE soft note
//   system   system health: a service down, live data lost, Kite login    a LOW DOUBLE PULSE, same pitch
//            (owner 17 Nov 2026: a service down or lost live data sounds too, in session and off it)
// Several alerts of one family arriving together are said as one line; your trades always first; a trade alert left
// or system alert that PROTECTS MONEY (REPEATING_TRADE_EVENTS, system health) left unacknowledged repeats after REPEAT_MS
// (bounded) and only while the market is open (owner 19 Nov 2026: "plan exit alert is ringing even now", 19:08, market closed
// since 15:30; see the time-aware block below); target hits, other trade news, ideas and watch changes are said ONCE. Settings live in this browser
// (localStorage VOICE_PREFS_KEY; the one on / off stays mia-fx-prefs). Pure helpers first, the small browser player last.
// Decision support only: nothing here acknowledges, orders or hides an alert.
import {parseTradingsymbol, formatStrike} from '@/lib/personal-trades';
import {indexEntry, indexShortName} from '@/lib/indices';
import {soundsToPlay, shellSounds} from './model';
import fx from './fx';

export const FAMILY_ORDER = Object.freeze(['trade', 'system', 'idea', 'watch']);
export const FAMILY_NAMES = Object.freeze({trade: 'Your trades', idea: 'New ideas ready', watch: 'Watch changes', system: 'System health'});

/** Owner rule: alerts that need you now reach the speaker (model.shellSounds, the 16 Nov act-now rule); a family listed
 *  here ALSO sounds for its alerts that are not act now. Owner 17 Nov 2026: "service down and capture loss should also
 *  sound" -> 'system'. THE one line to change when the owner turns another family (watch) on. */
export const SPEAKER_FAMILIES_BEYOND_ACT_NOW = Object.freeze(['system']);
// the families whose alerts are act now (lib/alert-view.js actNowEffect: a verified idea, your money): they always reach the speaker
const ACT_NOW_FAMILIES = Object.freeze(['trade', 'idea']);
/** Whether a family's alerts reach the speaker at all today (the settings card says so for the others). Pure. */
export const familySounds = (family, beyond = SPEAKER_FAMILIES_BEYOND_ACT_NOW) => ACT_NOW_FAMILIES.includes(family) || beyond.includes(family);

// ── family of an alert effect (alerts-fx plan output) ───────────────────────────────────────────────────────────────
const TRADE_EVENTS = new Set(['STOP_HIT', 'TARGET_HIT', 'PLAN_EXIT_REACHED', 'PLAN_EXIT_NEAR', 'PLAN_EXIT_OVERDUE', 'TIME_EXIT', 'EXPIRY_EXIT',
  'EARLY_EXIT_WARNING', 'ENTRY_AGAINST_EVIDENCE', 'WATCH_LOST', 'MONITORING_FAILED', 'QUOTE_STALE']);
// a missing backup drive is not urgent and the owner named only these: it stays in the (silent) watch family
const SYSTEM_EVENTS = new Set(['SERVICE_DOWN', 'CAPTURE_LOSS', 'KITE_LOGIN']);
/** 'trade' | 'idea' | 'watch' | 'system'. Pure. */
export function familyOf(e) {
  if (!e) return 'watch';
  if (SYSTEM_EVENTS.has(e.event)) return 'system';
  if (e.flow === 'group') return (Array.isArray(e.members) ? e.members : []).some((m) => m && m.verified === true) ? 'idea' : 'watch';
  if (e.everyEvent) return e.verified === true && !e.lapsed ? 'idea' : 'watch';
  if (TRADE_EVENTS.has(e.event) || e.severity === 'critical') return 'trade';
  return 'watch';
}

/** What reaches the speaker: the act-now rule (model.shellSounds) plus any family the owner turned on above. Pure. */
export function speakerEffects(effects, beyond = SPEAKER_FAMILIES_BEYOND_ACT_NOW) {
  const act = shellSounds(effects), ids = new Set(act.map((e) => e.id));
  return [...act, ...soundsToPlay(effects).filter((e) => !ids.has(e.id) && beyond.includes(familyOf(e)))];
}

// ── spoken words ─────────────────────────────────────────────────────────────────────────────────────────────────────
const WORD_NUMBERS = ['zero', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten'];
const numberWord = (n) => (Number.isInteger(n) && n >= 0 && n <= 10 ? WORD_NUMBERS[n] : String(n));
const capital = (s) => (s ? s[0].toUpperCase() + s.slice(1) : s);
const EVENT_WORDS = {
  STOP_HIT: 'Stop hit', STOP_APPROACHING: 'Stop near', EARLY_EXIT_WARNING: 'Early exit warning', TARGET_APPROACHING: 'Target near',
  TRAIL_PROFIT: 'Stop moved', QUOTE_STALE: 'Price not updating', PLAN_EXIT_REACHED: 'Exit time reached', PLAN_EXIT_NEAR: 'Exit time near',
  PLAN_EXIT_OVERDUE: 'Past exit time', TIME_EXIT: 'Time exit reached', EXPIRY_EXIT: 'Expiry exit reached',
  WATCH_LOST: 'Positions not watched', MONITORING_FAILED: 'Trades not watched', APPROACHING: 'Near its level', NEW_IDEA: 'New idea',
  ENTRY_REACHED: 'Entry reached', READY_VERIFIED: 'New idea ready', ENTRY_AGAINST_EVIDENCE: 'Bought against the evidence',
  SERVICE_DOWN: 'Service down', CAPTURE_LOSS: 'Live data gap', BACKUP_DRIVE_MISSING: 'Backup drive missing',
  KITE_LOGIN: 'Kite login needed', HARD_TO_EXIT: 'Hard to exit', STOP_PRICE_DOUBT: 'Stop price in doubt', PULLBACK_READ: 'Pullback read',
};
/** The event in two to four words. Pure. */
export function eventWords(e) {
  if (!e) return 'Alert';
  if (e.event === 'TARGET_HIT') return Number.isInteger(e.level) && e.level > 0 ? `Target ${numberWord(e.level)} reached` : 'Target reached';
  if (e.event === 'STOP_HIT' && e.type === 'TRAILING_STOP_HIT') return 'Trailing stop hit';
  if (e.everyEvent && e.lapsed) return 'Idea no longer ready';
  return EVENT_WORDS[e.event] || 'Alert';
}

const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
const KIND_WORDS = {CE: 'call', PE: 'put', FUT: 'future'};
const BARE_SYMBOL = /^[A-Z0-9][A-Z0-9&-]{0,19}$/;
// a display name the alert may carry instead of a Kite symbol: "NIFTY NOV 25350 CE", "NIFTY 17th w NOV 25000 CE", "BANKNIFTY JAN FUT"
const DISPLAY_OPTION = /^([A-Z0-9&-]+)\s.*?(\d+(?:\.\d+)?)\s(CE|PE)$/;
const DISPLAY_FUTURE = /^([A-Z0-9&-]+)\s.*\bFUT$/;
/** {underlying, strike, kind, month, day} of an alert's contract, or null. Pure. */
export function contractParts(e) {
  const ts = String(e?.tradingsymbol || '').trim().toUpperCase();
  const sym = String(e?.symbol || '').trim().toUpperCase();
  // T-3885: an alert that carries its Kite code only as `symbol` ("PERSISTENT26NOV6100CE") is said by its parts too
  const p = (ts ? parseTradingsymbol(ts) : null) || (sym ? parseTradingsymbol(sym) : null);
  if (p) return {underlying: p.underlying, strike: p.strike, kind: p.option_type, month: p.month, day: p.day};
  for (const text of [sym, ts]) {
    let m = DISPLAY_OPTION.exec(text);
    if (m) return {underlying: m[1], strike: Number(m[2]), kind: m[3], month: null, day: null};
    m = DISPLAY_FUTURE.exec(text);
    if (m) return {underlying: m[1], strike: null, kind: 'FUT', month: null, day: null};
  }
  const bare = [ts, sym].find((s) => BARE_SYMBOL.test(s));
  return bare ? {underlying: bare, strike: null, kind: null, month: null, day: null} : null;
}
/** An index said by its plain name (no figure that is not the strike: "NIFTY", not "NIFTY 50"); a stock by its symbol. Pure. */
export function underlyingWords(name) {
  const e = indexEntry(name);
  if (!e) return String(name || '');
  return /\d/.test(e.label) ? indexShortName(name) : e.label;
}
/** A down service by its plain name: its label, else its compose name with spaces ("market-data" -> "market data"). Pure. */
export function serviceWords(service) {
  const name = String(service?.label || service?.service || '').trim();
  return /^[A-Za-z][A-Za-z0-9 _-]{0,30}$/.test(name) ? name.replace(/[-_]+/g, ' ') : '';
}
const sameButExpiry = (a, b) => a && b && a.underlying === b.underlying && a.kind === b.kind && a.strike === b.strike
  && (a.month !== b.month || a.day !== b.day);
/** The contract as a trader says it: "Midcap NIFTY 14375 call". The expiry is said only when you hold two contracts
 *  that differ only by expiry (`held` = your open positions' Kite symbols). '' when the alert names none. Pure. */
export function spokenContract(e, held = []) {
  if (e?.event === 'SERVICE_DOWN') return serviceWords(e.service);
  if (e?.service || e?.capture || e?.drive || e?.feed || ['CAPTURE_LOSS', 'BACKUP_DRIVE_MISSING', 'NEWS_SOURCE_SILENT', 'KITE_LOGIN'].includes(e?.event)) return '';
  const c = contractParts(e);
  if (!c) return '';
  const parts = [underlyingWords(c.underlying)];
  const twins = (held || []).map((ts) => parseTradingsymbol(String(ts || '')))
    .filter(Boolean).map((p) => ({underlying: p.underlying, strike: p.strike, kind: p.option_type, month: p.month, day: p.day}));
  if (c.month && twins.some((t) => sameButExpiry(c, t))) parts.push(c.day ? `${c.day} ${MONTHS[c.month - 1]}` : MONTHS[c.month - 1]);
  if (Number.isFinite(c.strike)) parts.push(formatStrike(c.strike));
  if (KIND_WORDS[c.kind]) parts.push(KIND_WORDS[c.kind]);
  return parts.filter(Boolean).join(' ');
}
/** One alert's spoken line: "Stop hit. NIFTY 25200 call." Pure. */
export function spokenLine(e, held = []) {
  const contract = e?.flow === 'group' ? '' : spokenContract(e, held);
  return contract ? `${eventWords(e)}. ${contract}.` : `${eventWords(e)}.`;
}
const countOf = (effs) => effs.reduce((n, e) => n + (e.flow === 'group' && Array.isArray(e.members) ? e.members.length : 1), 0);
const GROUP_WORDS = {trade: 'alerts on your trades', idea: 'new ideas ready', watch: 'watch alerts', system: 'system alerts'};
/** Several alerts of one family said as one: "Four new ideas ready. First: Midcap NIFTY 14375 call." Pure. */
export function groupLine(family, effs, held = []) {
  const list = (effs || []).filter(Boolean);
  if (!list.length) return '';
  const n = countOf(list);
  const first = list.find((e) => e.flow !== 'group') || null;
  if (n === 1 && first) return spokenLine(first, held);
  const head = `${capital(numberWord(n))} ${GROUP_WORDS[family] || 'alerts'}.`;
  if (!first) return head;
  const what = family === 'idea' ? spokenContract(first, held) : spokenLine(first, held).replace(/\.$/, '');
  return what ? `${head} First: ${what}.` : head;
}
/** The order inside one family: critical first, then Ready, then rank, then time. Pure. */
const orderKey = (e) => [e.severity === 'critical' ? 0 : 1, e.verified ? 0 : 1, -(e.rank ?? -1), e.firedAt ?? e.at ?? 0];
function byOrder(a, b) {
  const x = orderKey(a), y = orderKey(b);
  for (let i = 0; i < x.length; i += 1) if (x[i] !== y[i]) return x[i] - y[i];
  return String(a.id).localeCompare(String(b.id));
}

// ── tones: one per family, WebAudio, no files. [Hz, start s, length s]; each under 700 ms, soft attack, gentle level ──
// Keep them apart by RHYTHM and CONTOUR when editing (people confuse pitches): trade = 3 quick falling notes twice;
// idea = 2 rising notes; watch = 1 long soft note; system = 2 low pulses at the same pitch.
export const FAMILY_TONES = Object.freeze({
  trade: {wave: 'triangle', level: 0.9, notes: [[988, 0, 0.07], [784, 0.09, 0.07], [622, 0.18, 0.09], [988, 0.34, 0.07], [784, 0.43, 0.07], [622, 0.52, 0.12]]},
  idea: {wave: 'sine', level: 0.8, notes: [[660, 0, 0.14], [990, 0.18, 0.26]]},
  watch: {wave: 'sine', level: 0.45, notes: [[740, 0, 0.35]]},
  system: {wave: 'triangle', level: 0.8, notes: [[330, 0, 0.12], [330, 0.2, 0.12]]},
});
/** Seconds one family tone lasts. Pure. */
export const toneSeconds = (family) => Math.max(0, ...(FAMILY_TONES[family]?.notes || []).map(([, at, dur]) => at + dur));

// ── settings (this browser) ─────────────────────────────────────────────────────────────────────────────────────────
export const VOICE_PREFS_KEY = 'mm-alert-voice';
export const DEFAULT_VOICE_PREFS = Object.freeze({voice: true, tones: true, volume: 0.8, voiceName: '',
  families: Object.freeze({trade: {tone: true, voice: true}, idea: {tone: true, voice: true}, watch: {tone: true, voice: false}, system: {tone: true, voice: true}})});
const bool = (v, d) => (typeof v === 'boolean' ? v : d);
/** The saved settings, every field defaulted (a broken or old value never turns a family off). Pure. */
export function readVoicePrefs(raw) {
  let p = raw;
  if (typeof raw === 'string') { try { p = JSON.parse(raw); } catch { p = null; } }
  if (!p || typeof p !== 'object') p = {};
  const vol = Number(p.volume);
  const families = {};
  for (const f of FAMILY_ORDER) {
    const d = DEFAULT_VOICE_PREFS.families[f], got = p.families && typeof p.families[f] === 'object' ? p.families[f] : {};
    families[f] = {tone: bool(got.tone, d.tone), voice: bool(got.voice, d.voice)};
  }
  return {voice: bool(p.voice, true), tones: bool(p.tones, true), volume: Number.isFinite(vol) ? Math.max(0, Math.min(1, vol)) : DEFAULT_VOICE_PREFS.volume,
    voiceName: typeof p.voiceName === 'string' ? p.voiceName : '', families};
}
export function loadVoicePrefs(storage) {
  try { return readVoicePrefs(storage?.getItem(VOICE_PREFS_KEY) ?? null); } catch { return readVoicePrefs(null); }
}
export function saveVoicePrefs(storage, prefs) {
  try { storage?.setItem(VOICE_PREFS_KEY, JSON.stringify(readVoicePrefs(prefs))); } catch { /* storage blocked: this page keeps the choice */ }
}
/** What one family plays now: {tone, voice}. Pure. */
export const familyOutput = (prefs, family) => ({tone: prefs.tones && prefs.families[family]?.tone === true,
  voice: prefs.voice && prefs.families[family]?.voice === true});
/** The voice to use: the saved name, else an Indian English voice, else any English one, else the browser default (null). Pure. */
export function pickVoice(voices, name = '') {
  const list = Array.isArray(voices) ? voices : [];
  return (name && list.find((v) => v.name === name)) || list.find((v) => /^en[-_]IN$/i.test(v.lang))
    || list.find((v) => /^en\b/i.test(v.lang)) || null;
}

// ── time-aware: when an alert may ring (owner 19 Nov 2026: "plan exit alert is ringing even now", 19:08, market closed since 15:30) ──
// The one session owner is core/shared/session.py; this browser reads its answer as the shell serves it (GET /api/ideas/session/mode,
// published by lib/use-shell-status.js through lib/shell-session.ts): the phase `mode` and today's trading window from its
// `schedule.segments`. No clock rule or time of day is written here. Rules (system health alerts are exempt, owner 17 Nov):
//   - a trade or idea alert repeats only while the market is open now (sessionOpenNow), never on a stale phase kept by a paused tab;
//   - an alert raised outside the session (a server alert after the close, before the open, on a holiday) is never spoken: banner only;
//   - a state the shell cannot say (not read yet, unverified day) fails closed: silent, and the alert waits unhandled for the answer.
const SESSION_MODES_OPEN = Object.freeze(['LIVE', 'CLOSING']);
const IST_OFFSET = '+05:30';
/** {date, open, close} (ms) of the served day's trading window (the earliest open and the latest close of its segments), or null
 *  when the day is not verified and open, or the shell served no schedule. Pure. */
export function sessionWindow(session) {
  const sch = session && typeof session === 'object' ? session.schedule : null;
  if (!sch || sch.state !== 'OPEN' || sch.verified !== true || typeof sch.date !== 'string') return null;
  const spans = Object.values(sch.segments && typeof sch.segments === 'object' ? sch.segments : {})
    .map((seg) => (seg && Array.isArray(seg.continuous) ? seg.continuous : null)).filter((c) => c && c.length === 2)
    .map(([from, to]) => [Date.parse(`${sch.date}T${from}:00${IST_OFFSET}`), Date.parse(`${sch.date}T${to}:00${IST_OFFSET}`)])
    .filter(([from, to]) => Number.isFinite(from) && Number.isFinite(to) && to > from);
  return spans.length ? {date: sch.date, open: Math.min(...spans.map((s) => s[0])), close: Math.max(...spans.map((s) => s[1]))} : null;
}
/** Is the market open at `now`? The served phase is live or closing AND `now` lies inside today's served window (a tab whose
 *  status read is paused keeps the last phase: it must not keep ringing past the close). Anything unknown is closed. Pure. */
export function sessionOpenNow(session, now) {
  const w = sessionWindow(session);
  return Boolean(w) && SESSION_MODES_OPEN.includes(session.mode) && fx.istDayOf(now) === w.date && now >= w.open && now < w.close;
}
/** Was the alert raised inside today's trading window? true | false | null (the shell has not said: unknown). A system health
 *  alert counts as raised in session whenever it came (it always sounds). `at` = when it was raised (ms). Pure. */
export function raisedInSession(e, session, at) {
  if (familyOf(e) === 'system') return true;
  const w = sessionWindow(session);
  if (!w || !Number.isFinite(at)) return null;
  return fx.istDayOf(at) === w.date && at >= w.open && at <= w.close;
}
/** When an alert was raised: its own event time (an idea's fired time), else the time this browser first received it, else `now`. */
export const raisedAtOf = (e, receivedAt, now) => [e?.firedAt, e?.at, receivedAt].find((t) => Number.isFinite(t)) ?? now;
/** Speaker effects split by when they were raised: {ring} may sound, {wait} must wait for the shell's answer (state unknown), the
 *  rest were raised outside the session: banner only. `received` = id -> ms first received. Pure. */
export function splitBySession(effects, session, received, now) {
  const ring = [], wait = [];
  for (const e of effects || []) {
    const raised = raisedInSession(e, session, raisedAtOf(e, received?.get?.(e.id), now));
    if (raised === true) ring.push(e); else if (raised === null) wait.push(e);
  }
  return {ring, wait};
}

// ── the queue (pure) ────────────────────────────────────────────────────────────────────────────────────────────────
export const IDEA_QUEUE_MAX = 30;   // ideas waiting to be said (they are said as one line anyway); your trades are never capped
export const REPEAT_MS = 60_000;    // a trade or system alert left unacknowledged is said again after this (a trade alert: while the market is open)
export const REPEAT_MAX = 5;        // ... at most this many times
/** Bound the idea queue (id -> effect): the oldest beyond `max` are handled without sound (they stay listed). Returns
 *  the dropped ids. Never touches the trade queue. Pure on its input. */
export function boundIdeas(rings, max = IDEA_QUEUE_MAX) {
  const dropped = [];
  const order = [...rings.values()].sort((a, b) => (a.firedAt ?? a.at ?? 0) - (b.firedAt ?? b.at ?? 0));
  while (order.length > max) { const e = order.shift(); rings.delete(e.id); dropped.push(e.id); }
  return dropped;
}
/** One pass of the voice queues. q.pending = id -> {eff, at} (not ideas), q.rings = id -> idea effect. Handled ids go to
 *  `fired`. Gone (acknowledged, muted, handled elsewhere) and stale (older than `freshMs`, except a critical trade alert)
 *  items are handled silently, so an unlock never replays a backlog; a family switched fully off is handled silently.
 *  Then the first family in FAMILY_ORDER with items is said as ONE line: {family, text, effects}. While another line
 *  plays (`playing` = its family) it waits, except that a trade line interrupts any other family. `say(utt, interrupt)`
 *  -> true when started. Returns {changed, said}. Pure. */
export function drainVoice(q, {fired, isAcked, muted, now, freshMs, prefs = readVoicePrefs(null), playing = null, held = [], say}) {
  const before = fired.size;
  const done = (id) => { q.pending.delete(id); q.rings.delete(id); fired.add(id); };
  const items = [...[...q.pending.values()].map((p) => ({eff: p.eff, at: p.at})), ...[...q.rings.values()].map((e) => ({eff: e, at: e.firedAt ?? e.at ?? now}))];
  const by = new Map();
  for (const {eff, at} of items) {
    const fam = familyOf(eff), out = familyOutput(prefs, fam);
    if (muted || fired.has(eff.id) || isAcked(eff.id)) { done(eff.id); continue; }
    if (now - at > freshMs && !(fam === 'trade' && eff.severity === 'critical')) { done(eff.id); continue; }
    if (!out.tone && !out.voice) { done(eff.id); continue; }
    if (!by.has(fam)) by.set(fam, []);
    by.get(fam).push(eff);
  }
  const family = FAMILY_ORDER.find((f) => by.has(f));
  if (!family) return {changed: fired.size !== before, said: null};
  if (playing && !(family === 'trade' && playing !== 'trade')) return {changed: fired.size !== before, said: null};
  const effects = by.get(family).sort(byOrder);
  const utt = {family, text: groupLine(family, effects, held), effects};
  if (!say(utt, Boolean(playing))) return {changed: fired.size !== before, said: null};
  effects.forEach((e) => done(e.id));
  return {changed: true, said: utt};
}
export const REPEAT_FAMILIES = Object.freeze(['trade', 'system']);
/** THE one place that says which alerts repeat while unacknowledged. Owner report 19 Nov 2026 15:15 IST ("same alert
 *  multiple times right now for bank nifty": a target 3 hit on his own future was said five times a minute apart): only
 *  an alert that PROTECTS MONEY repeats: a stop or trailing stop hit, a stop near, an exit that is due now (plan exit
 *  reached or overdue, time or expiry exit), a leg that is hard to exit, positions or prices not being watched. Event
 *  names are the alerts-fx effect events (lib/desk-logic/alerts-fx.js alert_types; a trailing stop hit is STOP_HIT).
 *  A target hit (good news, nothing at risk), a position added, an entry found or reached, levels updated, a personal
 *  trade opened, an early-exit warning, plan exit near and every other informational trade alert are said ONCE.
 *  System health alerts (family 'system') repeat as before. */
export const REPEATING_TRADE_EVENTS = Object.freeze(new Set(['STOP_HIT', 'STOP_APPROACHING', 'PLAN_EXIT_REACHED', 'PLAN_EXIT_OVERDUE',
  'TIME_EXIT', 'EXPIRY_EXIT', 'HARD_TO_EXIT', 'WATCH_LOST', 'MONITORING_FAILED', 'QUOTE_STALE']));
/** Whether this alert is said again while it stays unacknowledged (see REPEATING_TRADE_EVENTS). Pure. */
export function repeatsWhileOpen(e) {
  const family = familyOf(e);
  return family === 'system' || (family === 'trade' && REPEATING_TRADE_EVENTS.has(e.event));
}
/** After a trade or system line is said: each of its alerts that protects money is said again after REPEAT_MS while unacknowledged. Pure on `repeats`. */
export function noteRepeat(repeats, utt, now) {
  if (!utt || !REPEAT_FAMILIES.includes(utt.family) || utt.repeat) return;
  for (const e of utt.effects) if (repeatsWhileOpen(e) && !repeats.has(e.id)) repeats.set(e.id, {eff: e, plays: 0, next: now + REPEAT_MS, day: fx.istDayOf(now)});
}
/** The alerts due to be said again now, one family per line (trade first; each alert at most REPEAT_MAX times);
 *  acknowledged or closed ones are dropped. `isOpen(id)` = still listed and not acknowledged. `session` = the shell's served
 *  market state (GET /session/mode): a trade alert is due only while the market is open (sessionOpenNow; owner 19 Nov 2026), paused
 *  outside it and dropped when its day is over; a system health alert is due at any hour. No `session` = closed. The line or null.
 *  Pure on `repeats`. */
export function dueRepeat(repeats, now, isOpen, held = [], session = null) {
  const due = [], open = sessionOpenNow(session, now), day = fx.istDayOf(now);
  for (const [id, r] of [...repeats]) {
    if (!isOpen(id) || r.plays >= REPEAT_MAX || (familyOf(r.eff) !== 'system' && r.day && r.day !== day)) { repeats.delete(id); continue; }
    if (now >= r.next && (open || familyOf(r.eff) === 'system')) due.push(r);
  }
  const family = REPEAT_FAMILIES.find((f) => due.some((r) => familyOf(r.eff) === f));
  if (!family) return null;
  const mine = due.filter((r) => familyOf(r.eff) === family);
  mine.forEach((r) => { r.plays += 1; r.next = now + REPEAT_MS; });
  const effects = mine.map((r) => r.eff).sort(byOrder);
  return {family, text: groupLine(family, effects, held), effects, repeat: true};
}

// ── samples (the settings card) ─────────────────────────────────────────────────────────────────────────────────────
const SAMPLE_EFFECTS = {
  trade: {id: 's-trade', event: 'STOP_HIT', severity: 'critical', tradingsymbol: 'NIFTY26NOV25200CE'},
  idea: {id: 's-idea', event: 'READY_VERIFIED', everyEvent: true, verified: true, tradingsymbol: 'MIDCPNIFTY26NOV14375CE'},
  watch: {id: 's-watch', event: 'TARGET_APPROACHING', tradingsymbol: 'BANKNIFTY26NOV61800CE'},
  system: {id: 's-system', event: 'KITE_LOGIN'},
};
/** A family's sample line, made by the real builder. It always starts with "Sample.": on 17 Nov 2026 the owner heard
 *  "Stop hit. NIFTY 25200 call." from this button and took it for a real alert on a contract he did not hold. Pure. */
export const sampleLine = (family) => `Sample. ${spokenLine(SAMPLE_EFFECTS[family])}`;

// ── the blocked state ───────────────────────────────────────────────────────────────────────────────────────────────
/** Chrome lets a page speak only after one click or key on it (sticky user activation); without that API, assume yes. */
export function speechAllowed(nav) {
  const ua = nav && nav.userActivation;
  return ua && typeof ua.hasBeenActive === 'boolean' ? ua.hasBeenActive : true;
}

// ── the browser player ──────────────────────────────────────────────────────────────────────────────────────────────
/** env = {audio(): AudioContext|null, speech: speechSynthesis|null, Utterance, prefs(): voice prefs, later(fn, ms), now()}.
 *  say(utt, interrupt) plays the family tone, then the words; playing() = the family on air or null. */
export function createAlertVoice(env) {
  let onAir = null, until = 0;
  const now = env.now || (() => Date.now());
  const later = env.later || ((fn, ms) => setTimeout(fn, ms));
  function tone(family, volume) {
    const ac = env.audio?.(), t = FAMILY_TONES[family];
    if (!ac || ac.state !== 'running' || !t) return 0;
    const t0 = ac.currentTime + 0.01, vol = Math.max(0, Math.min(1, Number(volume) || 0)) * t.level;
    for (const [hz, at, dur] of t.notes) {
      const osc = ac.createOscillator(), g = ac.createGain();
      osc.type = t.wave; osc.frequency.value = hz; osc.connect(g); g.connect(ac.destination);
      g.gain.setValueAtTime(0, t0 + at); g.gain.linearRampToValueAtTime(vol, t0 + at + 0.012); g.gain.linearRampToValueAtTime(0, t0 + at + dur);
      osc.start(t0 + at); osc.stop(t0 + at + dur + 0.03);
    }
    return toneSeconds(family);
  }
  function words(text, prefs) {
    const sp = env.speech;
    if (!sp || !env.Utterance || !text) return false;
    const u = new env.Utterance(text);
    const v = pickVoice(sp.getVoices ? sp.getVoices() : [], prefs.voiceName);
    if (v) { u.voice = v; u.lang = v.lang; } else u.lang = 'en-IN';
    u.volume = prefs.volume; u.rate = 1.05;
    u.onend = u.onerror = () => { if (onAir && now() >= until) onAir = null; };
    sp.speak(u);
    return true;
  }
  return {
    playing() {
      if (onAir && now() >= until && !(env.speech && (env.speech.speaking || env.speech.pending))) onAir = null;
      return onAir;
    },
    /** One line: its tone, then its words. Returns whether anything played. */
    say(utt, interrupt = false, prefs = env.prefs()) {
      if (interrupt && env.speech?.cancel) env.speech.cancel();
      const out = familyOutput(prefs, utt.family);
      const secs = out.tone ? tone(utt.family, prefs.volume) : 0;
      // on air until the tone ends and, with words to follow, until the speech engine has them (then speaking says so)
      onAir = utt.family; until = now() + secs * 1000 + (out.voice ? 250 : 0);
      if (out.voice) {
        if (secs) later(() => words(utt.text, prefs), Math.round(secs * 1000) + 60);
        else words(utt.text, prefs);
      }
      return Boolean(secs) || out.voice;
    },
    /** Play a sample of a family (its tone and its sample line, or `text`), whatever its on / off: the settings card's button. */
    sample(family, prefs = env.prefs(), text = sampleLine(family)) {
      const on = {...prefs, tones: true, voice: true, families: {...prefs.families, [family]: {tone: true, voice: true}}};
      return this.say({family, text, effects: []}, true, on);
    },
  };
}
