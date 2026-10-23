'use client';
// T-1398: THE clock of the app (owner 24 Oct: one copy; the Dashboard's and hooks/useNow's are folded in here): one 1 s
// interval for the whole app, started on the first subscriber; null on the server and before mount, so the first paint
// never shows an age computed from the server's clock (no hydration mismatch). It stops telling while the tab is hidden
// and tells once when it is visible again. Tests fix it with page.clock.
import {useSyncExternalStore} from 'react';
import {AGE_TICK_MS} from '@/lib/ui-core/age.js';

let now: number | null = null;
let timer: ReturnType<typeof setInterval> | null = null;
const listeners = new Set<() => void>();

const hidden = () => typeof document !== 'undefined' && document.hidden;
const tell = () => { if (hidden()) return; now = Date.now(); listeners.forEach((l) => l()); };

function subscribe(listener: () => void) {
  listeners.add(listener);
  if (!timer && typeof window !== 'undefined') {
    now = Date.now();
    timer = setInterval(tell, 1000);
    document.addEventListener('visibilitychange', tell);
  }
  return () => {
    listeners.delete(listener);
    if (!listeners.size && timer) { clearInterval(timer); timer = null; document.removeEventListener('visibilitychange', tell); }
  };
}

/** Epoch ms, re-read every second; null before mount. */
export function useNow(): number | null {
  // the first client snapshot is read at once (before paint), so ages never appear a frame late and shift their row
  return useSyncExternalStore(subscribe, () => { if (now === null) now = Date.now(); return now; }, () => null);
}

// T-1445: the clock for AGES (cards, KPIs): the same wall time floored to the minute, notified only when the minute
// changes, so an age chip can change at most once a minute and a fresh value never ticks (lib/ui-core/age.js AGE_TICK_MS).
let minute: number | null = null;
let minuteTimer: ReturnType<typeof setInterval> | null = null;
const minuteListeners = new Set<() => void>();
const floorMinute = () => Math.floor(Date.now() / AGE_TICK_MS) * AGE_TICK_MS;

function subscribeMinute(listener: () => void) {
  minuteListeners.add(listener);
  if (!minuteTimer && typeof window !== 'undefined') {
    minute = floorMinute();
    minuteTimer = setInterval(() => {
      const next = floorMinute();
      if (next !== minute) { minute = next; minuteListeners.forEach((l) => l()); }
    }, 5000);
  }
  return () => {
    minuteListeners.delete(listener);
    if (!minuteListeners.size && minuteTimer) { clearInterval(minuteTimer); minuteTimer = null; }
  };
}

/** Epoch ms floored to the minute, for ages; null before mount. */
export function useAgeNow(): number | null {
  return useSyncExternalStore(subscribeMinute, () => { if (minute === null) minute = floorMinute(); return minute; }, () => null);
}
