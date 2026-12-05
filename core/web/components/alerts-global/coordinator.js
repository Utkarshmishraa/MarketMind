// T-394.3 sound ownership, the core shell's side (docs/designs/T-394-app-shell.md §5, ux review must-fix 3).
// Every core tab takes part in the alerts-fx election on this origin (localStorage records + 'storage' events); the owner
// tab plays the sounds (the shell itself plays them; the old Desk's framed hello / verdict messages and its desk-tab
// priority are deleted). No DOM in here: the hook passes the window pieces in (unit-tested).
import fx from './fx';

/**
 * env = {storage, now, id, onChange(owner), isPhone(), audioReady()}.
 * T-909: the shell's top-bar button owns the sound preference.
 */
export function createShellSound(env = {}) {
  const now = env.now || (() => Date.now());
  let focusedAt = 0, beatAt = 0, audioFlag = false;
  const audioRuns = () => Boolean(env.audioReady?.());   // T-3111: a tab that can sound outranks one that cannot
  const owner = fx.createSoundOwner({storage: env.storage, id: env.id, now, focusedAt: 0, onChange: (o) => env.onChange?.(o)});
  function sync() { beatAt = now(); audioFlag = audioRuns(); owner.update({focusedAt, audio: audioFlag}); }

  return {
    get id() { return owner.id; },
    start() { sync(); },
    setPath() { sync(); },
    focus(at) { focusedAt = Number.isFinite(at) ? at : now(); sync(); },
    /** Called every second by the hook: heartbeat, and the election again when the audio changed. */
    tick() {
      if (audioRuns() !== audioFlag) { sync(); return; }
      if (now() - beatAt >= fx.OWNER_BEAT_MS) { beatAt = now(); owner.beat(); }
    },
    onStorage(ev) { owner.onStorage(ev); },
    isOwner: () => owner.isOwner(),
    /** This tab plays sound: it owns sound. T-394 §7: the phone never sounds (a read-only companion); its banner still shows. */
    shellPlays: () => !env.isPhone?.() && owner.isOwner(),
    /** Every tab reads the alerts while visible; while hidden only the owner keeps reading. */
    shouldPoll: (hidden) => !hidden || owner.isOwner(),
    leave: () => owner.leave(),
    stop: () => owner.stop(),
  };
}
