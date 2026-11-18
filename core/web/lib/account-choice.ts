// T-3419 (owner 12 Nov 2026 23:00: "both users' data managed properly with an A/B option"): the ONE Kite account choice
// of every money read (Trades Today, History and Performance, Holdings). A = Account A, B = Account B (the main book),
// Both = each account's own figures side by side, never one mixed total. Remembered per viewer in this browser only (a
// per-viewer convenience: an unreadable store reads the default, B). Every read sends it as ?account=a|b|both and the
// server answers for that choice (core/shared/contracts/kite_session.account_scope); nothing here works out money.
import {useSyncExternalStore} from 'react';

export const ACCOUNT_KEY = 'mia.accountChoice';
export const DEFAULT_ACCOUNT = 'b';
export const ACCOUNT_OPTIONS: ReadonlyArray<readonly [string, string]> = Object.freeze([['a', 'A'], ['b', 'B'], ['both', 'Both']] as const);
const VALID = new Set<unknown>(ACCOUNT_OPTIONS.map(([k]) => k));
const listeners = new Set<() => void>();
let memory: string | null = null;   // this tab's choice when the store cannot be written

/** The viewer's remembered choice (a, b or both); B when none or unreadable. */
export function readAccountChoice(): string {
  if (memory) return memory;
  try {
    const v = globalThis.localStorage.getItem(ACCOUNT_KEY);
    return VALID.has(v) ? (v as string) : DEFAULT_ACCOUNT;
  } catch { return DEFAULT_ACCOUNT; }
}

/** Remember the choice for this viewer and tell every reader on the page at once. */
export function saveAccountChoice(choice: unknown): void {
  if (!VALID.has(choice)) return;
  memory = choice as string;
  try { globalThis.localStorage.setItem(ACCOUNT_KEY, choice as string); } catch { /* remembered for this tab only */ }
  listeners.forEach(fn => fn());
}

function subscribe(fn: () => void): () => void {
  listeners.add(fn);
  const onStorage = (e: StorageEvent) => { if (e.key === ACCOUNT_KEY) { memory = null; fn(); } };   // another tab changed it
  try { globalThis.addEventListener('storage', onStorage); } catch { /* no window */ }
  return () => { listeners.delete(fn); try { globalThis.removeEventListener('storage', onStorage); } catch { /* gone */ } };
}

/** [choice, setChoice]: the same choice on every page and card that reads money. */
export function useAccountChoice(): [string, (choice: unknown) => void] {
  const choice = useSyncExternalStore(subscribe, readAccountChoice, () => DEFAULT_ACCOUNT);
  return [choice, saveAccountChoice];
}

/** `account=<choice>` for a read's query string. */
export const accountParam = (choice: unknown): string => `account=${encodeURIComponent(VALID.has(choice) ? (choice as string) : DEFAULT_ACCOUNT)}`;

/** Add the choice to a path that may already have a query. */
export const withAccount = (path: string, choice: unknown): string => `${path}${path.includes('?') ? '&' : '?'}${accountParam(choice)}`;

/** True when this machine reads more than one Kite account (the server's `account_choices`, or the Kite account list):
 *  only then is the selector drawn. */
export const showsAccounts = (choices: unknown): boolean => Array.isArray(choices) && choices.length > 1;

/** T-3396 / T-3439: the ONE on-screen account title: its served label (the main book's already says "(main)"), plus
 *  " (tracked)" when it is not the main book. Never a second role word on the book ("(main) (tracking)"). */
export function accountTitle(account: {label?: string; account?: string; role?: string} | null | undefined): string {
  return `${account?.label || account?.account || 'Kite account'}${account?.role === 'tracked' ? ' (tracked)' : ''}`;
}

