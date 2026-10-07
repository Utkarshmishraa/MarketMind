// T-396: Session and checks v2 is opt-in. ?session=v2 turns it on, ?session=v1 returns to the current Session control;
// the choice is remembered per browser (localStorage mia.session, a UI preference only, wrapped in try/catch).
// Default: the current page.
export const SESSION_KEY = 'mia.session';

/** 'v1' | 'v2' | null (no query: decided by the remembered choice). */
export function queryChoice(value) {
  const v = Array.isArray(value) ? value[0] : value;
  return v === 'v2' || v === 'v1' ? v : null;
}

export function pickSessionMode(query, storage) {
  const q = queryChoice(query);
  if (q) {
    try { (storage ?? globalThis.localStorage)?.setItem(SESSION_KEY, q); } catch { /* preference only */ }
    return q;
  }
  try { return (storage ?? globalThis.localStorage)?.getItem(SESSION_KEY) === 'v2' ? 'v2' : 'v1'; } catch { return 'v1'; }
}
