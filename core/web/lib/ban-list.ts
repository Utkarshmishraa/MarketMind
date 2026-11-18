// T-216: manual F&O ban-list load (Batch page). Pure helpers so parsing and validation are tested without rendering.
// Accepted input: (a) NSE's csv text ("Securities in Ban For Trade Date 06-OCT-2026:" then "1,SYMBOL" rows),
// (b) one symbol per line, (c) comma/space separated symbols.
import {nearestSession} from './market-calendar.js';
import {phaseAt} from './session-phase.js';
import {ideasBaseUrl} from './backend-transport.js';

/**
 * T-2507 wave 1 (audit M12): THE state of today's F&O ban list from batch-health's `ban_list` block (the nightly job and
 * its retry timer). -> {state, session, hint}
 *   state: 'unread' (no batch-health answer) | 'not-reported' (no ban_list block) | 'no-session' (no market session today)
 *          | 'loaded' | 'missing' (a trading day and not loaded: ban status unknown, stock-option ideas fail closed)
 *   hint:  the manual-load line when missing, else null.
 */
// A served JSON body: its fields are read as the server sends them.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Served = Record<string, any>;
export type BanListState = {state: string; session: string | null; hint: string | null};
export function banListState(health: Served | null | undefined): BanListState {
  if (!health) return {state: 'unread', session: null, hint: null};
  const ban = health.ban_list;
  if (!ban || typeof ban !== 'object') return {state: 'not-reported', session: null, hint: null};
  const session = ban.session || null;
  if (!ban.trading_day) return {state: 'no-session', session, hint: null};
  if (ban.loaded) return {state: 'loaded', session, hint: null};
  return {state: 'missing', session, hint: `Today's (${session}) F&O ban list was not loaded by the nightly job, so ban status is unknown. `
    + 'Paste the NSE list into the "Load F&O ban list" panel below (the retry timer also keeps trying).'};
}

export const SYMBOL_PATTERN = /^[A-Z0-9&-]{1,32}$/;
export const MAX_SYMBOLS = 500;
const MONTHS: Record<string, number> = {JAN: 1, FEB: 2, MAR: 3, APR: 4, MAY: 5, JUN: 6, JUL: 7, AUG: 8, SEP: 9, OCT: 10, NOV: 11, DEC: 12};
const HEADER = /trade\s+date\s+(\d{1,2})-([A-Za-z]{3})-(\d{4})/i;
const NSE_ROW = /^(\d+)\s*,\s*(\S+)$/;

const pad = (n: number): string => String(n).padStart(2, '0');
const isRealDate = (iso: unknown): boolean => {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(iso || ''));
  if (!match) return false;
  const d = new Date(Date.UTC(+match[1], +match[2] - 1, +match[3]));
  return d.getUTCFullYear() === +match[1] && d.getUTCMonth() === +match[2] - 1 && d.getUTCDate() === +match[3];
};

/** {symbols, headerDate (YYYY-MM-DD or null), invalid: [raw tokens], tooMany} from pasted text. */
export type ParsedBanList = {symbols: string[]; headerDate: string | null; invalid: string[]; tooMany: boolean};
export function parseBanListText(text: unknown): ParsedBanList {
  const lines = String(text ?? '').split(/\r?\n/).map(l => l.trim()).filter(Boolean);
  let headerDate: string | null = null, headerSeen = false;
  const raw: string[] = [];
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
  const symbols: string[] = [], invalid: string[] = [];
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
 *  lib/market-calendar.js), so holidays and special sessions count (old code: its own 16:00 roll and a weekend
 *  skip, holidays unknown). '' when the calendar cannot say: the trader picks the date. */
export function defaultBanDate(now: Date | number = new Date(), schedule: unknown = null): string {
  const phase: Served = phaseAt({schedule}, now);
  if (!phase.date || !['OPEN', 'WEEKEND', 'HOLIDAY'].includes(phase.status)) return '';
  if (phase.status === 'OPEN' && phase.id !== 'CLOSED') return phase.date;
  return nearestSession(schedule, phase.date, 1) || '';
}

/** {ok: true, payload, summary} or {ok: false, error}; the request body is exactly what the Orchestrator expects. */
export type BanPayload = {ok: true; payload: {symbols: string[]; as_of: string; source: 'MANUAL'}; summary: string} | {ok: false; error: string};
export function buildBanPayload({text, date, noBans}: {text: unknown; date: string; noBans?: boolean}): BanPayload {
  const parsed = parseBanListText(text);
  if (parsed.invalid.length) return {ok: false, error: `Not a valid symbol: ${parsed.invalid.slice(0, 5).join(', ')} (A-Z, 0-9, & and - only, max 32 characters).`};
  if (parsed.tooMany) return {ok: false, error: `Too many symbols (${parsed.symbols.length}, max ${MAX_SYMBOLS}).`};
  if (!isRealDate(date)) return {ok: false, error: 'Choose the trade date (YYYY-MM-DD).'};
  if (noBans && parsed.symbols.length) return {ok: false, error: 'Clear the symbols or untick "No stocks in ban".'};
  if (!noBans && !parsed.symbols.length) return {ok: false, error: 'Paste at least one symbol, or tick "No stocks in ban" if the list is empty.'};
  return {ok: true, payload: {symbols: parsed.symbols, as_of: date, source: 'MANUAL'},
    summary: parsed.symbols.length ? `${parsed.symbols.length} symbol${parsed.symbols.length === 1 ? '' : 's'}` : 'no stocks in ban'};
}

const NSE_MONTHS = ['JAN', 'FEB', 'MAR', 'APR', 'MAY', 'JUN', 'JUL', 'AUG', 'SEP', 'OCT', 'NOV', 'DEC'];
/** "08-OCT-2026", the way NSE's fo_secban.csv header writes a trade date. */
export const nseDate = (iso: string | null | undefined): string => (iso ? `${iso.slice(8, 10)}-${NSE_MONTHS[Number(iso.slice(5, 7)) - 1]}-${iso.slice(0, 4)}` : '');

/** T-396 "Retry NSE fetch" (T-2507: a fix in the System › Health drawer; was System › Checks): the Orchestrator does ONE
 *  request to NSE (10 s timeout) and refuses a retry within a minute of the last attempt (429); the reply carries the
 *  attempt and the new state. */
export const BAN_FETCH_PATH = '/api/ideas/ban-list/fetch';
export async function retryBanFetch(post: typeof fetch = fetch): Promise<Served | null> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 30_000);
  try {
    const response = await post(`${ideasBaseUrl()}${BAN_FETCH_PATH}`, {method: 'POST', cache: 'no-store', headers: {'Content-Type': 'application/json'}, body: '{}', signal: controller.signal});
    const body = await response.json().catch(() => null);
    if (!response.ok) throw new Error(`NSE fetch not run: ${typeof body?.detail === 'string' ? body.detail : `HTTP ${response.status}`}`);
    return body;
  } catch (error) {
    const e = error as {name?: string; message?: string} | null;
    throw new Error(e?.name === 'AbortError' ? 'NSE fetch: no answer from the ideas service in 30 s' : e?.message || 'NSE fetch failed');
  } finally { clearTimeout(timer); }
}
/** The status line after a retry: what NSE answered. */
export function banFetchMessage(body: Served | null | undefined): string {
  const a = body?.attempt;
  if (!a) return 'NSE fetch: no attempt recorded';
  if (a.status !== 'OK') return `NSE fetch failed: ${a.error || 'unknown error'} · paste NSE’s list instead`;
  const today = body?.state?.today;
  const names = Number.isFinite(a.count) ? `${a.count} name${a.count === 1 ? '' : 's'}` : 'names not known';
  return a.file_trade_date && today && a.file_trade_date !== today
    ? `NSE answered, but the file is for trade date ${nseDate(a.file_trade_date)}, not today (${nseDate(today)}): the list is still not loaded`
    : `NSE ban list loaded · trade date ${nseDate(a.file_trade_date)} · ${names}`;
}

export const loadedMessage = (result: Served | null | undefined, count: number): string =>
  `Loaded ${result?.set ?? count} symbol${(result?.set ?? count) === 1 ? '' : 's'} for ${result?.as_of}`;
