'use client';
// T-1510: the shell's one GET /api/ideas/session/mode answer, shared with the pages that need it (the Charts page's
// Ideas list), so a page never reads it a second time (T-1515: one read per URL on load). The shell publishes each answer;
// a page subscribes. null = not read yet or unreadable.
import {useSyncExternalStore} from 'react';

export type ShellSession = Record<string, unknown>;
let session: ShellSession | null = null;
const listeners = new Set<() => void>();

export function publishShellSession(next: unknown): void {
  session = next && typeof next === 'object' ? (next as ShellSession) : null;
  listeners.forEach((l) => l());
}
export const shellSessionSnapshot = (): ShellSession | null => session;
/** Calls `l` after every published answer; returns the unsubscribe (hooks/query-core: a phase change re-reads at once). */
export const onShellSession = (l: () => void): (() => void) => { listeners.add(l); return () => { listeners.delete(l); }; };
const subscribe = onShellSession;
export function useShellSession(): ShellSession | null {
  return useSyncExternalStore(subscribe, shellSessionSnapshot, () => null);
}
