// T-1655 follow-up (T-909 gate failure, 24 Oct): the shell hook (./useGlobalAlerts.js) now arrives after the first paint, so
// the framed Desk's first window messages (its {mm: 'desk-hello'}, its 'shell-audio?' question, a 'desk-gesture') could land
// before any listener and were lost: the shell never learned of the frame, never sent its sound-owner verdict, and the Desk
// waited for the next hello (or, under a frozen clock, forever). The eager half (./GlobalAlerts.jsx) keeps them here from
// its mount; the hook replays them through its own handler once it listens. Only the latest message of each kind is kept,
// and keeping stops at the first take, so a later re-mount of the hook replays the same early messages. No DOM, no imports.
export function createEarlyMessages() {
  const kept = new Map();
  let keeping = true;
  return {
    /** A window 'message' event before the hook listens. Its own handler checks origin and source on replay. */
    keep(ev) {
      const mm = ev && ev.data && ev.data.mm;
      if (!keeping || typeof mm !== 'string') return;
      kept.delete(mm);   // the latest of each kind, in arrival order
      kept.set(mm, ev);
    },
    /** The kept messages in arrival order; nothing is kept after this (the hook listens from now on). */
    take() {
      keeping = false;
      return [...kept.values()];
    },
  };
}
