'use client';
// T-394.3 global critical alerts (a safety feature). One hook per MIA tab:
//   - reads the Orchestrator's compact view=alerts payload: the monitorAlerts dataset (hooks/query-core: one leader tab of
//     the browser fetches it, ETag 304s; every 15 s, at the safety interval while the event stream is open). It does NOT
//     read it while this tab shows the desk frame (the frame polls it and shows its own banner). A hidden tab never polls
//     while push works: the stream's monitor_changed event wakes the tab that owns sound (review must-fix 3); only while the
//     stream is down does that hidden owner tab keep polling;
//   - applies the desk's own rules (alerts-fx.js classify / plan: CRITICAL, quiet window, flood mode, mute, the new-idea
//     chime policy) to decide the banner and the sounds;
//   - plays the siren / coins / chime ONLY when this tab owns sound and no desk frame plays for it (coordinator.js);
//   - T-909: owns the ONE sound on / off button of the app (shown in the top bar through sound-toggle.js). Its click is the
//     browser's audio gesture; on / off is saved (mia-fx-prefs) and told to the Desk frame; sounds play at full level.
// Read-only GETs, plus one POST /alerts/ack when the user presses Acknowledge (= seen; never offered on a read-only session).
import {setTitleFlash} from './tab-title';
import {useCallback, useEffect, useRef, useState} from 'react';
import {publishMonitor, publishMonitorAcks, publishMonitorUnchanged, setMonitorRequester} from './monitor-feed';
import {orchestratorBaseUrl, orchestratorDashboardUrl} from '@/lib/backend-transport';
import {getJson} from '@/lib/get-json';
import {canonicalKey, getDataHub, PUSH_SAFETY_MS} from '@/lib/data-hub';
import {datasetUrl, readDataset} from '@/hooks/query-core';
import fx from './fx';
import {createShellSound} from './coordinator';
import {deskAudioRequest} from './desk-audio';
import {deskInPage, onDeskInPage} from './desk-presence';
import {ACK_PATH, ACKED_KEY, ACKS_PATH, ALERTS_POLL_MS, DAY_POLICY_PATH, FIRED_KEY, PREFS_KEY, ackBody, bannerItems,
  bannerLine, criticalAlertKeys, evaluate, readDaySet, readPrefs, soundsToPlay, writeDaySet, writePrefs} from './model';
import {isSoundToggleEvent, soundToggle} from './sound-toggle';

const POLICY_MS = 300000;
const storage = () => { try { return window.localStorage; } catch { return null; } };
const today = () => fx.istDayOf(Date.now());
const coalesceMs = () => (Number.isFinite(Number(fx.CONFIG.sound.coalesce_ms)) ? Number(fx.CONFIG.sound.coalesce_ms) : fx.COALESCE_MS);

// shared with the other tabs inside a poll period (an acknowledgement event drops the kept acks at once)
const readOrNull = (url, periodMs) => getJson(url, {maxAgeMs: Math.floor(periodMs * 0.8)}).catch(() => null);
const pushWorks = () => Boolean(getDataHub()?.streamOpen());
/** The compact alerts view (the monitorAlerts dataset); a 304 is the kept body itself, so `unchanged` is its identity. */
export async function readAlerts(last) {
  const data = await readDataset('monitorAlerts');
  if (!data || data.view !== 'alerts') throw new Error('Monitor answered an unknown alerts view');
  return {unchanged: data === last, data};
}

function dashboardOrigin() {
  try { return new URL(orchestratorDashboardUrl(window.location), window.location.href).origin; } catch { return null; }
}

/** The first read's delay: FIRST_READ_MS after the shell mounted the rail (`startedAt`, performance.now()), so loading this
 *  code after the first paint (T-1655) never moves the first read later; FIRST_READ_MS from now without it. */
export const FIRST_READ_MS = 1500;
export function firstReadDelay(startedAt, at) {
  return Number.isFinite(startedAt) && Number.isFinite(at) ? Math.max(0, Math.min(FIRST_READ_MS, FIRST_READ_MS - (at - startedAt))) : FIRST_READ_MS;
}
const perfNow = () => (typeof performance !== 'undefined' && performance.now ? performance.now() : NaN);

export function useGlobalAlerts(pathname, readOnly, startedAt = null, earlyMessages = null) {
  const [items, setItems] = useState([]);
  const [soundBlocked, setSoundBlocked] = useState(false);
  const [announce, setAnnounce] = useState('');
  const r = useRef(null);
  if (r.current === null) {
    r.current = {coord: null, monitor: null, policy: null, policyAt: 0, audio: null, budget: {}, coal: {}, ideaState: {},
      repeats: new Map(), pending: new Map(), serverAcked: new Set(), lastPoll: 0, polling: false, announced: new Set(),
      items: []};
  }
  const s = r.current;
  const soundReady = () => Boolean(s.audio && s.audio.state === 'running');

  const show = useCallback((list) => {
    s.items = list;
    setItems(list);
    const fresh = list.find((i) => !s.announced.has(i.id));
    list.forEach((i) => s.announced.add(i.id));
    if (fresh) setAnnounce(`Critical: ${bannerLine(fresh)}`);   // announced once per new alert, not on a route change
  }, [s]);

  // T-909: what the top-bar button shows (on / off, and whether the browser still blocks audio)
  const publish = useCallback(() => soundToggle.set({muted: readPrefs(storage()).muted, ready: soundReady()}), [s]);
  // T-803 / T-909: tell every Desk frame this shell's audio state and the on / off (it plays through this audio)
  const tellFrames = useCallback(() => {
    const msg = {mm: 'shell-audio', v: 1, running: soundReady(), muted: readPrefs(storage()).muted};
    const origins = [window.location.origin, dashboardOrigin()].filter(Boolean);
    for (let i = 0; i < window.frames.length; i++) {
      for (const origin of origins) { try { window.frames[i].postMessage(msg, origin); } catch { /* other origin */ } }
    }
  }, [s]);

  const playEffect = useCallback((e, repeat) => {
    if (readPrefs(storage()).muted || !soundReady()) return false;
    if (!fx.soundBudget(s.budget, Date.now(), e.severity, e.dedupe)) return false;
    if (!repeat && !fx.coalesce(s.coal, Date.now(), e.sound, coalesceMs())) return false;
    return fx.synth(s.audio, e.sound, 1, fx.soundTimes ? fx.soundTimes(e) : 1);   // full level; 9 Oct: CRITICAL siren twice
  }, [s]);

  // One payload: banner items for every tab; sounds (and the shared "already handled" ids) only in the tab that plays.
  const ingest = useCallback((monitor) => {
    if (!monitor) return;
    const store = storage(), day = today(), now = Date.now();
    const fired = readDaySet(store, FIRED_KEY, day), ackedLocal = readDaySet(store, ACKED_KEY, day);
    const acked = (id) => ackedLocal.has(id) || s.serverAcked.has(id);
    const prefs = readPrefs(store);
    const {effects, ctx} = evaluate({monitor, now, fired, acked, prefs, soundReady: soundReady()});
    const plays = Boolean(s.coord && s.coord.shellPlays());
    const ideas = Array.isArray(monitor.queue?.items) ? monitor.queue.items : [];
    // Primes on the first payload; the shared alert engine owns new-idea eligibility.
    const freshIdeas = fx.newIdeaIds(ideas, s.ideaState).filter((id) => !fired.has(`idea:${id}`));
    if (plays) {
      for (const e of soundsToPlay(effects)) {
        if (!soundReady()) { s.pending.set(e.id, {eff: e, at: now}); continue; }
        if (playEffect(e, false) && e.repeat) s.repeats.set(e.id, {eff: e, plays: 1, next: now + e.repeat.every_s * 1000});
      }
      if (freshIdeas.length) {
        const byId = new Map(ideas.map((i) => [String(i && i.event_id), i]));
        const loud = freshIdeas.filter((id) => fx.newIdeaSound(byId.get(id), s.policy, now).sound);
        if (loud.length && fx.chimeAllowed(ctx) && soundReady() && !prefs.muted
          && fx.soundBudget(s.budget, now, 'warn', null) && fx.coalesce(s.coal, now, 'chime', coalesceMs())) fx.synth(s.audio, 'chime', 1);
      }
      const handled = [...effects.filter((e) => e.isNew && e.visual !== 'none').map((e) => e.id), ...freshIdeas.map((id) => `idea:${id}`)];
      if (handled.length) { handled.forEach((id) => fired.add(id)); writeDaySet(store, FIRED_KEY, day, fired); }
    }
    setSoundBlocked(plays && s.pending.size > 0 && !soundReady());
    show(bannerItems(effects, monitor, now));
  }, [s, playEffect, show]);

  const poll = useCallback(async () => {
    if (s.polling) return;
    s.polling = true; s.lastPoll = Date.now();
    try {
      const base = orchestratorBaseUrl();
      let answer;
      try { answer = await readAlerts(s.monitor); }
      catch { publishMonitor({error: 'unavailable'}); return; }   // keep the last payload: nothing is inferred
      if (!answer.unchanged) s.monitor = answer.data;
      const monitor = s.monitor;
      // Server acknowledgements of the alerts that would show or sound (the desk may have acknowledged them), plus the
      // CRITICAL alert ids the Dashboard counts from its separate full monitor query.
      const pre = evaluate({monitor, now: Date.now(), fired: new Set(readDaySet(storage(), FIRED_KEY, today())), acked: () => false});
      const ids = [...new Set([...pre.effects.filter((e) => e.source === 'alert' && e.visual !== 'none').map((e) => e.id),
        ...criticalAlertKeys(monitor)])].filter((id) => !s.serverAcked.has(id)).slice(0, 50);
      let acksError = '';
      if (ids.length) {
        const body = await readOrNull(`${base}${ACKS_PATH}?keys=${encodeURIComponent(ids.join(','))}`, ALERTS_POLL_MS);
        if (!body) acksError = 'unavailable';
        (body?.acks || []).forEach((a) => { if (a && a.acked) s.serverAcked.add(String(a.key)); });
      }
      const acks = {acks: [...s.serverAcked].map((key) => ({key, acked: true}))};
      if (answer.unchanged) { publishMonitorUnchanged(); publishMonitorAcks({acks, acksError}); }
      else publishMonitor({data: monitor, at: Date.now(), acks, acksError});
      if (s.coord?.shellPlays() && Date.now() - s.policyAt > POLICY_MS) {
        s.policyAt = Date.now();
        const p = await readOrNull(`${base}${DAY_POLICY_PATH}`, POLICY_MS);
        if (p && typeof p === 'object') s.policy = p;
      }
      if (s.coord?.deskConnected()) return;   // the desk frame took over while this was loading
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
    tellFrames();   // T-803 RECURRING: tell the Desk frame at once (it plays through this audio; it asked once at its load)
    const now = Date.now(), store = storage();
    const acked = readDaySet(store, ACKED_KEY, today());
    for (const [id, p] of s.pending) {   // played once if still fresh and not acknowledged (alerts-fx waitAudio rule)
      s.pending.delete(id);
      if (s.coord?.shellPlays() && now - p.at <= fx.CONFIG.fresh_seconds * 1000 && !acked.has(id) && !s.serverAcked.has(id)
        && playEffect(p.eff, false) && p.eff.repeat) s.repeats.set(id, {eff: p.eff, plays: 1, next: now + p.eff.repeat.every_s * 1000});
    }
    setSoundBlocked(false);
  }, [s, playEffect, publish, tellFrames]);

  // T-909: the top-bar button. Sound off -> on (this click is also the browser's audio gesture); on but the browser still
  // blocks audio -> only unlock; on -> off. CRITICAL banners never depend on it (only audio is muted).
  const toggleSound = useCallback(async () => {
    const act = fx.soundAction({muted: readPrefs(storage()).muted, ready: soundReady()});
    if (act === 'off') {
      writePrefs(storage(), true);
      publish(); tellFrames();
      return;
    }
    if (act === 'on') writePrefs(storage(), false);
    await enableSound();
    publish(); tellFrames();
    // T-1052 (owner 18 Oct: "Sound button does not work"): turning sound on gave no sound at all until the next alert, so it
    // looked broken. One short chime confirms it (only when the browser allows audio and sound is on).
    if (soundReady() && !readPrefs(storage()).muted) fx.synth(s.audio, 'chime', 1);
  }, [s, enableSound, publish, tellFrames]);

  const ack = useCallback((item) => {
    const store = storage(), day = today();
    const set = readDaySet(store, ACKED_KEY, day); set.add(item.id); writeDaySet(store, ACKED_KEY, day, set);
    s.repeats.delete(item.id); s.pending.delete(item.id);
    show(s.items.filter((i) => i.id !== item.id));
    if (item.source === 'alert') {
      fetch(`${orchestratorBaseUrl()}${ACK_PATH}`, {method: 'POST', headers: {'content-type': 'application/json'}, body: JSON.stringify(ackBody(item))})
        .then((res) => { if (res && res.ok) s.serverAcked.add(item.id); }).catch(() => {});
    }
  }, [s, show]);

  // Mount: the coordinator, window listeners, the 1-second tick (heartbeat, polling schedule, repeats, title).
  useEffect(() => {
    const allowed = new Set([window.location.origin, dashboardOrigin()].filter(Boolean));
    const coord = createShellSound({
      isPhone: () => { try { return window.matchMedia('(pointer: coarse) and (max-width: 779px)').matches; } catch { return false; } },
      storage: storage(),
      deskInPage,   // T-1601: the React Desk in this page (no frame): the shell plays the Desk's sounds itself
      id: `s-${Math.random().toString(36).slice(2, 10)}${Date.now().toString(36)}`,
      post: (target, msg, origin) => target.postMessage(msg, origin),
      originAllowed: (o) => allowed.has(o),
      onFired: (ids) => { const store = storage(), day = today(), set = readDaySet(store, FIRED_KEY, day); ids.forEach((id) => set.add(id)); writeDaySet(store, FIRED_KEY, day, set); },
    });
    s.coord = coord;
    coord.start();
    // T-1181: a subscriber's early read (the Dashboard opening with no answer from the last interval); never a second loop
    setMonitorRequester(() => { if (coord.shouldPoll(document.hidden) && Date.now() - s.lastPoll >= ALERTS_POLL_MS) poll(); });
    if (document.hasFocus && document.hasFocus()) coord.focus();
    const onMessage = (ev) => {
      // T-1052: a click inside the framed Desk unlocks this audio too (the browser counts the frame's gesture for the page)
      if (ev && ev.data && ev.data.mm === 'desk-gesture' && ev.data.v === 1 && allowed.has(ev.origin)) { enableSound(); return; }
      // T-803 RECURRING: the framed Desk plays through this AudioContext (it lives for the app session; the frame's
      // own needs a new gesture on every visit). Only from a same-origin / desk-origin frame, only known tones.
      const ask = deskAudioRequest(ev, window, allowed, fx.TONES);
      if (ask) {
        if (ask.kind === 'state') ev.source.postMessage({mm: 'shell-audio', v: 1, running: soundReady(), muted: readPrefs(storage()).muted}, ev.origin);
        else if (soundReady() && !readPrefs(storage()).muted) fx.synth(s.audio, ask.name, 1, ask.times);   // T-909: the shell's button decides
        return;
      }
      if (coord.handleMessage(ev) && coord.deskConnected() && s.items.length) show([]);
    };
    const onFocus = () => coord.focus();
    const onVisible = () => {
      if (document.hidden) return;
      coord.focus();
      if (coord.shouldPoll(false)) poll();
    };
    // T-586 follow-up: the stream's monitor_changed (or a resync) re-reads the alerts at once, also in a hidden owner tab
    const alertsKey = canonicalKey(datasetUrl('monitorAlerts'), window.location.origin);
    const offEvents = getDataHub()?.onEvent((type, ev) => {
      if (type !== 'resync' && !(type === 'change' && (ev?.stale || []).includes(alertsKey))) return;
      if (coord.shouldPoll(document.hidden) || (coord.deskConnected() && !document.hidden)) poll();
    });
    const onStorage = (ev) => {
      coord.onStorage(ev);
      if (ev && ev.key === PREFS_KEY) { publish(); tellFrames(); }   // T-909: the button was pressed in another tab
      if (ev && ev.key === ACKED_KEY && s.monitor && !coord.deskConnected()) ingest(s.monitor);   // acknowledged in another tab
    };
    // the first gesture anywhere unlocks audio; the sound button's own click is left to the button (it acts on what it showed)
    const unlock = (ev) => { if (!isSoundToggleEvent(ev)) enableSound(); };
    const detach = soundToggle.attach(toggleSound);
    // T-1601: the React Desk mounting / leaving re-runs the election at once (a desk tab owns sound) and reads alerts now
    const offDesk = onDeskInPage(() => { coord.tick(); if (coord.shouldPoll(document.hidden) && Date.now() - s.lastPoll >= ALERTS_POLL_MS) poll(); });
    publish();
    const onHide = () => coord.leave();
    window.addEventListener('message', onMessage);
    // T-1655 follow-up: the Desk frame's hello (and any other message) that came before this code arrived is not lost
    for (const ev of earlyMessages?.take() || []) onMessage(ev);
    window.addEventListener('focus', onFocus);
    window.addEventListener('storage', onStorage);
    window.addEventListener('pagehide', onHide);
    document.addEventListener('visibilitychange', onVisible);
    document.addEventListener('pointerdown', unlock, true);
    document.addEventListener('keydown', unlock, true);
    // T-803 RECURRING: a gesture made before hydration reached no listener; the root layout's head script kept it.
    if (window.__mmGesture) unlock(window.__mmGesture);
    // the desk frame says hello first; T-1181: skipped when a page's early request already read it
    const first = setTimeout(() => { if (!s.lastPoll && coord.shouldPoll(document.hidden)) poll(); }, firstReadDelay(startedAt, perfNow()));
    const tick = setInterval(() => {
      coord.tick();
      publish();   // T-909: the button follows the browser suspending or resuming audio
      const now = Date.now();
      if (coord.deskConnected() && s.items.length) show([]);
      // T-1399: the shell's Alert box is the one alert list on every page, the Desk too: while the Desk frame is connected
      // (it plays the sounds) the compact alerts view is still read for the box while this tab is visible (ETag, cheap)
      // the timer poll; a hidden tab polls only while the event stream is down (with push, the event above wakes it)
      const hidden = document.hidden;
      const due = (coord.shouldPoll(hidden) && (!hidden || !pushWorks())) || (coord.deskConnected() && !hidden);
      if (due && now - s.lastPoll >= (pushWorks() ? PUSH_SAFETY_MS : ALERTS_POLL_MS)) poll();
      for (const [id, rep] of s.repeats) {   // the bounded repeats of a CRITICAL event (alerts-fx repeat rule)
        if (!coord.shellPlays() || readDaySet(storage(), ACKED_KEY, today()).has(id) || s.serverAcked.has(id)) { s.repeats.delete(id); continue; }
        if (now >= rep.next && rep.plays < rep.eff.repeat.times) {
          rep.plays += 1; rep.next = now + rep.eff.repeat.every_s * 1000;   // a muted repeat is still spent
          playEffect(rep.eff, true);
        } else if (rep.plays >= rep.eff.repeat.times) s.repeats.delete(id);
      }
      // Hidden-tab title for a CRITICAL alert, only in the tab that owns sound (alerts-fx does the same on the desk).
      const crit = coord.shellPlays() && document.hidden ? s.items.filter((i) => i.severity === 'critical') : [];
      setTitleFlash(crit.length ? `(!) ${crit[0].label} · ${crit[0].contract}` : null);   // T-1607: the one title writer (tab-title.js)
    }, 1000);
    return () => {
      clearTimeout(first); clearInterval(tick); offEvents?.();
      window.removeEventListener('message', onMessage);
      window.removeEventListener('focus', onFocus);
      window.removeEventListener('storage', onStorage);
      window.removeEventListener('pagehide', onHide);
      document.removeEventListener('visibilitychange', onVisible);
      document.removeEventListener('pointerdown', unlock, true);
      document.removeEventListener('keydown', unlock, true);
      detach(); offDesk();
      coord.stop(); s.coord = null;
      setMonitorRequester(null);
      setTitleFlash(null);
    };
  }, [s, poll, ingest, show, enableSound, playEffect, publish, tellFrames, toggleSound, startedAt, earlyMessages]);

  useEffect(() => { s.coord?.setPath(pathname); }, [s, pathname]);

  const deskHere = Boolean(s.coord?.deskConnected());
  return {items: deskHere ? [] : items, readOnly, soundBlocked, announce, ack};
}
