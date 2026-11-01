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
