'use client';
// T-394.3 global critical alerts (a safety feature). One hook per MIA tab:
//   - reads the Orchestrator's compact view=alerts payload: the monitorAlerts dataset (hooks/query-core: one leader tab of
//     the browser fetches it, ETag 304s; every 15 s, at the safety interval while the event stream is open). A hidden tab never polls
//     while push works: the stream's monitor_changed event wakes the tab that owns sound (review must-fix 3); only while the
//     stream is down does that hidden owner tab keep polling;
//   - applies the desk's own rules (alerts-fx.js classify / plan: CRITICAL, quiet window, flood mode, mute, the new-idea
//     chime policy) to decide the banner and the sounds;
//   - plays the siren / coins / chime ONLY when this tab owns sound (coordinator.js; T-1645: the Desk is the React Desk in
//     the page, so the shell plays its sounds too);
//   - T-909: owns the ONE sound on / off button of the app (shown in the top bar through sound-toggle.js). Its click is the
//     browser's audio gesture; on / off is saved (mia-fx-prefs); sounds play at full level.
// Read-only GETs, plus one POST /alerts/ack when the user presses Acknowledge (= seen; never offered on a read-only session).
import {setTitleFlash} from './tab-title';
import {useCallback, useEffect, useRef, useState} from 'react';
import {publishMonitor, publishMonitorAcks, publishMonitorUnchanged, setMonitorRequester} from './monitor-feed';
import {orchestratorBaseUrl} from '@/lib/backend-transport';
import {getJson} from '@/lib/get-json';
import {canonicalKey, getDataHub} from '@/lib/data-hub';
import {datasetUrl, readDataset} from '@/hooks/query-core';
import fx from './fx';
import {createShellSound} from './coordinator';
import {deskInPage, onDeskInPage} from './desk-presence';
import {tradeLinkOf} from './alert-count';
import {ACK_PATH, ACKED_KEY, ACKS_PATH, ALERTS_POLL_MS, alertsPollMs, DAY_POLICY_PATH, DISMISS_PATH, FIRED_KEY, PREFS_KEY,
  SNOOZE_PATH, ackBody, activeSnoozes, bannerItems, bannerLine, clearAllPlan, criticalAlertKeys, dismissBody, evaluate,
  isServerAlert, readDaySet, readPrefs, readReceipts, snoozeBody, soundsToPlay, stampReceipts, writeDaySet, writePrefs} from './model';
import {isSoundToggleEvent, soundToggle} from './sound-toggle';
import {LAYOUT} from '@/lib/ui-layout';
import {phoneMediaQuery} from '@/lib/ui-core/breakpoint';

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

/** The first read's delay: FIRST_READ_MS after the shell mounted the rail (`startedAt`, performance.now()), so loading this
 *  code after the first paint (T-1655) never moves the first read later; FIRST_READ_MS from now without it. */
export const FIRST_READ_MS = 1500;
export function firstReadDelay(startedAt, at) {
  return Number.isFinite(startedAt) && Number.isFinite(at) ? Math.max(0, Math.min(FIRST_READ_MS, FIRST_READ_MS - (at - startedAt))) : FIRST_READ_MS;
}
const perfNow = () => (typeof performance !== 'undefined' && performance.now ? performance.now() : NaN);

/** T-1928 (probe 30 Oct: on every page the shell read alerts, then acks, then the day policy, one after another): after
 *  the alerts answer, the acknowledgement read (it needs the alert keys) and the day's sound policy (it needs nothing from
 *  either) start together. `ids` = the alert keys to look up ([] = no acks read); `policy` = whether the policy is due.
 *  Returns the two reads in flight: {acks, policy}, each a promise of the body or null (a read not started is null). */
export function startSideReads({base, ids, policy}, read = readOrNull) {
  return {acks: ids.length ? read(`${base}${ACKS_PATH}?keys=${encodeURIComponent(ids.join(','))}`, ALERTS_POLL_MS) : null,
    policy: policy ? read(`${base}${DAY_POLICY_PATH}`, POLICY_MS) : null};
}


// T-2163: a touch phone never plays alert sounds; a phone is the one phone rule (portrait, or held sideways: 800 x 384),
// the same media query as the CSS phone blocks (lib/ui-core/breakpoint.js phoneMediaQuery from layout.json bp.phone)
export function touchPhone(win) {
  try { return win.matchMedia('(pointer: coarse)').matches && win.matchMedia(phoneMediaQuery(LAYOUT)).matches; } catch { return false; }
}

export function useGlobalAlerts(pathname, readOnly, startedAt = null) {
  const [items, setItems] = useState([]);
  const [sounds, setSounds] = useState([]);
  const [soundBlocked, setSoundBlocked] = useState(false);
  const [announce, setAnnounce] = useState('');
  const r = useRef(null);
  if (r.current === null) {
    r.current = {coord: null, monitor: null, policy: null, policyAt: 0, audio: null, budget: {}, coal: {}, ideaState: {},
      repeats: new Map(), pending: new Map(), serverAcked: new Set(), lastPoll: 0, polling: false, announced: new Set(),
      items: [], soundSequence: 0,
      // T-2037: running snoozes (id -> end ms, from the ack read or a snooze answer), ids dismissed here (hidden until
      // the next alerts read drops them), and the ack read's snooze offer (minutes, session end)
      snoozes: new Map(), dismissed: new Set(), ackMeta: {snooze_minutes: null, snooze_session_end: null}};
  }
  const s = r.current;
  const soundReady = () => Boolean(s.audio && s.audio.state === 'running');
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
    if (fresh) setAnnounce(`Critical: ${bannerLine(fresh)}`);   // announced once per new alert, not on a route change
  }, [s]);

  const recordSound = useCallback((sound, source) => {
    const at = Date.now(), id = `sound-${++s.soundSequence}`;
    const day = fx.istDayOf(at);
    const row = {id, focus: String(source.focus || source.id || ''), trade: source.trade || null, sound, label: String(source.label || 'Alert'),
      contract: String(source.contract || source.tradingsymbol || source.symbol || 'Your trade'), severity: source.severity || 'info', at};
    setSounds(current => [row, ...current.filter(item => fx.istDayOf(item.at) === day)].slice(0, 100));
  }, [s]);

  // T-909: what the top-bar button shows (on / off, and whether the browser still blocks audio)
  const publish = useCallback(() => soundToggle.set({muted: readPrefs(storage()).muted, ready: soundReady()}), [s]);
  const playEffect = useCallback((e, repeat) => {
    if (readPrefs(storage()).muted || !soundReady()) return false;
    if (!fx.soundBudget(s.budget, Date.now(), e.severity, e.dedupe)) return false;
    if (!repeat && !fx.coalesce(s.coal, Date.now(), e.sound, coalesceMs())) return false;
    const played = fx.synth(s.audio, e.sound, 1, fx.soundTimes ? fx.soundTimes(e) : 1);   // full level; 9 Oct: CRITICAL siren twice
    if (played) recordSound(e.sound, {id: e.id, focus: e.id, trade: tradeLinkOf(e), label: e.label || e.event, contract: e.tradingsymbol || e.symbol, severity: e.severity});
    return played;
  }, [s, recordSound]);

  // One payload: banner items for every tab; sounds (and the shared "already handled" ids) only in the tab that plays.
  const ingest = useCallback((monitor) => {
    if (!monitor) return;
    const store = storage(), day = today(), now = Date.now();
    const fired = readDaySet(store, FIRED_KEY, day), ackedLocal = readDaySet(store, ACKED_KEY, day);
    const acked = (id) => ackedLocal.has(id) || s.serverAcked.has(id) || (s.snoozes.get(id) || 0) > now || s.dismissed.has(id);
    const prefs = readPrefs(store);
    const received = readReceipts(store, day);   // T-2404: LATE is the delay to this browser's receipt, never to now
    const {effects, ctx} = evaluate({monitor, now, fired, acked, prefs, soundReady: soundReady(), received});
    const plays = Boolean(s.coord && s.coord.shellPlays());
    const ideas = Array.isArray(monitor.queue?.items) ? monitor.queue.items : [];
    // T-2111: only a card the server moved to Ready to take chimes (once per READY_TO_TAKE alert); primes on the first payload.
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
          && fx.soundBudget(s.budget, now, 'warn', null) && fx.coalesce(s.coal, now, 'chime', coalesceMs())
          && fx.synth(s.audio, 'chime', 1)) {
          const item = byId.get(loud[0]), payload = item?.payload || {}, contract = payload.contract || item?.contract || {};
          recordSound('chime', {id: loud[0], focus: loud[0], label: 'Ready to take',
            contract: contract.display_name || contract.tradingsymbol || item?.title || item?.symbol, severity: 'warn'});
        }
      }
      const handled = [...effects.filter((e) => e.isNew && e.visual !== 'none').map((e) => e.id), ...freshIdeas.map((id) => `idea:${id}`)];
      if (handled.length) { handled.forEach((id) => fired.add(id)); writeDaySet(store, FIRED_KEY, day, fired); }
    }
    setSoundBlocked(plays && s.pending.size > 0 && !soundReady());
    show(bannerItems(effects, monitor, now));
  }, [s, playEffect, recordSound, show]);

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
      stampReceipts(storage(), today(), monitor, Date.now());   // T-2404: when each alert first reached this browser
      // Server acknowledgements of the alerts that would show or sound (the desk may have acknowledged them), plus the
      // CRITICAL alert ids the Dashboard counts from its separate full monitor query.
      const pre = evaluate({monitor, now: Date.now(), fired: new Set(readDaySet(storage(), FIRED_KEY, today())), acked: () => false});
      const ids = [...new Set([...pre.effects.filter((e) => isServerAlert(e) && e.visual !== 'none').map((e) => e.id),
        ...criticalAlertKeys(monitor)])].filter((id) => !s.serverAcked.has(id)).slice(0, 50);
      let acksError = '';
      const policyDue = Boolean(s.coord?.shellPlays() && Date.now() - s.policyAt > POLICY_MS);
      if (policyDue) s.policyAt = Date.now();
      const side = startSideReads({base, ids, policy: policyDue});
      if (side.acks) {
        const body = await side.acks;
        if (!body) acksError = 'unavailable';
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
      if (side.policy) {
        const p = await side.policy;
        if (p && typeof p === 'object') s.policy = p;
      }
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
    const now = Date.now(), store = storage();
    const acked = readDaySet(store, ACKED_KEY, today());
    for (const [id, p] of s.pending) {   // played once if still fresh and not acknowledged (alerts-fx waitAudio rule)
      s.pending.delete(id);
      if (s.coord?.shellPlays() && now - p.at <= fx.CONFIG.fresh_seconds * 1000 && !acked.has(id) && !s.serverAcked.has(id)
        && playEffect(p.eff, false) && p.eff.repeat) s.repeats.set(id, {eff: p.eff, plays: 1, next: now + p.eff.repeat.every_s * 1000});
    }
    setSoundBlocked(false);
  }, [s, playEffect, publish]);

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
    // looked broken. One short chime confirms it (only when the browser allows audio and sound is on).
    if (soundReady() && !readPrefs(storage()).muted) fx.synth(s.audio, 'chime', 1);
  }, [s, enableSound, publish]);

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

  // T-2037: Snooze (5 / 15 min, or until the session ends: the server reads market_schedule). Shown as snoozed once the
  // server answered with its end time; a refusal (a CRITICAL alert, no session open) leaves the alert where it was.
  const snooze = useCallback(async (item, minutes) => {
    if (readOnly !== false || !isServerAlert(item)) return false;
    try {
      const res = await fetch(`${orchestratorBaseUrl()}${SNOOZE_PATH}`, {method: 'POST', headers: {'content-type': 'application/json'},
        body: JSON.stringify(snoozeBody(item, minutes))});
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
      const res = await fetch(`${orchestratorBaseUrl()}${DISMISS_PATH}`, {method: 'POST', headers: {'content-type': 'application/json'},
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
      deskInPage,   // T-1601: the React Desk in this page: a desk tab in the election; the shell plays the Desk's sounds itself
      id: `s-${Math.random().toString(36).slice(2, 10)}${Date.now().toString(36)}`,
    });
    s.coord = coord;
    coord.start();
    // T-1181: a subscriber's early read (the Dashboard opening with no answer from the last interval); never a second loop
    setMonitorRequester(() => { if (coord.shouldPoll(document.hidden) && Date.now() - s.lastPoll >= ALERTS_POLL_MS) poll(); });
    if (document.hasFocus && document.hasFocus()) coord.focus();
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
      if (coord.shouldPoll(document.hidden)) poll();
    });
    const onStorage = (ev) => {
      coord.onStorage(ev);
      if (ev && ev.key === PREFS_KEY) publish();   // T-909: the button was pressed in another tab
      if (ev && ev.key === ACKED_KEY && s.monitor) ingest(s.monitor);   // acknowledged in another tab
    };
    // Unlock after the target's click handler: unlocking on pointerdown can rerender the rail before its first button click.
    const unlock = (ev) => { if (ev.isTrusted && !isSoundToggleEvent(ev)) enableSound(); };
    const detach = soundToggle.attach(toggleSound);
    // T-1601: the React Desk mounting / leaving re-runs the election at once (a desk tab owns sound) and reads alerts now
    const offDesk = onDeskInPage(() => { coord.tick(); if (coord.shouldPoll(document.hidden) && Date.now() - s.lastPoll >= ALERTS_POLL_MS) poll(); });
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
    // T-1181: skipped when a page's early request already read it
    const first = setTimeout(() => { if (!s.lastPoll && coord.shouldPoll(document.hidden)) poll(); }, firstReadDelay(startedAt, perfNow()));
    const tick = setInterval(() => {
      coord.tick();
      publish();   // T-909: the button follows the browser suspending or resuming audio
      const now = Date.now();
      // T-1399: the shell's Alert box is the one alert list on every page, the Desk too. The timer poll; a hidden tab
      // polls only while the event stream is down (with push, the event above wakes it)
      const hidden = document.hidden;
      const due = coord.shouldPoll(hidden) && (!hidden || !pushWorks());
      if (due && now - s.lastPoll >= alertsPollMs(pushWorks())) poll();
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
      window.removeEventListener('focus', onFocus);
      window.removeEventListener('storage', onStorage);
      window.removeEventListener('pagehide', onHide);
      document.removeEventListener('visibilitychange', onVisible);
      document.removeEventListener('click', unlock);
      document.removeEventListener('keydown', unlock);
      detach(); offDesk();
      coord.stop(); s.coord = null;
      setMonitorRequester(null);
      setTitleFlash(null);
    };
  }, [s, poll, ingest, show, enableSound, playEffect, publish, toggleSound, startedAt]);

  useEffect(() => { s.coord?.setPath(pathname); }, [s, pathname]);

  return {items, readOnly, soundBlocked, announce, ack, snooze, dismiss, sounds};
}
