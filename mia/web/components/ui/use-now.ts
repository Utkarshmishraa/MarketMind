'use client';
// T-1398: one shared clock for ages in the layout components (KPI ages, card ages, the header clock). One 1 s interval
// for the whole app, started on the first subscriber; null on the server and before mount, so the first paint never
// shows an age computed from the server's clock (no hydration mismatch). Tests fix it with page.clock.
import {useSyncExternalStore} from 'react';
import {AGE_TICK_MS} from '@/lib/ui-core/age.js';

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
