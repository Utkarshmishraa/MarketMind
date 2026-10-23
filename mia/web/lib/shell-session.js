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
const subscribe = (l) => { listeners.add(l); return () => listeners.delete(l); };
export function useShellSession() {
  return useSyncExternalStore(subscribe, shellSessionSnapshot, () => null);
}
