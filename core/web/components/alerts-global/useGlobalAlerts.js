'use client';
// T-394.3 global critical alerts (a safety feature). One hook per core tab:
//   - reads the tab's ONE /monitor answer (T-2592, hooks/query-core readMonitor: the compact view=alerts; the same
//     request the page's own poll makes: one leader tab of
//     the browser fetches it, ETag 304s; every 15 s, at the safety interval while the event stream is open). A hidden tab never polls
//     while push works: the stream's monitor_changed event wakes the tab that owns sound (review must-fix 3); only while the
//     stream is down does that hidden owner tab keep polling;
//   - applies the desk's own rules (alerts-fx.js classify / plan: CRITICAL, quiet window, flood mode, mute, every idea's
//     notification) to decide the banner and the sounds;
//   - T-3832: plays each family's tone and spoken line (./alert-voice.js) ONLY when this tab owns sound (coordinator.js);
//   - T-909: owns the ONE sound on / off button of the app (shown in the top bar through sound-toggle.js). Its click is the
//     browser's audio gesture; on / off is saved (mia-fx-prefs); sounds play at full level.
// Read-only GETs, plus one POST /alerts/ack when the user presses Acknowledge (= seen; never offered on a read-only session).
import {setTitleFlash} from './tab-title';
import {criticalTitle} from './surfaces';   // T-3885: the flash names the contract by its display name
import {useCallback, useEffect, useRef, useState} from 'react';
import {publishMonitor, publishMonitorAcks, publishMonitorUnchanged} from './monitor-feed';
import {ideasBaseUrl} from '@/lib/backend-transport';
import {getJson} from '@/lib/get-json';
import {canonicalKey, getDataHub} from '@/lib/data-hub';
import {readMonitor} from '@/hooks/query-core';
import {monitorPath} from './monitor-paths';
import fx from './fx';
import {createShellSound} from './coordinator';
import {offerToChrome} from './chrome-notify';   // T-3102
import {ACK_PATH, ACKED_KEY, ACKS_PATH, ALERTS_POLL_MS, alertsPollMs, DISMISS_PATH, handledIds, isAlertRaised, pruneSoundQueue, rollSoundQueues, shellPollMs, FIRED_KEY, PREFS_KEY,
  SNOOZE_PATH, ackBody, activeSnoozes, announceLine, bannerItems, clearAllPlan, criticalAlertKeys, dismissBody, evaluate,
  isServerAlert, newClientRef, postClick, readDaySet, readPrefs, readReceipts, snoozeBody, stampReceipts, writeDaySet, writePrefs} from './model';
import {boundIdeas, createAlertVoice, drainVoice, dueRepeat, loadVoicePrefs, noteRepeat, speakerEffects, speechAllowed, splitByMarket} from './alert-voice';
import {marketState} from './alert-session';   // owner 19 Nov 2026: what rings follows the market state (the served session schedule, on the clock)
import {useServedSchedule} from '@/hooks/query-core';
import {isSoundToggleEvent, soundToggle} from './sound-toggle';
import {LAYOUT} from '@/lib/ui-layout';
import {phoneMediaQuery} from '@/lib/ui-core/breakpoint';

const storage = () => { try { return window.localStorage; } catch { return null; } };
const today = () => fx.istDayOf(Date.now());
const heldSymbols = (monitor) => (Array.isArray(monitor?.active) ? monitor.active : []).map((r) => r && r.tradingsymbol).filter(Boolean);

// shared with the other tabs inside a poll period (an acknowledgement event drops the kept acks at once)
const readOrNull = (url, periodMs) => getJson(url, {maxAgeMs: Math.floor(periodMs * 0.8)}).catch(() => null);
const pushWorks = () => Boolean(getDataHub()?.streamOpen());
/** T-2592: the tab's one /monitor answer (hooks/query-core readMonitor: view=alerts). A 304 is the kept body itself, so `unchanged` is its
 *  identity. */
export async function readAlerts(last, hidden = false) {
  const data = await readMonitor(hidden);
  if (!data || typeof data !== 'object' || Array.isArray(data)) throw new Error('Monitor answered no body');
  return {unchanged: data === last, data};
}

const ACK_READ_KEYS = 50;   // T-3114: one read's keys; every open alert is looked up, however many stay open
const oneAckBody = (bodies) => {
  const got = bodies.filter(Boolean);
  if (!got.length) return null;
  return {...got[0], acks: got.flatMap((b) => b.acks || []), ...(got.length < bodies.length ? {partial: true} : {})};
};
/** T-1928: after the alerts answer the acknowledgement read (it needs the alert keys). `ids` = the alert keys to look up
 *  ([] = no read). Returns the read in flight: {acks}, a promise of the body (T-3114: `partial` when a part failed), or null
 *  when not started. */
export function startSideReads({base, ids}, read = readOrNull) {
  if (!ids.length) return {acks: null};
  const reads = [];
  for (let at = 0; at < ids.length; at += ACK_READ_KEYS) {
    reads.push(read(`${base}${ACKS_PATH}?keys=${encodeURIComponent(ids.slice(at, at + ACK_READ_KEYS).join(','))}`, ALERTS_POLL_MS));
  }
  return {acks: reads.length === 1 ? reads[0] : Promise.all(reads).then(oneAckBody)};
}


// T-2163: a touch phone never plays alert sounds; a phone is the one phone rule (portrait, or held sideways: 800 x 384),
// the same media query as the CSS phone blocks (lib/ui-core/breakpoint.ts phoneMediaQuery from layout.json bp.phone)
export function touchPhone(win) {
  try { return win.matchMedia('(pointer: coarse)').matches && win.matchMedia(phoneMediaQuery(LAYOUT)).matches; } catch { return false; }
}

export function useGlobalAlerts(pathname, readOnly) {
  const [items, setItems] = useState([]);
  const [soundBlocked, setSoundBlocked] = useState(false);
  const [announce, setAnnounce] = useState('');
  const r = useRef(null);
  if (r.current === null) {
    r.current = {coord: null, monitor: null, audio: null, voice: null, rings: new Map(), listed: new Set(),
      repeats: new Map(), pending: new Map(), serverAcked: new Set(), lastPoll: 0, polling: false, announced: new Set(),
      items: [],
      // T-2037: running snoozes (id -> end ms, from the ack read or a snooze answer), ids dismissed here (hidden until
      // the next alerts read drops them), and the ack read's snooze offer (minutes, session end)
      snoozes: new Map(), dismissed: new Set(), ackMeta: {snooze_minutes: null, snooze_session_end: null}};
  }
  const s = r.current;
  s.readOnly = readOnly;   // T-3102: read in ingest; a dependency would restart the coordinator
  const schedule = useServedSchedule();   // the shell's one config read (the served session schedule); null until it arrives
  s.schedule = schedule;
  // T-3832: the browser blocks both until one click or key on the page: WebAudio (the tone) and speechSynthesis (the words)
  const soundReady = () => Boolean(s.audio && s.audio.state === 'running') && (!loadVoicePrefs(storage()).voice || speechAllowed(globalThis.navigator));
  if (s.voice === null && typeof window !== 'undefined') {
    s.voice = createAlertVoice({audio: () => s.audio, speech: window.speechSynthesis || null, Utterance: window.SpeechSynthesisUtterance || null,
      prefs: () => loadVoicePrefs(storage())});
  }
  // T-2037: the ack state the Alert box reads (monitor-feed acks): acknowledged keys, running snoozes, ids dismissed here
  const ackFeed = () => ({...s.ackMeta, dismissed: [...s.dismissed],
    acks: [...[...s.serverAcked].map((key) => ({key, acked: true})),
      ...[...s.snoozes].filter(([, until]) => until > Date.now()).map(([key, until]) => ({key, acked: false, snoozed: true,
        snooze_until: new Date(until).toISOString()}))]});

  const show = useCallback((list) => {
    s.items = list;
    setItems(list);
    const fresh = list.find((i) => !s.announced.has(i.id));
    list.forEach((i) => s.announced.add(i.id));
    if (fresh) setAnnounce(announceLine(fresh));   // announced once per new alert, not on a route change
  }, [s]);

  // T-909: what the top-bar button shows (on / off, and whether the browser still blocks audio)
  const publish = useCallback(() => soundToggle.set({muted: readPrefs(storage()).muted, ready: soundReady()}), [s]);
  // T-3832: the voice queues (alert-voice drainVoice). A line (your trades first, one line per family) is marked handled only
  // when it played, so one that waits for its turn or the browser's unlock plays then; an unlock never replays a backlog
  // (stale and acknowledged items are handled silently). Run on every payload and every second.
  const drainRings = useCallback(() => {
    const store = storage(), day = today(), now = Date.now();
    rollSoundQueues(s, Boolean(s.coord?.shellPlays()), day);
    if ((!s.rings.size && !s.pending.size) || !soundReady() || !s.voice) return;
    const fired = readDaySet(store, FIRED_KEY, day), local = readDaySet(store, ACKED_KEY, day);
    boundIdeas(s.rings).forEach((id) => fired.add(id));
    const {changed, said} = drainVoice(s, {fired, now, muted: readPrefs(store).muted, freshMs: fx.CONFIG.fresh_seconds * 1000,
      isAcked: (id) => local.has(id) || s.serverAcked.has(id) || s.dismissed.has(id) || (s.snoozes.get(id) || 0) > now,
      prefs: loadVoicePrefs(store), playing: s.voice.playing(), held: heldSymbols(s.monitor), say: (utt, interrupt) => s.voice.say(utt, interrupt)});
    noteRepeat(s.repeats, said, now);
    if (changed) writeDaySet(store, FIRED_KEY, day, fired, s.listed);
  }, [s]);

  // One payload: banner items for every tab; sounds (and the shared "already handled" ids) only in the tab that plays.
  const ingest = useCallback((monitor) => {
    if (!monitor) return;
    const store = storage(), day = today(), now = Date.now();
    const fired = readDaySet(store, FIRED_KEY, day), ackedLocal = readDaySet(store, ACKED_KEY, day);
    const acked = (id) => ackedLocal.has(id) || s.serverAcked.has(id) || (s.snoozes.get(id) || 0) > now || s.dismissed.has(id);
    const prefs = readPrefs(store);
    const received = readReceipts(store, day);   // T-2404: LATE is the delay to this browser's receipt, never to now
    const market = marketState(s.schedule, now);   // 'open' | 'closed' | 'unknown': the shell's served schedule on the clock
    const {effects, ctx} = evaluate({monitor, now, fired, acked, prefs, soundReady: soundReady(), received, market});
    const plays = Boolean(s.coord && s.coord.shellPlays());
    // T-3102: what rings by the same rules, before the sound step marks it handled. Not behind drainRings' audio guard: a
    // background tab nobody clicked has no audio, and sound off only silences the sound
    offerToChrome(prefs.muted ? evaluate({monitor, now, fired, acked, prefs: {muted: false}, soundReady: soundReady(), received, market}).effects : effects, {plays, readOnly: s.readOnly, monitor, now, isAcked: acked, market});
    // owner 19 Nov 2026 ("plan exit alert is ringing even now", market closed): while the market is closed an alert is banner and panel
    // only; while the state is unknown it waits (unhandled) for the schedule; system health alerts always sound
    const {ring, wait} = splitByMarket(plays ? speakerEffects(effects) : [], market);
    const deferred = new Set(wait.map((e) => e.id));
    if (plays) {
      for (const e of ring) {   // every sound waits its turn (drainRings); owner 16 Nov act now, 17 Nov + system
        if (e.everyEvent) s.rings.set(e.id, e);
        else if (!s.pending.has(e.id)) s.pending.set(e.id, {eff: e, at: now});
      }
    }
    s.listed = new Set(effects.map((e) => e.id));
    pruneSoundQueue(s.rings, effects, fired);
    pruneSoundQueue(s.pending, effects, fired);
    drainRings();
    if (plays) {
      const after = readDaySet(store, FIRED_KEY, day);   // with what drainRings just played
      const handled = handledIds(effects, {has: (id) => s.rings.has(id) || s.pending.has(id) || deferred.has(id)}).filter((id) => !after.has(id));
      if (handled.length) { handled.forEach((id) => after.add(id)); writeDaySet(store, FIRED_KEY, day, after, s.listed); }
    }
    setSoundBlocked(plays && s.pending.size + s.rings.size > 0 && !soundReady());
    show(bannerItems(effects, monitor, now));
  }, [s, drainRings, show]);

  const poll = useCallback(async () => {
    if (s.polling) return;
    s.polling = true; s.lastPoll = Date.now();
    try {
      const base = ideasBaseUrl();
      let answer;
      try { answer = await readAlerts(s.monitor, typeof document !== 'undefined' && Boolean(document.hidden)); }
      catch { publishMonitor({error: 'unavailable'}); return; }   // keep the last payload: nothing is inferred
      if (!answer.unchanged) s.monitor = answer.data;
      const monitor = s.monitor;
      stampReceipts(storage(), today(), monitor, Date.now());   // T-2404: when each alert first reached this browser
      // Server acknowledgements of the alerts that would show or sound (the desk may have acknowledged them), plus the
      // CRITICAL alert ids of the answer.
      const pre = evaluate({monitor, now: Date.now(), fired: new Set(readDaySet(storage(), FIRED_KEY, today())), acked: () => false});
      const ids = [...new Set([...pre.effects.filter((e) => isServerAlert(e) && e.visual !== 'none').map((e) => e.id),
        ...criticalAlertKeys(monitor)])].filter((id) => !s.serverAcked.has(id));
      let acksError = '';
      const side = startSideReads({base, ids});
      if (side.acks) {
        const body = await side.acks;
        if (!body || body.partial) acksError = 'unavailable';
        (body?.acks || []).forEach((a) => { if (a && a.acked) s.serverAcked.add(String(a.key)); });
        if (body) {   // T-2037: the server's running snoozes of these keys (added: a snooze only ends at its own time, so
          // an ack read sent before this tab's snooze landed never shows the alert again), and what it offers now
          activeSnoozes(body, Date.now()).forEach((until, key) => s.snoozes.set(key, Math.max(until, s.snoozes.get(key) || 0)));
          for (const [key, until] of s.snoozes) if (until <= Date.now()) s.snoozes.delete(key);
          s.ackMeta = {snooze_minutes: body.snooze_minutes ?? null, snooze_session_end: body.snooze_session_end ?? null};
        }
      }
      // a dismissed id the alerts read no longer lists is gone for good: forget it
      const listed = new Set(pre.effects.map((e) => e.id));
      for (const id of s.dismissed) if (!listed.has(id)) s.dismissed.delete(id);
      const acks = ackFeed();
      if (answer.unchanged) { publishMonitorUnchanged(); publishMonitorAcks({acks, acksError}); }
      else publishMonitor({data: monitor, at: Date.now(), acks, acksError});
      ingest(monitor);
    } finally { s.polling = false; }
  }, [s, ingest]);

  const enableSound = useCallback(async () => {
    try {
      if (!s.audio) { const Ctx = window.AudioContext || window.webkitAudioContext; if (Ctx) s.audio = new Ctx(); }
      if (s.audio && s.audio.state !== 'running' && s.audio.resume) await s.audio.resume();
    } catch { /* needs a user gesture; retried on the next one */ }
    publish();
    if (!soundReady()) return;
    drainRings();   // played once if still fresh and not acknowledged (alerts-fx waitAudio rule)
    setSoundBlocked(false);
  }, [s, publish, drainRings]);

  // T-909: the top-bar button. Sound off -> on (this click is also the browser's audio gesture); on but the browser still
  // blocks audio -> only unlock; on -> off. CRITICAL banners never depend on it (only audio is muted).
  const toggleSound = useCallback(async () => {
    const act = fx.soundAction({muted: readPrefs(storage()).muted, ready: soundReady()});
    if (act === 'off') {
      writePrefs(storage(), true);
      publish();
      return;
    }
    if (act === 'on') writePrefs(storage(), false);
    await enableSound();
    publish();
    // T-1052 (owner 18 Oct: "Sound button does not work"): turning sound on gave no sound at all until the next alert, so it
    // looked broken. One short line confirms it (only when the browser allows audio and sound is on).
    if (soundReady() && !readPrefs(storage()).muted) s.voice?.sample('idea', undefined, 'Alert sound on.');
  }, [s, enableSound, publish]);

  // T-3832: the settings card's "Play a sample": this click also unlocks audio and speech
  const playSample = useCallback(async (family) => {
    await enableSound();
    return Boolean(s.audio && s.audio.state === 'running' && s.voice?.sample(family));
  }, [s, enableSound]);

  const ack = useCallback((item) => {
    const store = storage(), day = today();
    const set = readDaySet(store, ACKED_KEY, day); set.add(item.id); writeDaySet(store, ACKED_KEY, day, set, s.listed);
    s.repeats.delete(item.id); s.pending.delete(item.id);
    show(s.items.filter((i) => i.id !== item.id));
    if (item.source === 'alert') {
      // T-3523: one reference per click; a retry sends the same body, so the server writes the ack once
      postClick(fetch, `${ideasBaseUrl()}${ACK_PATH}`, ackBody(item, newClientRef()))
        .then((res) => { if (res && res.ok) s.serverAcked.add(item.id); });
    }
  }, [s, show]);

  // T-2037: Snooze (5 / 15 min, or until the session ends: the server reads market_schedule). Shown as snoozed once the
  // server answered with its end time; a refusal (a CRITICAL alert, no session open) leaves the alert where it was.
  const snooze = useCallback(async (item, minutes) => {
    if (readOnly !== false || !isServerAlert(item)) return false;
    try {
      const res = await postClick(fetch, `${ideasBaseUrl()}${SNOOZE_PATH}`, snoozeBody(item, minutes, newClientRef()));
      const until = Date.parse((res && res.ok ? await res.json() : null)?.ack?.snooze_until || '');
      if (!Number.isFinite(until)) return false;
      s.snoozes.set(item.id, until); s.repeats.delete(item.id); s.pending.delete(item.id);
      publishMonitorAcks({acks: ackFeed()});
      return true;
    } catch { return false; }
  }, [s, readOnly]);

  // T-2037: Dismiss / a section's "Clear all": hidden at once, kept in the server's history; a CRITICAL alert on a position
  // is acknowledged instead (never dismissed). A failed request shows the alerts again (nothing is hidden silently).
  const dismiss = useCallback(async (items) => {
    const plan = clearAllPlan(items, readOnly);
    plan.ack.forEach((item) => ack(item));
    if (!plan.dismiss.length) return {dismissed: [], acked: plan.ack.map((i) => i.id)};
    plan.dismiss.forEach((id) => { s.dismissed.add(id); s.repeats.delete(id); s.pending.delete(id); });
    publishMonitorAcks({acks: ackFeed()});
    let out = null;
    try {
      const res = await fetch(`${ideasBaseUrl()}${DISMISS_PATH}`, {method: 'POST', headers: {'content-type': 'application/json'},
        body: JSON.stringify(dismissBody(plan.dismiss))});
      out = res && res.ok ? await res.json() : null;
    } catch { out = null; }
    const done = new Set((out?.dismissed || []).map(String));
    (out?.acked || []).forEach((id) => s.serverAcked.add(String(id)));
    plan.dismiss.forEach((id) => { if (!done.has(id) && !(out?.skipped || []).includes(id)) s.dismissed.delete(id); });
    publishMonitorAcks({acks: ackFeed(), acksError: out ? '' : 'dismiss failed'});
    return {dismissed: [...done], acked: [...plan.ack.map((i) => i.id), ...(out?.acked || [])]};
  }, [s, readOnly, ack]);

  // Mount: the coordinator, window listeners, the 1-second tick (heartbeat, polling schedule, repeats, title).
  useEffect(() => {
    const coord = createShellSound({
      isPhone: () => touchPhone(window),
      storage: storage(),
      audioReady: soundReady,   // T-3111: a tab whose audio runs wins the election over one nobody clicked
      id: `s-${Math.random().toString(36).slice(2, 10)}${Date.now().toString(36)}`,
    });
    s.coord = coord;
    coord.start();
    if (document.hasFocus && document.hasFocus()) coord.focus();
    const onFocus = () => coord.focus();
    const onVisible = () => {
      if (document.hidden) return;
      coord.focus();
      if (coord.shouldPoll(false)) poll();
    };
    // T-586 follow-up: the stream's monitor_changed (or a resync) re-reads the alerts at once, also in a hidden owner tab
    // T-2592: either view of the tab's one /monitor read (the one this tab reads changes with the Desk claim)
    const monitorKeys = () => [false, true].map(hidden => canonicalKey(`${ideasBaseUrl()}${monitorPath(hidden)}`, window.location.origin));
    const offEvents = getDataHub()?.onEvent((type, ev) => {
      // T-3092: alert_raised wakes it too: a hidden tab holds no viewer lease, so no monitor_changed may follow a new idea
      if (type !== 'resync' && !(type === 'change' && (isAlertRaised(ev) || monitorKeys().some(k => (ev?.stale || []).includes(k))))) return;
      if (coord.shouldPoll(document.hidden)) poll();
    });
    const onStorage = (ev) => {
      coord.onStorage(ev);
      if (ev && ev.key === PREFS_KEY) publish();   // T-909: the button was pressed in another tab
      if (ev && ev.key === ACKED_KEY && s.monitor) ingest(s.monitor);   // acknowledged in another tab
    };
    // Unlock after the target's click handler: unlocking on pointerdown can rerender the rail before its first button click.
    const unlock = (ev) => { if (ev.isTrusted && !isSoundToggleEvent(ev)) enableSound(); };
    const detach = soundToggle.attach(toggleSound, playSample);
    publish();
    const onHide = () => coord.leave();
    window.addEventListener('focus', onFocus);
    window.addEventListener('storage', onStorage);
    window.addEventListener('pagehide', onHide);
    document.addEventListener('visibilitychange', onVisible);
    document.addEventListener('click', unlock);
    document.addEventListener('keydown', unlock);
    // T-803 RECURRING: a gesture made before hydration reached no listener; the root layout's head script kept it.
    if (window.__mmGesture) unlock(window.__mmGesture);
    // T-1999 / T-2477 (live 31 Oct): the first read starts at mount, beside the page's first reads (was 1.5 s after the
    // rail mounted, which made every page's settled time end after it); T-1181: skipped when a read already ran
    if (!s.lastPoll && coord.shouldPoll(document.hidden)) poll();
    const tick = setInterval(() => {
      coord.tick();
      publish();   // T-909: the button follows the browser suspending or resuming audio
      const now = Date.now();
      // T-1399: the shell's Alert box is the one alert list on every page, the Desk too. The timer poll; a hidden tab
      // owner polls at the safety period while the stream is open (T-3092: a lost hint never hides a new idea for long; the
      // event above wakes it at once)
      const hidden = document.hidden;
      if (coord.shouldPoll(hidden) && now - s.lastPoll >= shellPollMs(hidden, pushWorks())) poll();
      drainRings();
      // T-3832: a trade or system alert still unacknowledged is said again (alert-voice REPEAT_MS, bounded); never over a trade line.
      // Owner 19 Nov 2026: a trade alert repeats only while the market is open (the served state); a system alert at any hour
      if (!coord.shellPlays()) s.repeats.clear();
      else if (s.repeats.size && soundReady() && s.voice && s.voice.playing() !== 'trade') {
        const local = readDaySet(storage(), ACKED_KEY, today());
        const again = dueRepeat(s.repeats, now, (id) => s.listed.has(id) && !local.has(id) && !s.serverAcked.has(id) && !s.dismissed.has(id)
          && !((s.snoozes.get(id) || 0) > now), heldSymbols(s.monitor), marketState(s.schedule, now));
        if (again && !readPrefs(storage()).muted) s.voice.say(again, Boolean(s.voice.playing()));   // a muted repeat is still spent
      }
      // Hidden-tab title for a CRITICAL alert, only in the tab that owns sound (alerts-fx does the same on the desk).
      const crit = coord.shellPlays() && document.hidden ? s.items.filter((i) => i.severity === 'critical') : [];
      setTitleFlash(crit.length ? criticalTitle(crit[0]) : null);   // T-1607: the one title writer (tab-title.js)
    }, 1000);
    return () => {
      clearInterval(tick); offEvents?.();
      window.removeEventListener('focus', onFocus);
      window.removeEventListener('storage', onStorage);
      window.removeEventListener('pagehide', onHide);
      document.removeEventListener('visibilitychange', onVisible);
      document.removeEventListener('click', unlock);
      document.removeEventListener('keydown', unlock);
      detach();
      coord.stop(); s.coord = null;
      setTitleFlash(null);
    };
  }, [s, poll, ingest, show, enableSound, drainRings, publish, toggleSound, playSample]);

  useEffect(() => { s.coord?.setPath(pathname); }, [s, pathname]);
  // the served schedule arrived: alerts that waited for the market state are judged now, not at the next poll
  useEffect(() => { if (schedule && s.monitor) ingest(s.monitor); }, [s, schedule, ingest]);

  return {items, readOnly, soundBlocked, announce, ack, snooze, dismiss};
}
