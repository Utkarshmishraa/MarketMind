// T-394.3 sound ownership, the MIA shell's side (docs/designs/T-394-app-shell.md §5, ux review must-fix 3).
// Every MIA tab takes part in the alerts-fx election on this origin (localStorage records + 'storage' events); the owner
// tab plays the sounds. T-1601 / T-1645: the Desk is the React Desk drawn in the page (desk-presence.js; the old framed
// Desk and its hello / verdict messages are deleted): a tab that shows it is a desk tab, which owns sound before any other
// tab, and the shell itself plays its sounds. No DOM in here: the hook passes the window pieces in (unit-tested).
import fx from './fx';

/**
 * env = {storage, now, id, onChange(owner), deskInPage(), isPhone(), audioReady()}.
 * T-909: the shell's top-bar button owns the sound preference.
 */
export function createShellSound(env = {}) {
  const now = env.now || (() => Date.now());
  let focusedAt = 0, beatAt = 0, deskFlag = false, audioFlag = false;
  const deskTab = () => Boolean(env.deskInPage?.());
  const audioRuns = () => Boolean(env.audioReady?.());   // T-3111: a tab that can sound outranks one that cannot
  const owner = fx.createSoundOwner({storage: env.storage, id: env.id, now, focusedAt: 0, onChange: (o) => env.onChange?.(o)});
  function sync() { beatAt = now(); deskFlag = deskTab(); audioFlag = audioRuns(); owner.update({desk: deskFlag, focusedAt, audio: audioFlag}); }

  return {
    get id() { return owner.id; },
    start() { sync(); },
    setPath() { sync(); },
    focus(at) { focusedAt = Number.isFinite(at) ? at : now(); sync(); },
    /** Called every second by the hook: heartbeat, and the election again when the Desk came or went or the audio changed. */
    tick() {
      if (deskTab() !== deskFlag || audioRuns() !== audioFlag) { sync(); return; }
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
