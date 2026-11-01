'use client';
// T-1269: the shell publishes its ETag-backed /monitor answer and acknowledgement state. T-2592: that answer is the tab's
// one /monitor read (view=alerts, or view=desk on a Desk tab; hooks/query-core DATASETS.monitor is the same request).
// Shape: {data, error, at} plus {acks} = {acks: [{key, acked}]} for the alert keys the shell looked up.
import {useSyncExternalStore} from 'react';

const EMPTY = Object.freeze({data: null, error: '', at: null, acks: null, acksError: ''});
let state = EMPTY;
const listeners = new Set();

/** The shell publishes a fresh alerts payload ({data, acks}) or a failure ({error}); a failure keeps the last data. */
export function publishMonitor(next) {
  if (next && next.data) {
    state = {data: next.data, error: '', at: Number.isFinite(next.at) ? next.at : Date.now(),
      acks: next.acks ?? state.acks, acksError: next.acksError || ''};
  } else {
    state = {...state, error: (next && next.error) || 'unavailable'};
  }
  listeners.forEach((l) => l());
}

/** Refresh acknowledgement state after an ETag 304 without making the alert payload appear newer. */
export function publishMonitorAcks({acks, acksError = ''} = {}) {
  state = {...state, acks: acks ?? state.acks, acksError};
  listeners.forEach((l) => l());
}

/** A 304 confirms the cached alerts remain current, but keeps their original fetched-at time. */
export function publishMonitorUnchanged() {
  state = {...state, error: ''};
  listeners.forEach((l) => l());
}

/** Test helper: back to the empty state. */
export function resetMonitorFeed() { state = EMPTY; listeners.forEach((l) => l()); }

/** The current answer (tests, and code outside React). */
export const monitorFeedSnapshot = () => state;

const subscribe = (l) => { listeners.add(l); return () => listeners.delete(l); };
export function useMonitorFeed() {
  return useSyncExternalStore(subscribe, monitorFeedSnapshot, () => EMPTY);
}
