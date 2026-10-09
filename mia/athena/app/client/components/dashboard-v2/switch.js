// T-395: the v2 dashboard is opt-in. ?dash=v2 turns it on, ?dash=v1 returns to the current dashboard; the choice is
// remembered per browser (localStorage mia.dash, a UI preference only, wrapped in try/catch). Default: the current one.
export const DASH_KEY = 'mia.dash';

/** 'v1' | 'v2' | null (no query: decided by the remembered choice). */
export function queryChoice(value) {
  const v = Array.isArray(value) ? value[0] : value;
  return v === 'v2' || v === 'v1' ? v : null;
}

export function pickDashMode(query, storage) {
  const q = queryChoice(query);
  if (q) {
    try { (storage ?? globalThis.localStorage)?.setItem(DASH_KEY, q); } catch { /* preference only */ }
    return q;
  }
  // D-30 (user, 9 Oct 2026): v2 is the default; only a remembered ?x=v1 keeps the old page.
  try { return (storage ?? globalThis.localStorage)?.getItem(DASH_KEY) === 'v1' ? 'v1' : 'v2'; } catch { return 'v2'; }
}
