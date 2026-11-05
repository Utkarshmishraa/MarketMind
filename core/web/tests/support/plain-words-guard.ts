// The banned words of the trader's screen (T-2507 section 6), one list for every guard: tests/fact-homes.test.ts (KPI
// labels, card titles and faces) and tests/t2567-kpi-help.test.js (the KPI tiles' (?) texts). Test support only.
export const BANNED = /\b(PCR|OI|ATM|FIFO|p95|CHASE|DECIDE|SHADOW)\b|\bfamil(y|ies)\b|\bgates?\b/i;

/** A banned code in its served case (PCR, OI ...) or the words family / gate in any case. */
export const BANNED_CASED = (text: string) => {
  const m = BANNED.exec(text);
  if (!m) return false;
  return m[1] ? /^(PCR|OI|ATM|FIFO|p95|CHASE|DECIDE|SHADOW)$/.test(m[1]) : true;
};

// T-2522: an ALL-CAPS word of 3+ letters (with or without underscores) on a tile face is a served code, except the
// market names and abbreviations a trader reads as words and the T-1445 STALE age chip.
export const CAPS_CODE = /\b[A-Z][A-Z0-9]{2,}(?:_[A-Z0-9]+)*\b/g;
export const CAPS_OK = new Set(['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY', 'SENSEX', 'IST', 'LTP', 'GTT', 'VIX', 'NSE', 'BSE', 'ATM', 'PCR',
  'EMA', 'ATR', 'MIS', 'NRML', 'SEBI', 'STALE']);

// T-2851..T-2863 (live 5 Nov: KPI drawers' Source / Why rows read 'GET /monitor queue desk_action', 'config/costs.yaml',
// 'dayChangePct', 'sum(pnl)', 'oi/analytics/NIFTY pcr', 'max publishedAt'): the code-like tokens of a text a trader
// reads (a KPI's source, why, change and help): a route or API path, a request verb, a file name, a snake_case,
// camelCase or dotted field name, a function call on a field, an ISO date and the PCR / ATM codes. [] when it is plain.
const CODE_TOKEN_RX = [
  /\b(?:GET|POST|PUT|DELETE)\s+\/\S*/g,                       // GET /monitor
  /(?:^|[\s(])\/?[a-z][\w-]*\/[a-z][\w/-]*/gi,                // market/indices, oi/analytics/NIFTY, /api/...
  /\b[\w-]+\.(?:ya?ml|json|py|jsx?|tsx?|conf|md)\b/g,         // costs.yaml
  /\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b/g,                       // kept_today
  /\b[a-z]+[A-Z][A-Za-z0-9]*\b/g,                             // dayChangePct, publishedAt
  /\b[a-z_]+\.[a-z_]+\b/g,                                    // breadth.advances
  /\b[a-z]+\([a-z_.]+\)/g,                                    // sum(pnl)
  /\b\d{4}-\d{2}-\d{2}\b/g,                                   // 2026-11-05
  /\b(?:PCR|ATM)\b/g,
];
export function codeTokens(text: unknown): string[] {
  if (typeof text !== 'string') return [];
  return CODE_TOKEN_RX.flatMap(rx => (text.match(rx) || []).map(t => t.trim()));
}
