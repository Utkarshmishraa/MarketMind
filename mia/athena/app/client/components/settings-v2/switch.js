// T-397: Settings v2 is opt-in. ?settings=v2 turns it on, ?settings=v1 returns to the current page; the choice is
// remembered per browser (localStorage mia.settings, a UI preference only, wrapped in try/catch). Default: current.
export const SETTINGS_KEY = 'mia.settings';

/** 'v1' | 'v2' | null (no query: decided by the remembered choice). */
export function queryChoice(value) {
  const v = Array.isArray(value) ? value[0] : value;
  return v === 'v2' || v === 'v1' ? v : null;
}

export function pickSettingsMode(query, storage) {
  const q = queryChoice(query);
  const store = storage ?? (typeof globalThis.localStorage === 'undefined' ? null : globalThis.localStorage);
  if (q) {
    try { store?.setItem(SETTINGS_KEY, q); } catch { /* preference only */ }
    return q;
  }
  // D-30 (user, 9 Oct 2026): v2 is the default; only a remembered ?x=v1 keeps the old page.
  try { return store?.getItem(SETTINGS_KEY) === 'v1' ? 'v1' : 'v2'; } catch { return 'v2'; }
}

/** The ?settings= value of a search string. */
export function settingsQuery(search) {
  try { return new URLSearchParams(String(search || '')).get('settings'); } catch { return null; }
}
