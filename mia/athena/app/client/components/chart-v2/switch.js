// T-398: Live chart v2 is opt-in. ?chart=v2 turns it on, ?chart=v1 returns to the current chart; the choice is remembered
// per browser (localStorage mia.chart, a UI preference only, wrapped in try/catch). Default: the current chart.
export const CHART_KEY = 'mia.chart';

/** 'v1' | 'v2' | null (no query: decided by the remembered choice). */
export function queryChoice(value) {
  const v = Array.isArray(value) ? value[0] : value;
  return v === 'v2' || v === 'v1' ? v : null;
}

export function pickChartMode(query, storage) {
  const q = queryChoice(query);
  if (q) {
    try { (storage ?? globalThis.localStorage)?.setItem(CHART_KEY, q); } catch { /* preference only */ }
    return q;
  }
  // D-30 (user, 9 Oct 2026): v2 is the default; only a remembered ?x=v1 keeps the old page.
  try { return (storage ?? globalThis.localStorage)?.getItem(CHART_KEY) === 'v1' ? 'v1' : 'v2'; } catch { return 'v2'; }
}
