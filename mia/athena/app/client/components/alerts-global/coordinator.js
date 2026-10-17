// T-394.3 sound ownership, the Athena shell's side (docs/designs/T-394-app-shell.md §5, ux review must-fix 3).
// Every Athena tab takes part in the alerts-fx election on this origin (localStorage records + 'storage' events). A tab that
// shows the desk (/orchestrator with the desk frame saying hello) is a desk record and lets its FRAME play: the shell sends
// the frame {mm: 'sound-owner', owner, tabId, focusedAt} and the frame also checks the election among the desks of its own
// origin (a stand-alone :8001 desk tab). No DOM in here: the hook passes the window pieces in (unit-tested).
import fx from './fx';

const TELL_EVERY_MS = 5000;
// On the desk page the shell waits this long for the frame's hello before it reads alerts or plays itself (no double beep while
// the frame loads; a frame that never says hello, e.g. an older desk, leaves the shell in charge after the wait).
export const DESK_WAIT_MS = 10000;

/**
 * env = {storage, now, id, post(target, message, origin), originAllowed(origin), onFired(ids), onChange(owner)}.
 * T-909: the desk no longer sends its sound preference; the shell's top-bar button owns it.
 */
export function createShellSound(env = {}) {
  const now = env.now || (() => Date.now());
  let path = '', desk = null, focusedAt = 0, toldAt = 0, beatAt = 0, deskSince = 0, deskFlag = false;
  const deskConnected = () => Boolean(path === '/orchestrator' && desk && now() - desk.at <= fx.DESK_STALE_MS);
  const deskPending = () => path === '/orchestrator' && !deskConnected() && now() - deskSince < DESK_WAIT_MS;
  const deskTab = () => deskConnected() || deskPending();
  function tell() {
    if (!deskConnected()) return;
    toldAt = now();
    try { env.post?.(desk.source, {mm: 'sound-owner', v: 1, owner: owner.isOwner(), tabId: owner.id, focusedAt}, desk.origin); } catch { /* frame gone */ }
  }
  const owner = fx.createSoundOwner({storage: env.storage, id: env.id, now, focusedAt: 0,
    onChange: (o) => { tell(); env.onChange?.(o); }});
  function sync() { beatAt = now(); deskFlag = deskTab(); owner.update({desk: deskFlag, focusedAt}); tell(); }

  return {
    get id() { return owner.id; },
    start() { sync(); },
    setPath(p) {
      const next = String(p || '');
      if (next === '/orchestrator' && path !== next) deskSince = now();
      path = next;
      if (path !== '/orchestrator') desk = null;
      sync();
    },
    focus(at) { focusedAt = Number.isFinite(at) ? at : now(); sync(); },
    /** A window 'message' event. Only {mm: 'desk-hello'} from an allowed origin (this one or the desk's) counts. */
    handleMessage(ev) {
      const d = ev && ev.data;
      if (!d || d.mm !== 'desk-hello' || !ev.source || !(env.originAllowed ? env.originAllowed(ev.origin) : false)) return false;
      const changed = !deskConnected() || desk.source !== ev.source;
      desk = {source: ev.source, origin: ev.origin && ev.origin !== 'null' ? ev.origin : '*', at: now()};
      if (Array.isArray(d.fired)) env.onFired?.(d.fired.map(String).slice(-200));
      if (d.focused) focusedAt = now();
      if (changed || d.focused) sync(); else tell();
      return true;
    },
    /** Called every second by the hook: heartbeat, desk frame expiry and a periodic verdict to the frame. */
    tick() {
      const t = now();
      if (desk && !deskConnected()) { desk = null; sync(); return; }
      if (deskTab() !== deskFlag) { sync(); return; }   // the wait for the frame is over
      if (t - beatAt >= fx.OWNER_BEAT_MS) { beatAt = t; owner.beat(); }
      if (deskConnected() && t - toldAt >= TELL_EVERY_MS) tell();
    },
    onStorage(ev) { owner.onStorage(ev); },
    isOwner: () => owner.isOwner(),
    deskConnected, deskPending,
    /** This shell plays sound itself: it owns sound and no desk frame plays for this tab. */
    // T-394 §7: the phone never sounds (it is a read-only companion); the banner still shows there.
    shellPlays: () => !env.isPhone?.() && owner.isOwner() && !deskTab(),
    /** The shell reads /monitor unless the desk frame does; while hidden only the owner keeps reading. */
    shouldPoll: (hidden) => !deskTab() && (!hidden || owner.isOwner()),
    leave: () => owner.leave(),
    stop: () => owner.stop(),
  };
}
