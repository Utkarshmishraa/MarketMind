// Personal trades (user, 5 Oct 2026): the user's own Kite positions and closed trades, tracked by the Trade Tracker.
// Read-only towards the broker: the browser only talks to core services through the same-origin proxy, never to Kite,
// and nothing here places, modifies or cancels an order. Unknown values render as "—", never 0.
import { ideasBaseUrl, serverBaseUrl, trackerBaseUrl } from './backend-transport';
import { formatNumber } from './ui-core/intl-cache.js';
import { traderName } from './indices.js';

// A served JSON body: its fields are read as the server sends them.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Served = Record<string, any>;
type Fetcher = typeof fetch | null | undefined;

export const DASH = '—';

export const isNum = (v: unknown): boolean => v !== null && v !== undefined && v !== '' && Number.isFinite(Number(v));

export function fmtInt(v: unknown): string { return isNum(v) ? formatNumber(v, 'en-IN') : DASH; }

// Zerodha Kite names (user, 5 Oct 2026): show contracts the way Kite does and copy the exact Kite tradingsymbol.
// Same rules as market_contracts/kite_names.py::kite_display_name (Python); tests/personal-trades.test.js checks the
// same cases as orchestrator/tests/test_kite_names.py. Weekly: NIFTY26O0622400CE -> "NIFTY 6th w OCT 22400 CE";
// monthly: NIFTY26OCT22400CE -> "NIFTY OCT 22400 CE"; future: NIFTY26OCTFUT -> "NIFTY OCT FUT"; equity unchanged.
const KITE_MONTHS = ['JAN', 'FEB', 'MAR', 'APR', 'MAY', 'JUN', 'JUL', 'AUG', 'SEP', 'OCT', 'NOV', 'DEC'];
const KITE_WEEKLY_CODES: Record<string, number> = { O: 10, N: 11, D: 12 };
const KITE_WEEKLY = String.raw`(\d{2})([1-9OND])(\d{2})(\d+(?:\.\d+)?)(CE|PE)$`;
const KITE_MONTHLY = String.raw`(\d{2})([A-Z]{3})(\d+(?:\.\d+)?)(CE|PE)$`;
const KITE_FUTURE = String.raw`(\d{2})([A-Z]{3})FUT$`;

export function ordinal(day: unknown): string {
  const d = Number(day);
  const suffix = d % 100 >= 11 && d % 100 <= 13 ? 'th' : (({ 1: 'st', 2: 'nd', 3: 'rd' } as Record<number, string>)[d % 10] || 'th');
  return `${d}${suffix}`;
}

export function formatStrike(strike: unknown): string {
  const v = Number(strike);
  return Number.isInteger(v) ? String(v) : v.toFixed(2).replace(/0+$/, '').replace(/\.$/, '');
}

const isoParts = (expiry: unknown): {month: number; day: number} | null => {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(expiry || ''));
  return m ? { month: Number(m[2]), day: Number(m[3]) } : null;
};

// T-386: the exact Kite tradingsymbol to copy and parse. Values can arrive as "NFO:NIFTY26O1322550CE" (exchange-qualified,
// the Kite quote key), with surrounding or non-breaking spaces, zero-width characters or a BOM (CSV import, copy from a
// web page), or in full-width / lower case. Kite search finds none of those, and the parser below would not match them.
// Returns the plain symbol (A-Z, 0-9, & - _ .) or null when it is not one symbol (e.g. a display label with spaces).
// Never invents a symbol: inner spaces are not squeezed out.
const ZERO_WIDTH = /[\u200b-\u200d\u2060\ufeff]/g;
const EDGE_SPACE = /^[\s\u00a0\u3000]+|[\s\u00a0\u3000]+$/g;
export function kiteSymbol(raw: unknown): string | null {
  if (raw == null) return null;
  let text = String(raw);
  try { text = text.normalize('NFKC'); } catch { /* old engine: keep as is */ }
  text = text.replace(ZERO_WIDTH, '').replace(EDGE_SPACE, '').toUpperCase();
  if (/^[A-Z]{2,4}:/.test(text)) text = text.slice(text.indexOf(':') + 1);
  return /^[A-Z0-9][A-Z0-9&._-]*$/.test(text) ? text : null;
}

export type ParsedSymbol = {style: 'WEEKLY' | 'MONTHLY' | 'FUTURE'; underlying: string; month: number; day: number | null;
  strike: number | null; option_type: string};
export function parseTradingsymbol(tradingsymbol: unknown, underlying?: unknown): ParsedSymbol | null {
  const symbol = kiteSymbol(tradingsymbol) || '';
  const root = String(underlying || '').trim().toUpperCase();
  const tails: Array<[string, string]> = root && symbol.startsWith(root) ? [[root, symbol.slice(root.length)]] : [];
  for (const pattern of [KITE_WEEKLY, KITE_MONTHLY, KITE_FUTURE]) {
    const m = new RegExp(String.raw`^([A-Z0-9&\-]+?)` + pattern).exec(symbol);
    if (m) tails.push([m[1], symbol.slice(m[1].length)]);
  }
  for (const [name, tail] of tails) {
    let m = new RegExp(`^${KITE_WEEKLY}`).exec(tail);
    if (m) {
      return { style: 'WEEKLY', underlying: name, month: KITE_WEEKLY_CODES[m[2]] || Number(m[2]), day: Number(m[3]),
        strike: Number(m[4]), option_type: m[5] };
    }
    m = new RegExp(`^${KITE_MONTHLY}`).exec(tail);
    if (m && KITE_MONTHS.includes(m[2])) {
      return { style: 'MONTHLY', underlying: name, month: KITE_MONTHS.indexOf(m[2]) + 1, day: null, strike: Number(m[3]),
        option_type: m[4] };
    }
    m = new RegExp(`^${KITE_FUTURE}`).exec(tail);
    if (m && KITE_MONTHS.includes(m[2])) {
      return { style: 'FUTURE', underlying: name, month: KITE_MONTHS.indexOf(m[2]) + 1, day: null, strike: null,
        option_type: 'FUT' };
    }
  }
  return null;
}

export type DisplayNameInput = {underlying?: unknown; expiry?: unknown; strike?: unknown; option_type?: unknown; tradingsymbol?: unknown;
  monthly?: unknown; [key: string]: unknown};
export function kiteDisplayName({ underlying, expiry, strike, option_type: optionType, tradingsymbol, monthly }: DisplayNameInput = {}): string {
  const parsed = tradingsymbol ? parseTradingsymbol(tradingsymbol, underlying) : null;
  const kind = String(optionType || parsed?.option_type || '').toUpperCase();
  const name = String(underlying || parsed?.underlying || tradingsymbol || '').trim().toUpperCase();
  if (!['CE', 'PE', 'FUT'].includes(kind)) return String(underlying || tradingsymbol || '').trim();
  const when = isoParts(expiry);
  const monthNo = when ? when.month : parsed?.month;
  const month = monthNo ? KITE_MONTHS[monthNo - 1] : null;
  if (kind === 'FUT') return [name, month, 'FUT'].filter(Boolean).join(' ');
  const day = when ? when.day : parsed?.day;
  const isMonthly = parsed && ['WEEKLY', 'MONTHLY'].includes(parsed.style) ? parsed.style === 'MONTHLY'
    : monthly != null ? Boolean(monthly) : false;
  const strikeValue = isNum(strike) ? strike : parsed?.strike;
  const parts: string[] = [name];
  if (month) parts.push(isMonthly || !day ? month : `${ordinal(day)} w ${month}`);
  if (isNum(strikeValue)) parts.push(formatStrike(strikeValue));
  parts.push(kind);
  return parts.join(' ');
}

/** The one name a card, an alert and the day review give a contract (the web half of shared.contracts.kite_names.contract_name;
 *  both run the one case list core/web/tests/fixtures/kite-name-cases.json): its display name when served, else the Kite
 *  display name of its trading symbol, else the symbol as it is (a stock, an index); an index root said as the index's plain
 *  name ('Midcap NIFTY DEC 14100 CE', never 'MIDCPNIFTY ...'). null when there is nothing to name. */
export function contractName(tradingsymbol?: unknown, underlying?: unknown, display?: unknown): string | null {
  if (display) return traderName(String(display));
  const symbol = String(tradingsymbol ?? '').trim();
  if (!symbol) return null;
  const parsed = parseTradingsymbol(symbol, underlying);
  return parsed ? traderName(kiteDisplayName({ underlying: parsed.underlying, tradingsymbol: symbol })) : symbol;
}

// The name to show for a position or closed trade: the server's display_name, else built here with the same rules.
export function displayNameOf(p: Served = {}): string {
  if (p.display_name) return p.display_name;
  const kind = String(p.kind || '').toUpperCase();
  const optionType = p.option_type || (kind === 'FUTURE' ? 'FUT' : null);
  return kiteDisplayName({ ...p, option_type: optionType }) || p.tradingsymbol || DASH;
}

// ── Fetchers ─────────────────────────────────────────────────────────────────────────────────────────────
export function problem(data: Served | null | undefined, status: unknown, service: string): string {
  const d = data?.detail;
  if (typeof d === 'string' && d) return d;
  if (Array.isArray(d)) return d.map((x: Served) => x?.msg || String(x)).join('; ');
  return `${service} request failed (${status || 'unreachable'})`;
}

async function call(fetcher: Fetcher, url: string, init: RequestInit, service: string): Promise<Served> {
  let res: Response;
  try { res = await (fetcher || globalThis.fetch)(url, { cache: 'no-store', ...init }); }
  catch { throw new Error(`${service} unreachable`); }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) { const e = new Error(problem(data, res.status, service)) as Error & {status?: number}; e.status = res.status; throw e; }
  return data || {};
}

// T-2241: the last ETag + body of each conditional read (memory only, this tab), sent back as If-None-Match; a 304 is
// that body again, so an unchanged trade file re-read costs no body.
const VALIDATORS = new Map<string, {etag: string; data: Served}>();
const VALIDATORS_MAX = 32;

async function conditionalCall(fetcher: Fetcher, url: string, service: string): Promise<Served> {
  const memo = VALIDATORS.get(url);
  let res: Response;
  try { res = await (fetcher || globalThis.fetch)(url, { cache: 'no-store', headers: memo ? { 'If-None-Match': memo.etag } : {} }); }
  catch { throw new Error(`${service} unreachable`); }
  if (res.status === 304 && memo) return memo.data;
  const data = await res.json().catch(() => ({}));
  if (!res.ok) { const e = new Error(problem(data, res.status, service)) as Error & {status?: number}; e.status = res.status; throw e; }
  const etag = res.headers?.get?.('ETag');
  if (etag) {
    VALIDATORS.delete(url);
    VALIDATORS.set(url, { etag, data: data || {} });
    while (VALIDATORS.size > VALIDATORS_MAX) VALIDATORS.delete(VALIDATORS.keys().next().value as string);
  }
  return data || {};
}

/** T-2241: one closed leg's whole file from the Tracker (the same leg the full closed-trades read sends). */
export async function getPersonalTrade(id: string | number, fetcher?: Fetcher): Promise<Served | null> {
  const data = await conditionalCall(fetcher, `${trackerBaseUrl()}/api/trades/personal/closed/${encodeURIComponent(id)}`, 'Your trade record');
  return data?.item || null;
}

// T-3285 (restored from e2cc54be4^): the Zerodha Console tradebook CSV goes to the server, which parses it server-side;
// the file is not kept in the browser. Kite's API gives only today's fills; older history comes from this import.
// T-3854: `account` = the registered Kite account the file belongs to (the import card asks when there is more than
// one); none: the server files it under the main book's account.
export async function importTradebook(file: File | null | undefined, fetcher?: Fetcher, account?: string | null): Promise<Served> {
  if (!file) throw new Error('Choose the Console tradebook CSV first');
  const body = new FormData();
  body.append('file', file, file.name || 'tradebook.csv');
  const query = account ? `?account=${encodeURIComponent(account)}` : '';
  // No Content-Type header: the browser sets the multipart boundary.
  return call(fetcher, `${serverBaseUrl()}/kite/tradebook/import${query}`, { method: 'POST', body }, 'MarketMind server');
}

export async function syncPersonal(fetcher?: Fetcher): Promise<Served> {
  return call(fetcher, `${trackerBaseUrl()}/api/trades/personal/sync`, { method: 'POST' }, 'Your trade record');
}

// T-4170 (live 19 Nov: "Personal opened", "Pullback read" as event names on Trades): the kinds whose enum name is a
// code word, in the page's plain words. "Personal" is the service's name for your own Kite positions; the pullback read
// is the AI's read of a dip to the 20 EMA line; "MIA" is the old name of the rule engine.
const EVENT_WORDS: Readonly<Record<string, string>> = Object.freeze({
  PERSONAL_OPENED: 'Position opened', PERSONAL_CLOSED: 'Position closed', POSITION_ADDED: 'Added to the position',
  PULLBACK_READ: 'AI read of the dip', PULLBACK_HOLDING: 'AI read: the dip is holding', PULLBACK_FAILING: 'AI read: the dip is failing',
  PULLBACK_UNCLEAR: 'AI read: the dip is unclear', MIA_STOP_REACHED: 'Rule stop reached', USER_STOP_MOVED: 'You moved the stop',
  WATCH_LOST: 'Positions not watched', STOP_PRICE_DOUBT: 'Stop price in doubt', TRAIL_MOVED: 'Stop trailed',
});

// FT-40: event types are enum names; show words ("Stop hit"), never the raw constant.
export function eventName(type: unknown): string {
  if (!type) return DASH;
  const known = EVENT_WORDS[String(type).toUpperCase()];
  if (known) return known;
  const words = String(type).toLowerCase().replace(/_+/g, ' ').trim();
  return words ? words.charAt(0).toUpperCase() + words.slice(1) : DASH;
}

// T-1048, restored 9 Nov 2026: "Track with this plan": record that an open trade follows one matching idea's plan. No order.
export async function adoptIdeaPlan({positionId, ideaId, reason = ''}: {positionId: unknown; ideaId: unknown; reason?: string}, fetcher?: Fetcher): Promise<Served> {
  return call(fetcher, `${ideasBaseUrl()}/api/ideas/links/adopt?mode=live`,
    { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ idea_id: ideaId, position_id: positionId, ...(reason ? { override_reason: reason } : {}) }) }, 'ideas service');
}

