'use client';
// T-1181 (one /monitor poll per browser tab): the shell's global-alerts poll (useGlobalAlerts, every 15 s, paused while the
// tab is hidden unless it owns sound) is the ONE reader of GET /monitor and GET /alerts/acks in an MIA tab. It publishes
// each answer here; a page that needs the same payload (the Dashboard) subscribes instead of polling it again.
// Shape matches usePoll: {data, error, at} plus {acks} = {acks: [{key, acked}]} for the alert keys the shell looked up.
import {useSyncExternalStore} from 'react';

const EMPTY = Object.freeze({data: null, error: '', at: null, acks: null, acksError: ''});
let state = EMPTY;
const listeners = new Set();
let requester = null;

/** The shell publishes a fresh payload ({data, acks}) or a failure ({error}); a failure keeps the last data. */
export function publishMonitor(next) {
  if (next && next.data) {
    state = {data: next.data, error: '', at: Number.isFinite(next.at) ? next.at : Date.now(),
      acks: next.acks ?? state.acks, acksError: next.acksError || ''};
  } else {
    state = {...state, error: (next && next.error) || 'unavailable'};
  }
  listeners.forEach((l) => l());
}

/** The shell registers its poll so a subscriber can ask for an early read (e.g. when the page first opens). */
export function setMonitorRequester(fn) { requester = typeof fn === 'function' ? fn : null; }
export function requestMonitor() { try { requester?.(); } catch { /* the next scheduled poll still runs */ } }

/** Test helper: back to the empty state. */
export function resetMonitorFeed() { state = EMPTY; requester = null; listeners.forEach((l) => l()); }

/** The current answer (tests, and code outside React). */
export const monitorFeedSnapshot = () => state;

const subscribe = (l) => { listeners.add(l); return () => listeners.delete(l); };
export function useMonitorFeed() {
  return useSyncExternalStore(subscribe, monitorFeedSnapshot, () => EMPTY);
}
