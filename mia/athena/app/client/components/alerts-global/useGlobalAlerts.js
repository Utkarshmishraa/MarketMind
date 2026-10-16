'use client';
// T-394.3 global critical alerts (shell v1 and v2, no switch: a safety feature). One hook per Athena tab:
//   - reads the Orchestrator /monitor payload the desk already polls (every 15 s; through this origin's proxy). It does NOT
//     read it while this tab shows the desk frame (the frame polls it and shows its own banner), and while the tab is hidden
//     only the tab that owns sound keeps reading (review must-fix 3); every other hidden tab pauses;
//   - applies the desk's own rules (alerts-fx.js classify / plan: CRITICAL, quiet window, flood mode, mute, the new-idea
//     chime policy) to decide the banner and the sounds;
//   - plays the siren / coins / chime ONLY when this tab owns sound and no desk frame plays for it (coordinator.js).
// Read-only GETs, plus one POST /alerts/ack when the user presses Acknowledge (= seen; never offered on a read-only session).
import {useCallback, useEffect, useRef, useState} from 'react';
import {orchestratorBaseUrl, orchestratorDashboardUrl} from '@/lib/backend-transport';
import fx from './fx';
import {createShellSound} from './coordinator';
import {ACK_PATH, ACKED_KEY, ACKS_PATH, ALERTS_POLL_MS, DAY_POLICY_PATH, FIRED_KEY, MONITOR_PATH, PREFS_KEY, ackBody, bannerItems,
  bannerLine, evaluate, readDaySet, readPrefs, soundsToPlay, writeDaySet} from './model';

const POLICY_MS = 300000;
const storage = () => { try { return window.localStorage; } catch { return null; } };
const today = () => fx.istDayOf(Date.now());
const coalesceMs = () => (Number.isFinite(Number(fx.CONFIG.sound.coalesce_ms)) ? Number(fx.CONFIG.sound.coalesce_ms) : fx.COALESCE_MS);

async function getJson(url, ms = 8000) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), ms);
  try {
    const r = await fetch(url, {cache: 'no-store', headers: {Accept: 'application/json'}, signal: controller.signal});
    if (!r.ok) return null;
    return await r.json().catch(() => null);
  } catch { return null; } finally { clearTimeout(timer); }
}

function dashboardOrigin() {
  try { return new URL(orchestratorDashboardUrl(window.location), window.location.href).origin; } catch { return null; }
}

/**
 * T-803 RECURRING: a framed Desk's request to this shell's audio, or null. {kind: 'state'} for {mm: 'shell-audio?'};
 * {kind: 'play', name, volume, times} for {mm: 'shell-play'} with a known tone, volume 0..1 and 1-3 plays. Only from a
 * child frame (never this window) of an allowed origin. Pure.
 */
export function deskAudioRequest(ev, win, allowed, tones) {
  const d = ev && ev.data;
  if (!d || d.v !== 1 || !ev.source || ev.source === win || !allowed || !allowed.has(ev.origin)) return null;
  if (d.mm === 'shell-audio?') return {kind: 'state'};
  if (d.mm !== 'shell-play' || typeof d.name !== 'string' || !tones || !Object.prototype.hasOwnProperty.call(tones, d.name)) return null;
  const volume = Number(d.volume), times = Math.floor(Number(d.times) || 1);
  if (!Number.isFinite(volume)) return null;
  return {kind: 'play', name: d.name, volume: Math.max(0, Math.min(1, volume)), times: Math.max(1, Math.min(3, times))};
}

export function useGlobalAlerts(pathname) {
  const [items, setItems] = useState([]);
  const [readOnly, setReadOnly] = useState(undefined);
  const [soundBlocked, setSoundBlocked] = useState(false);
  const [announce, setAnnounce] = useState('');
  const r = useRef(null);
  if (r.current === null) {
    r.current = {coord: null, monitor: null, policy: null, policyAt: 0, audio: null, budget: {}, coal: {}, ideaState: {},
      repeats: new Map(), pending: new Map(), serverAcked: new Set(), lastPoll: 0, polling: false, announced: new Set(),
      savedTitle: null, items: []};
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

  const playEffect = useCallback((e, repeat) => {
    const prefs = readPrefs(storage());
    if (prefs.muted || prefs.volume <= 0 || !soundReady()) return false;
    if (!fx.soundBudget(s.budget, Date.now(), e.severity, e.dedupe)) return false;
    if (!repeat && !fx.coalesce(s.coal, Date.now(), e.sound, coalesceMs())) return false;
    return fx.synth(s.audio, e.sound, prefs.volume, fx.soundTimes ? fx.soundTimes(e) : 1);   // 9 Oct: CRITICAL siren twice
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
    const freshIdeas = fx.newIdeaIds(ideas, s.ideaState).filter((id) => !fired.has(`idea:${id}`));   // primes on the first payload
    if (plays) {
      for (const e of soundsToPlay(effects)) {
        if (!soundReady()) { s.pending.set(e.id, {eff: e, at: now}); continue; }
        if (playEffect(e, false) && e.repeat) s.repeats.set(e.id, {eff: e, plays: 1, next: now + e.repeat.every_s * 1000});
      }
      if (freshIdeas.length) {
        const byId = new Map(ideas.map((i) => [String(i && i.event_id), i]));
        const loud = freshIdeas.filter((id) => fx.newIdeaSound(byId.get(id), s.policy, now).sound);
        if (loud.length && fx.chimeAllowed(ctx) && soundReady() && !(prefs.muted || prefs.volume <= 0)
          && fx.soundBudget(s.budget, now, 'warn', null) && fx.coalesce(s.coal, now, 'chime', coalesceMs())) fx.synth(s.audio, 'chime', prefs.volume);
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
      const monitor = await getJson(`${base}${MONITOR_PATH}`);
      if (!monitor) return;   // keep the last payload: nothing is inferred
      // Server acknowledgements of the alerts that would show or sound (the desk may have acknowledged them).
      const pre = evaluate({monitor, now: Date.now(), fired: new Set(readDaySet(storage(), FIRED_KEY, today())), acked: () => false});
      const ids = pre.effects.filter((e) => e.source === 'alert' && e.visual !== 'none' && !s.serverAcked.has(e.id)).map((e) => e.id).slice(0, 50);
      if (ids.length) {
        const body = await getJson(`${base}${ACKS_PATH}?keys=${encodeURIComponent(ids.join(','))}`);
        (body?.acks || []).forEach((a) => { if (a && a.acked) s.serverAcked.add(String(a.key)); });
      }
      if (s.coord?.shellPlays() && Date.now() - s.policyAt > POLICY_MS) {
        s.policyAt = Date.now();
        const p = await getJson(`${base}${DAY_POLICY_PATH}`);
        if (p && typeof p === 'object') s.policy = p;
      }
      s.monitor = monitor;
      if (s.coord?.deskConnected()) return;   // the desk frame took over while this was loading
      ingest(monitor);
    } finally { s.polling = false; }
  }, [s, ingest]);

  const enableSound = useCallback(async () => {
    try {
      if (!s.audio) { const Ctx = window.AudioContext || window.webkitAudioContext; if (Ctx) s.audio = new Ctx(); }
      if (s.audio && s.audio.state !== 'running' && s.audio.resume) await s.audio.resume();
    } catch { /* needs a user gesture; retried on the next one */ }
    if (!soundReady()) return;
    const now = Date.now(), store = storage();
    const acked = readDaySet(store, ACKED_KEY, today());
    for (const [id, p] of s.pending) {   // played once if still fresh and not acknowledged (alerts-fx waitAudio rule)
      s.pending.delete(id);
      if (s.coord?.shellPlays() && now - p.at <= fx.CONFIG.fresh_seconds * 1000 && !acked.has(id) && !s.serverAcked.has(id)
        && playEffect(p.eff, false) && p.eff.repeat) s.repeats.set(id, {eff: p.eff, plays: 1, next: now + p.eff.repeat.every_s * 1000});
    }
    setSoundBlocked(false);
  }, [s, playEffect]);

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
      id: `s-${Math.random().toString(36).slice(2, 10)}${Date.now().toString(36)}`,
      post: (target, msg, origin) => target.postMessage(msg, origin),
      originAllowed: (o) => allowed.has(o),
      onPrefs: (p) => { try { storage()?.setItem(PREFS_KEY, JSON.stringify({muted: p.muted === true, volume: Number(p.volume)})); } catch { /* blocked */ } },
      onFired: (ids) => { const store = storage(), day = today(), set = readDaySet(store, FIRED_KEY, day); ids.forEach((id) => set.add(id)); writeDaySet(store, FIRED_KEY, day, set); },
    });
    s.coord = coord;
    coord.start();
    if (document.hasFocus && document.hasFocus()) coord.focus();
    const onMessage = (ev) => {
      // T-803 RECURRING: the framed Desk plays through this AudioContext (it lives for the app session; the frame's
      // own needs a new gesture on every visit). Only from a same-origin / desk-origin frame, only known tones.
      const ask = deskAudioRequest(ev, window, allowed, fx.TONES);
      if (ask) {
        if (ask.kind === 'state') ev.source.postMessage({mm: 'shell-audio', v: 1, running: soundReady()}, ev.origin);
        else if (soundReady()) fx.synth(s.audio, ask.name, ask.volume, ask.times);
        return;
      }
      if (coord.handleMessage(ev) && coord.deskConnected() && s.items.length) show([]);
    };
    const onFocus = () => coord.focus();
    const onVisible = () => {
      if (document.hidden) return;
      coord.focus();
      if (coord.shouldPoll(false)) poll();
      getJson('/api/shell/context').then((b) => setReadOnly(b ? b.readOnly === true : undefined));
    };
    const onStorage = (ev) => {
      coord.onStorage(ev);
      if (ev && ev.key === ACKED_KEY && s.monitor && !coord.deskConnected()) ingest(s.monitor);   // acknowledged in another tab
    };
    const unlock = () => { enableSound(); };
    const onHide = () => coord.leave();
    window.addEventListener('message', onMessage);
    window.addEventListener('focus', onFocus);
    window.addEventListener('storage', onStorage);
    window.addEventListener('pagehide', onHide);
    document.addEventListener('visibilitychange', onVisible);
    document.addEventListener('pointerdown', unlock, true);
    document.addEventListener('keydown', unlock, true);
    getJson('/api/shell/context').then((b) => setReadOnly(b ? b.readOnly === true : undefined));
    const first = setTimeout(() => { if (coord.shouldPoll(document.hidden)) poll(); }, 1500);   // the desk frame says hello first
    const tick = setInterval(() => {
      coord.tick();
      const now = Date.now();
      if (coord.deskConnected()) { if (s.items.length) show([]); }
      else if (coord.shouldPoll(document.hidden) && now - s.lastPoll >= ALERTS_POLL_MS) poll();
      for (const [id, rep] of s.repeats) {   // the bounded repeats of a CRITICAL event (alerts-fx repeat rule)
        if (!coord.shellPlays() || readDaySet(storage(), ACKED_KEY, today()).has(id) || s.serverAcked.has(id)) { s.repeats.delete(id); continue; }
        if (now >= rep.next && rep.plays < rep.eff.repeat.times) {
          rep.plays += 1; rep.next = now + rep.eff.repeat.every_s * 1000;   // a muted repeat is still spent
          playEffect(rep.eff, true);
        } else if (rep.plays >= rep.eff.repeat.times) s.repeats.delete(id);
      }
      // Hidden-tab title for a CRITICAL alert, only in the tab that owns sound (alerts-fx does the same on the desk).
      const crit = coord.shellPlays() && document.hidden ? s.items.filter((i) => i.severity === 'critical') : [];
      if (crit.length) {
        if (s.savedTitle === null) s.savedTitle = document.title;
        document.title = `(!) ${crit[0].label} · ${crit[0].contract}`;
      } else if (s.savedTitle !== null) { document.title = s.savedTitle; s.savedTitle = null; }
    }, 1000);
    return () => {
      clearTimeout(first); clearInterval(tick);
      window.removeEventListener('message', onMessage);
      window.removeEventListener('focus', onFocus);
      window.removeEventListener('storage', onStorage);
      window.removeEventListener('pagehide', onHide);
      document.removeEventListener('visibilitychange', onVisible);
      document.removeEventListener('pointerdown', unlock, true);
      document.removeEventListener('keydown', unlock, true);
      coord.stop(); s.coord = null;
      if (s.savedTitle !== null) { document.title = s.savedTitle; s.savedTitle = null; }
    };
  }, [s, poll, ingest, show, enableSound, playEffect]);

  useEffect(() => { s.coord?.setPath(pathname); }, [s, pathname]);

  const deskHere = Boolean(s.coord?.deskConnected());
  return {items: deskHere ? [] : items, readOnly, soundBlocked, announce, ack, enableSound};
}
