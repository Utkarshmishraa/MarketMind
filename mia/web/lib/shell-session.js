'use client';
// T-1510: the shell's one GET /api/orchestrator/session/mode answer, shared with the pages that need it (the Charts page's
// Desk list), so a page never reads it a second time (T-1515: one read per URL on load). The shell publishes each answer;
// a page subscribes. null = not read yet or unreadable.
import {useSyncExternalStore} from 'react';

let session = null;
const listeners = new Set();

export function publishShellSession(next) {
  session = next && typeof next === 'object' ? next : null;
  listeners.forEach((l) => l());
}
export const shellSessionSnapshot = () => session;
/** Calls `l` after every published answer; returns the unsubscribe (hooks/query-core: a phase change re-reads at once). */
export const onShellSession = (l) => { listeners.add(l); return () => { listeners.delete(l); }; };
const subscribe = onShellSession;
export function useShellSession() {
  return useSyncExternalStore(subscribe, shellSessionSnapshot, () => null);
}
