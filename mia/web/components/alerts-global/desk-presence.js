'use client';
// T-1601 (part B): whether the React Desk is drawn in this page. The old Desk is a frame that says hello and plays its own
// sounds; the React Desk has no frame, so the shell (useGlobalAlerts + coordinator.js) plays the Desk's sounds itself
// with the Desk's alerts-fx.js rules (CRITICAL siren / coins, the new-idea chime policy, quiet window, flood mode, mute,
// one sounding tab) from the first read, and this tab counts as a desk tab in the sound-owner election. No DOM, no storage.
import {useEffect} from 'react';

let count = 0;
const listeners = new Set();
const tell = () => listeners.forEach(fn => { try { fn(count > 0); } catch { /* a listener's own problem */ } });

/** True while a React Desk is mounted in this page. */
export const deskInPage = () => count > 0;
/** Mark the React Desk as drawn; returns the release. */
export function markDeskInPage() {
  count += 1; tell();
  let done = false;
  return () => { if (done) return; done = true; count = Math.max(0, count - 1); tell(); };
}
/** fn(inPage) on every change; returns the unsubscribe. */
export function onDeskInPage(fn) { listeners.add(fn); return () => { listeners.delete(fn); }; }
/** The React Desk's mount: marks this page as showing the Desk while it is mounted. */
export function useDeskInPage() { useEffect(() => markDeskInPage(), []); }
