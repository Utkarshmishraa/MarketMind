// T-216: manual F&O ban-list load (Batch page). Pure helpers so parsing and validation are tested without rendering.
// Accepted input: (a) NSE's csv text ("Securities in Ban For Trade Date 06-OCT-2026:" then "1,SYMBOL" rows),
// (b) one symbol per line, (c) comma/space separated symbols.
import {nearestSession, phaseAt} from '@/components/dashboard/schedule';

export const SYMBOL_PATTERN = /^[A-Z0-9&-]{1,32}$/;
export const MAX_SYMBOLS = 500;
const MONTHS = {JAN: 1, FEB: 2, MAR: 3, APR: 4, MAY: 5, JUN: 6, JUL: 7, AUG: 8, SEP: 9, OCT: 10, NOV: 11, DEC: 12};
const HEADER = /trade\s+date\s+(\d{1,2})-([A-Za-z]{3})-(\d{4})/i;
const NSE_ROW = /^(\d+)\s*,\s*(\S+)$/;

const pad = (n) => String(n).padStart(2, '0');
const isRealDate = (iso) => {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(iso || ''));
  if (!match) return false;
  const d = new Date(Date.UTC(+match[1], +match[2] - 1, +match[3]));
  return d.getUTCFullYear() === +match[1] && d.getUTCMonth() === +match[2] - 1 && d.getUTCDate() === +match[3];
};

/** {symbols, headerDate (YYYY-MM-DD or null), invalid: [raw tokens], tooMany} from pasted text. */
export function parseBanListText(text) {
  const lines = String(text ?? '').split(/\r?\n/).map(l => l.trim()).filter(Boolean);
  let headerDate = null, headerSeen = false;
  const raw = [];
  for (const line of lines) {
    const header = HEADER.exec(line);
    if (header) {
      headerSeen = true;
      const month = MONTHS[header[2].toUpperCase()];
      const iso = month ? `${header[3]}-${pad(month)}-${pad(+header[1])}` : null;
      headerDate = iso && isRealDate(iso) ? iso : null;
      continue;
    }
    const row = NSE_ROW.exec(line);
    if (headerSeen) {            // NSE csv mode: every row must be "serial,SYMBOL"
      raw.push(row ? row[2] : line);
      continue;
    }
    raw.push(...line.split(/[\s,;]+/).filter(Boolean));
  }
  const symbols = [], invalid = [];
  for (const token of raw) {
    const symbol = token.trim().toUpperCase();
    if (!SYMBOL_PATTERN.test(symbol) || /^\d+$/.test(symbol)) invalid.push(token.slice(0, 40));
    else if (!symbols.includes(symbol)) symbols.push(symbol);
  }
  return {symbols, headerDate, invalid, tooMany: symbols.length > MAX_SYMBOLS};
}

/** Default trade date: today while today's session is still to come or running; once it is over (and on a weekend or
 *  holiday) the next session, since the list published in the evening is for the NEXT trading day. Time-awareness G10
 *  #3: the day facts are the server schedule reader's (`schedule` = config/context schedule with session_days,
 *  components/dashboard/schedule.js), so holidays and special sessions count (old code: its own 16:00 roll and a weekend
 *  skip, holidays unknown). '' when the calendar cannot say: the trader picks the date. */
export function defaultBanDate(now = new Date(), schedule = null) {
  const phase = phaseAt({schedule}, now);
  if (!phase.date || !['OPEN', 'WEEKEND', 'HOLIDAY'].includes(phase.status)) return '';
  if (phase.status === 'OPEN' && phase.id !== 'CLOSED') return phase.date;
  return nearestSession(schedule, phase.date, 1) || '';
}

/** {ok: true, payload, summary} or {ok: false, error}; the request body is exactly what the Orchestrator expects. */
export function buildBanPayload({text, date, noBans}) {
  const parsed = parseBanListText(text);
  if (parsed.invalid.length) return {ok: false, error: `Not a valid symbol: ${parsed.invalid.slice(0, 5).join(', ')} (A-Z, 0-9, & and - only, max 32 characters).`};
  if (parsed.tooMany) return {ok: false, error: `Too many symbols (${parsed.symbols.length}, max ${MAX_SYMBOLS}).`};
  if (!isRealDate(date)) return {ok: false, error: 'Choose the trade date (YYYY-MM-DD).'};
  if (noBans && parsed.symbols.length) return {ok: false, error: 'Clear the symbols or untick "No stocks in ban".'};
  if (!noBans && !parsed.symbols.length) return {ok: false, error: 'Paste at least one symbol, or tick "No stocks in ban" if the list is empty.'};
  return {ok: true, payload: {symbols: parsed.symbols, as_of: date, source: 'MANUAL'},
    summary: parsed.symbols.length ? `${parsed.symbols.length} symbol${parsed.symbols.length === 1 ? '' : 's'}` : 'no stocks in ban'};
}

export const loadedMessage = (result, count) =>
  `Loaded ${result?.set ?? count} symbol${(result?.set ?? count) === 1 ? '' : 's'} for ${result?.as_of}`;
