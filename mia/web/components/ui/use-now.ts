'use client';
// T-1398: one shared clock for ages in the layout components (KPI ages, card ages, the header clock). One 1 s interval
// for the whole app, started on the first subscriber; null on the server and before mount, so the first paint never
// shows an age computed from the server's clock (no hydration mismatch). Tests fix it with page.clock.
import {useSyncExternalStore} from 'react';

let now: number | null = null;
let timer: ReturnType<typeof setInterval> | null = null;
const listeners = new Set<() => void>();

function subscribe(listener: () => void) {
  listeners.add(listener);
  if (!timer && typeof window !== 'undefined') {
    now = Date.now();
    timer = setInterval(() => { now = Date.now(); listeners.forEach((l) => l()); }, 1000);
  }
  return () => {
    listeners.delete(listener);
    if (!listeners.size && timer) { clearInterval(timer); timer = null; }
  };
}

/** Epoch ms, re-read every second; null before mount. */
export function useNow(): number | null {
  // the first client snapshot is read at once (before paint), so ages never appear a frame late and shift their row
  return useSyncExternalStore(subscribe, () => { if (now === null) now = Date.now(); return now; }, () => null);
}
