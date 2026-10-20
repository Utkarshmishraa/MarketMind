'use client';
// T-1141 (owner 20 Oct: "alerts - direct navigation to incoming alerts from any page" in the top bar): the ONE count of
// unacknowledged banner alerts, published by useGlobalAlerts (which already owns them) and read by the top bar's Alerts
// button. No second poll and no second copy of the alert rules.
import {useSyncExternalStore} from 'react';

let count = 0;
const listeners = new Set();
export function publishAlertCount(n) {
  const next = Number.isFinite(n) && n > 0 ? n : 0;
  if (next === count) return;
  count = next;
  listeners.forEach(l => l());
}
const subscribe = l => { listeners.add(l); return () => listeners.delete(l); };
export function useAlertCount() {
  return useSyncExternalStore(subscribe, () => count, () => 0);
}
