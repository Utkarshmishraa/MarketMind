// T-394: the App shell v2 is opt-in, like the other v2 pages. ?shell=v2 turns it on, ?shell=v1 returns to the current
// shell; the choice is remembered per browser (localStorage mia.shell, a UI preference only, wrapped in try/catch).
// Default: the current shell (AppShell + HeaderStatus), unchanged.
import {useEffect, useState} from 'react';

export const SHELL_KEY = 'mia.shell';

/** 'v1' | 'v2' | null (no query: decided by the remembered choice). */
export function queryChoice(value) {
  const v = Array.isArray(value) ? value[0] : value;
  return v === 'v2' || v === 'v1' ? v : null;
}

export function pickShellMode(query, storage) {
  const q = queryChoice(query);
  const store = storage ?? (typeof globalThis.localStorage === 'undefined' ? null : globalThis.localStorage);
  if (q) {
    try { store?.setItem(SHELL_KEY, q); } catch { /* preference only */ }
    return q;
  }
  try { return store?.getItem(SHELL_KEY) === 'v2' ? 'v2' : 'v1'; } catch { return 'v1'; }
}

/** The ?shell= value of a search string. */
export function shellQuery(search) {
  try { return new URLSearchParams(String(search || '')).get('shell'); } catch { return null; }
}

/**
 * 'v1' on the server and on the first client render (so the current shell's markup is unchanged), then the choice
 * from ?shell= or the remembered value after mount. `initial` is for tests only.
 */
export function useShellMode(initial = null) {
  const [mode, setMode] = useState(initial || 'v1');
  useEffect(() => {
    if (initial) return;
    setMode(pickShellMode(shellQuery(window.location.search)));
  }, [initial]);
  return mode;
}
