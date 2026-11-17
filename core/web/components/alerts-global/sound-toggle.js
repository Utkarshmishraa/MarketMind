// T-909 (owner 17 Oct: "sound button should be moved on top of the ui so it stays on all the pages, just the button so
// sound volume control is not needed"): the link between the ONE sound on / off button in the shell's top bar (Strip) and
// useGlobalAlerts, which owns the app's AudioContext, the saved on / off (mia-fx-prefs).
// No DOM, no React state of its own: a tiny store the hook publishes into and the button reads (useSyncExternalStore).
import {useSyncExternalStore} from 'react';
import fx from './fx';

// The server render and the first client render: sound on, audio not yet unlocked (a fresh page always starts blocked
// until one click), so the button keeps its size when the saved state arrives (the labels share one reserved width).
const INITIAL = Object.freeze({muted: false, ready: false, attached: false});

export function createSoundToggle() {
  let snap = INITIAL, handler = null, sampler = null;
  const subs = new Set();
  const emit = () => subs.forEach((f) => f());
  return {
    get: () => snap,
    /** The hook's current state: {muted, ready}. A no-op when nothing changed (it is called every second). */
    set({muted, ready}) {
      const next = {muted: muted === true, ready: ready === true, attached: handler !== null};
      if (next.muted === snap.muted && next.ready === snap.ready && next.attached === snap.attached) return;
      snap = Object.freeze(next); emit();
    },
    subscribe(f) { subs.add(f); return () => subs.delete(f); },
    /** The hook's click handler and (T-3832) its "Play a sample" handler (family -> played); returns the detach function. */
    attach(fn, sample = null) {
      handler = fn; sampler = sample;
      return () => { if (handler === fn) { handler = null; sampler = null; snap = Object.freeze({...snap, attached: false}); emit(); } };
    },
    click() { return handler ? handler() : undefined; },
    /** T-3832: play one family's sample through the app's one audio (false while the shell's alerts are not loaded). */
    sample(family) { return sampler ? sampler(family) : Promise.resolve(false); },
  };
}

export const soundToggle = createSoundToggle();

/** A pointer / key event on the sound button: the page-wide audio unlock leaves it to the button. */
export const isSoundToggleEvent = (ev) => Boolean(ev?.target?.closest?.('[data-sound-toggle]'));

/** What the top-bar button shows: state 'on' | 'off' | 'blocked', its text, tooltip and pressed (alerts-fx soundButton). */
export function useSoundToggle(store = soundToggle) {
  const snap = useSyncExternalStore(store.subscribe, store.get, () => INITIAL);
  return {...fx.soundButton(snap), attached: snap.attached, onClick: () => store.click()};
}
