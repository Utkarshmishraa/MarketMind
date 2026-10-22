'use client';
import {useSyncExternalStore} from 'react';

let now: number | null = null;
let timer: ReturnType<typeof setInterval> | null = null;
const listeners = new Set<() => void>();
function subscribe(listener: () => void) {
  listeners.add(listener);
  now = Date.now();
  if (!timer) timer = setInterval(() => {now = Date.now(); listeners.forEach(update => update());}, 1000);
  return () => {listeners.delete(listener); if (!listeners.size && timer) {clearInterval(timer); timer = null;}};
}
export function useNow() {return useSyncExternalStore(subscribe, () => now, () => null);}
