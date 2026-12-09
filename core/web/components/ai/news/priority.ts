// T-2448 / T-2490 (owner 30 Oct 2026: "look at the screen and understand what has to be done"): News grouped BY SYMBOL
// and ranked by what touches the trader, pure (no DOM, no fetch). Stories already mapped (./model StoryView, with the NSE
// `symbols` each is matched to) plus the trader's own symbols in; out:
//   mine    one row per stock you have an open position in or hold (positions first, then holdings)
//   watch   one row per stock in a live MarketMind idea today
//   other   one row per other stock in the news
//   market  every story that names no stock ("Market-wide", T-2507): those many outlets carry first (T-3099), then those
//           with a channel into Indian markets, then the newest
// A symbol's tie is its highest one (position > holding > idea > other); inside a section rows go by tie,
// then the newest story first. A row holds EVERY loaded story naming its symbol (newest first), so its count is honest.
// The stock's move today: Kite's own day change for a holding, else the batched price read the page already has;
// nothing is invented ("move today not available"). Read only: nothing here is an order, approves or sizes a trade.
import type {StoryView} from './model';
import {ALL_INDICES as INDICES} from '@/components/chart/quick-contract';   // T-3660: every recorded index
import {isIndex} from '@/lib/indices';
import {istDateWeekday} from '@/lib/ist-format';
import {storiesOn} from '@/lib/story-match';

export type Tie = 'position' | 'holding' | 'idea' | 'other';
export const TIES: readonly Tie[] = ['position', 'holding', 'idea', 'other'];
/** the one word per tie, on the row chip */
export const TIE_WORD: Record<Tie, string> = {position: 'Position', holding: 'Holding', idea: 'Idea', other: 'In the news'};
export const MOVE_UNAVAILABLE = 'move today not available';
/** T-3881: the other stocks whose price joins the page's one batched read: the rows the Other stocks card shows before
 *  "more" (./news-screens ROWS_IN_CARD; tests/t3881-news-other-moves.test.ts holds the two equal). */
export const OTHER_PRICED = 14;
/** T-4287 (live 20 Nov 04:05: BAJAJ-AUTO, ITC, ABB "move n/a · not read yet"): the most of your own stocks and today's
 *  ideas in that read. It was 20, which holdings alone fill with the market closed, so later ideas were never asked. With
 *  OTHER_PRICED it stays within the broker's recorded-close limit (live_prices_service _RECORDED_MAX_PER_READ). */
export const OWN_PRICED = 80;
/** why an other stock further down the card has no move (its hover) */
export const OTHER_NOT_PRICED = `Prices are read for your own stocks, today’s ideas and the first ${OTHER_PRICED} other stocks.`;

/** T-4218 (live 19 Nov 2026: holdings and ideas rows said "move n/a" and the reason was on hover only): the reason in two
 *  or three words, drawn beside "move n/a", from the reason the row carries. */
export function moveWhyShort(reason?: string | null): string {
  const r = String(reason || '');
  if (!r || r === MOVE_UNAVAILABLE) return 'not read yet';
  if (r === OTHER_NOT_PRICED) return 'not priced here';
  if (/failed/i.test(r)) return 'price read failed';
  if (/still being read|not been read/i.test(r)) return 'not read yet';
  if (/market is closed/i.test(r)) return 'no close stored';
  if (/no price|stored price|no earlier close|did not answer/i.test(r)) return 'no quote';
  return 'not read yet';
}

/** `session`: the closed session the move belongs to ("Fri 6 Nov"), empty for today's; `reason`: why it is not known. */
export interface StockMove {pct: number | null; text: string; session?: string; reason?: string; /** T-3881: the close is the session's last recorded minute bar, not the exchange's own close */ fromMinutes?: boolean}
/** `note`: the plain line of a symbol of yours with no story (it was checked, or why it could not be). */
export interface SymbolRow {symbol: string; tie: Tie; ties: Tie[]; why: string; move: StockMove; stories: StoryView[]; newestAt: string | null; india: boolean; note?: string;
  /** owner 16 Nov 2026: list articles that only mention this stock ("also mentioned in"), never its stories */
  alsoIn?: StoryView[]}
export interface NewsView {
  mine: SymbolRow[];
  watch: SymbolRow[];
  other: SymbolRow[];
  market: StoryView[];
}

// T-3180: Kite's derivative names: <root><YY><MON><strike><CE|PE> or <root><YY><MON>FUT (monthly), <root><YY><M><DD><strike><CE|PE>
// (weekly). The root ends where this tail starts, since a root can hold digits (NIFTYNXT50, 360ONE) and can start with one.
const MONTHLY_CONTRACT = /^(.*?[A-Z].*?)\d{2}(?:JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)(?:\d+(?:\.\d+)?(?:CE|PE)|FUT)$/;
const WEEKLY_CONTRACT = /^(.*?[A-Z].*?)[23]\d[1-9OND](?:0[1-9]|[12]\d|3[01])\d+(?:\.\d+)?(?:CE|PE)$/;

/** "RELIANCE26NOVFUT" / "NIFTY2511324500CE" / "360ONE" -> the stock or index it is about ("RELIANCE", "NIFTY", "360ONE"). */
export const underlyingOf = (tradingsymbol: unknown): string => {
  const name = String(tradingsymbol ?? '').trim().toUpperCase();
  const contract = MONTHLY_CONTRACT.exec(name) || WEEKLY_CONTRACT.exec(name);
  if (contract) return contract[1];
  const plain = /^[A-Z0-9][A-Z0-9&-]*/.exec(name);
  return plain ? plain[0] : '';
};

const symbolSet = (list: ReadonlyArray<unknown>, derive = false) => new Set(list
  .map((s) => (derive ? underlyingOf(s) : String(s ?? '').trim().toUpperCase())).filter(Boolean));

// T-4286: underlyings of the open positions of EVERY Kite account: the rows of the open part of the trades view, read for
// both accounts (hooks/useTradesView useOpenTradeRows; the same rows Home and Trades list). A row names its underlying;
// a row without one falls back to its contract name.
export function positionSymbols(openRows: unknown): string[] {
  return [...symbolSet((Array.isArray(openRows) ? openRows : [])
    .filter((r) => r && typeof r === 'object' && Number((r as {qty?: unknown}).qty ?? 1) !== 0)
    .map((r) => (r as {underlying?: unknown}).underlying || (r as {symbol?: unknown}).symbol), true)];
}

/** Symbols of the held shares (Kite holdings rows). */
export function holdingSymbols(rows: ReadonlyArray<unknown> | null | undefined): string[] {
  return [...symbolSet((rows || []).filter((r) => r && Number((r as {quantity?: unknown}).quantity) > 0)
    .map((r) => (r as {symbol?: unknown; tradingsymbol?: unknown}).symbol || (r as {tradingsymbol?: unknown}).tradingsymbol))];
}

/** Underlyings of today's live MarketMind ideas (the Desk's ideas read). */
export function ideaSymbols(body: unknown): string[] {
  const b = body as {ideas?: unknown[]; items?: unknown[]} | unknown[] | null | undefined;
  const items = Array.isArray(b) ? b : Array.isArray(b?.ideas) ? b.ideas : Array.isArray(b?.items) ? b.items : [];
  return [...symbolSet(items.map((raw) => {
    const item = (raw || {}) as Record<string, any>;
    const p = item.payload || {}, c = p.contract || item.contract || {};
    return c.underlying || p.underlying || p.symbol || item.symbol || underlyingOf(c.tradingsymbol || item.tradingsymbol);
  }))];
}

/** Today's move per symbol, in percent, from the reads the page holds. Kite's own holdings day change wins; the batched
 *  price read (ltp against the previous close) fills the rest. Anything else is absent, never guessed. */
export function movesBySymbol(holdingRows: ReadonlyArray<unknown> | null | undefined, livePrices: unknown): Map<string, number> {
  const out = new Map<string, number>();
  const prices = (livePrices as {prices?: unknown[]} | null | undefined)?.prices;
  for (const raw of Array.isArray(prices) ? prices : []) {
    const p = (raw || {}) as Record<string, unknown>;
    const ltp = Number(p.ltp), close = Number(p.close);
    if (p.symbol && ltp > 0 && close > 0 && Number.isFinite(ltp) && Number.isFinite(close)) out.set(String(p.symbol).toUpperCase(), (100 * (ltp - close)) / close);
  }
  for (const raw of holdingRows || []) {
    const r = (raw || {}) as Record<string, unknown>;
    const sym = String(r.symbol || r.tradingsymbol || '').toUpperCase();
    const pct = r.dayChangePct === null || r.dayChangePct === undefined || r.dayChangePct === '' ? NaN : Number(r.dayChangePct);
    if (sym && Number.isFinite(pct)) out.set(sym, pct);
  }
  return out;
}

/** "+1.20%" / "−0.40%" (a true minus sign), or the honest "move today not available". */
export const movePct = (pct: number | null | undefined): string | null => (typeof pct === 'number' && Number.isFinite(pct)
  ? `${pct >= 0 ? '+' : '−'}${Math.abs(pct).toFixed(2)}%` : null);
export const moveText = (pct: number | null | undefined, session = ''): string => {
  const t = movePct(pct);
  return t ? `${t} ${session ? `on ${session}` : 'today'}` : MOVE_UNAVAILABLE;
};

export interface MoveNote {session?: string; reason?: string; fromMinutes?: boolean}
export interface MoveFactsInput {
  holdingRows?: ReadonlyArray<unknown> | null;
  /** the batched price read (GET /zerodha/live-prices) and the symbols it was asked for */
  prices?: unknown;
  asked?: ReadonlyArray<string>;
  priceFailed?: boolean;
  /** the shell's index read (GET /market/indices): today's change, and off-market its `last_session` */
  indices?: unknown;
  /** the shell's session answer says the market is not in session */
  offMarket?: boolean;
}

/** Owner, 7 Nov 2026 ("move n/a" with the market closed): each stock's move from the reads the page already holds, with
 *  the session it belongs to, and the reason when there is none. No clock here: the dates are the reads' own. */
export function moveFacts({holdingRows, prices, asked = [], priceFailed = false, indices, offMarket = false}: MoveFactsInput): {moves: Map<string, number>; notes: Map<string, MoveNote>} {
  // T-3814 (live 17 Nov 08:29: SBIN "+0.00% · Mon 16 Nov", it rose 0.97% that day): off-market Kite's holdings day
  // change is not the last session's (Kite sets it to 0 before the open), so the move comes from the price read (the
  // session's close against the close before it, the figure Home's heatmap shows); in session Kite's own figure wins.
  const moves = movesBySymbol(offMarket ? [] : holdingRows, prices);
  const notes = new Map<string, MoveNote>();
  // T-3660: the option indices and every other recorded index (market-data's other_indices)
  const body = indices as {indices?: unknown[]; other_indices?: unknown[]} | null | undefined;
  const indexRows = [...(body?.indices || []), ...(body?.other_indices || [])] as Array<Record<string, any>>;
  const lastDate = indexRows.find((i) => i?.last_session?.date)?.last_session?.date;
  const lastSession = istDateWeekday(lastDate) || 'the last session';
  if (offMarket) for (const sym of moves.keys()) notes.set(sym, {session: lastSession});
  for (const raw of ((prices as {prices?: unknown[]} | null | undefined)?.prices || []) as Array<Record<string, any>>) {
    const sym = String(raw?.symbol || '').toUpperCase();
    if (!sym) continue;
    if (moves.has(sym)) {
      if (raw.priceBasis === 'DAY_CLOSE') notes.set(sym, {session: istDateWeekday(raw.priceAsOf) || lastSession, ...(raw.closeFrom === 'MINUTE_BARS' ? {fromMinutes: true} : {})});
    } else {
      notes.set(sym, {reason: Number(raw.ltp) > 0
        ? `Only a stored price of ${sym} is at hand, with no earlier close to compare it with.`
        : offMarket ? `The market is closed and no close of ${sym} from the last session is stored.` : `No price of ${sym} came back from Kite.`});
    }
  }
  for (const row of indexRows) {
    const sym = String(row?.symbol || '').toUpperCase();
    const last = row?.last_session;
    const pct = offMarket ? last?.change_pct : row?.percent_change;
    if (!sym || typeof pct !== 'number' || !Number.isFinite(pct)) continue;
    moves.set(sym, pct);
    notes.set(sym, offMarket ? {session: istDateWeekday(last?.date) || lastSession} : {});
  }
  for (const sym of asked) {
    if (moves.has(sym) || notes.has(sym)) continue;
    notes.set(sym, {reason: priceFailed ? `The price read failed, so the move of ${sym} is not known.` : prices ? `The price read did not answer for ${sym}.` : `The price of ${sym} is still being read.`});
  }
  return {moves, notes};
}

const ms = (iso: string | null | undefined) => Date.parse(String(iso)) || 0;
const newestFirst = (a: StoryView, b: StoryView) => ms(b.publishedAt) - ms(a.publishedAt);

/** T-3099: a story at least this many outlets carry is what the market is talking about. */
export const WIDELY_REPORTED_OUTLETS = 3;
export const widelyReported = (story: StoryView) => story.outletCount >= WIDELY_REPORTED_OUTLETS;

/** T-3814 (live 17 Nov: "NIFTY 87 stories" in one drawer): the stories a symbol's drawer opens with, the few that
 *  matter first (official, high impact, carried by WIDELY_REPORTED_OUTLETS or more), then the newest, up to n; the
 *  rest newest first under "more". Nothing is dropped. */
export const DRAWER_LEAD = 6;
export function leadStories(stories: readonly StoryView[], n = DRAWER_LEAD): {lead: StoryView[]; rest: StoryView[]} {
  const sorted = [...stories].sort(newestFirst);
  const key = (s: StoryView) => Boolean(s.marks?.official || s.marks?.high || widelyReported(s));
  const lead = [...sorted.filter(key), ...sorted.filter((s) => !key(s))].slice(0, n);
  const taken = new Set(lead.map((s) => s.key));
  return {lead: lead.sort(newestFirst), rest: sorted.filter((s) => !taken.has(s.key))};
}

/** What a news symbol is (T-2490): one rule. An index (NIFTY50, NIFTYBANK, BANKNIFTY, SENSEX, ...), a commodity (XAUUSD,
 *  CRUDEOIL, ...), a currency pair (USDINR, EURUSD, ...) or a stock. Indices and commodities are market news, not stocks. */
export type SymbolKind = 'index' | 'commodity' | 'currency' | 'stock';
// the feed's other index tags (NIFTY50, NIFTYBANK, NIFTYIT, INDIAVIX, world indices); the recorded ones: lib/indices
const INDEX_NAME = /^(NIFTY(\d+|BANK|IT|NEXT50|FIN|MIDCAP\d*)?|INDIAVIX|DJI|SPX|NDX|IXIC|FTSE|DAX|NIKKEI|HSI)$/;
const COMMODITY_NAME = /^(X(AU|AG|PT|PD)[A-Z]{3}|GOLD|SILVER|CRUDEOIL|BRENT|WTI|NATURALGAS|COPPER|ALUMINIUM|ZINC|NICKEL|LEAD)$/;
const CURRENCY = new Set(['USD', 'INR', 'EUR', 'GBP', 'JPY', 'CNY', 'AUD', 'CAD', 'CHF', 'SGD', 'HKD', 'AED']);
export function symbolKind(symbol: string): SymbolKind {
  const s = String(symbol || '').trim().toUpperCase();
  if (isIndex(s) || INDEX_NAME.test(s)) return 'index';   // T-3660: every recorded index, plus the world indices
  if (COMMODITY_NAME.test(s)) return 'commodity';
  if (/^[A-Z]{6}$/.test(s) && CURRENCY.has(s.slice(0, 3)) && CURRENCY.has(s.slice(3))) return 'currency';
  return 'stock';
}

export interface Mine {positions?: string[]; holdings?: string[]; ideas?: string[]; moves?: ReadonlyMap<string, number>; notes?: ReadonlyMap<string, MoveNote>}

const WHY: Record<Tie, (s: string) => string> = {
  position: (s) => `You have an open position in ${s}`,
  holding: (s) => `You hold ${s}`,
  idea: (s) => `${s} is in a live MarketMind idea today`,
  other: () => 'A stock you do not hold or watch',
};

const tieSets = (mine: Mine): Record<Exclude<Tie, 'other'>, Set<string>> => ({position: new Set(mine.positions || []), holding: new Set(mine.holdings || []), idea: new Set(mine.ideas || [])});

/** One symbol's row (the one builder): its ties, why it touches you, its move, its stories newest first. */
function rowOf(symbol: string, list: ReadonlyArray<StoryView>, mine: Mine): SymbolRow {
  const sets = tieSets(mine);
  const ties = TIES.filter((t) => t !== 'other' && sets[t].has(symbol));
  const tie: Tie = ties[0] || 'other';
  const sorted = [...list].sort(newestFirst);
  const pct = mine.moves?.has(symbol) ? (mine.moves.get(symbol) as number) : null;
  const note = mine.notes?.get(symbol) || {};
  const reason = note.reason || (tie === 'other' ? OTHER_NOT_PRICED : `The price of ${symbol} has not been read yet.`);
  return {symbol, tie, ties: ties.length ? ties : ['other'], why: ties.length === 2 && ties[0] === 'position' && ties[1] === 'holding'
    ? `You hold ${symbol} and have an open position in it` : WHY[tie](symbol),
  move: {pct, text: moveText(pct, note.session), session: note.session || '', reason: pct === null ? reason : '', ...(pct !== null && note.fromMinutes ? {fromMinutes: true} : {})},
  stories: sorted, newestAt: sorted[0]?.publishedAt || null, india: sorted.some((s) => s.india)};
}

/** Owner, 7 Nov 2026: "i see only M&M". The card answers per symbol from one server read, not from whichever pages of
 *  the feed happened to load. T-3952: that read covers the page's chosen window, so the words name no fixed span. */
export const HOLDINGS_NEWS_LIMIT = 200;
export const NO_STORY_LINE = 'No story in this window';
/** T-3952 reopened (live 19 Nov 2026: '7 days' re-issued the names read, but '6 stocks 189 stories' and '3 stocks 7
 *  stories' stood at 3 days and at 7): the names read took the newest HOLDINGS_NEWS_LIMIT stories only, the same 200 in
 *  both windows (296 and 524 stories), and today's ideas were counted from the feed's loaded pages, which a window
 *  does not change. The names read now covers your ideas too and takes every page of the window, up to this many. */
export const NAMES_NEWS_PAGES = 6;

/** The offsets of the names read's pages once its first page has said how many stories the window holds. */
export function namesOffsets(total: number | null | undefined): number[] {
  const pages = Math.max(1, Math.min(NAMES_NEWS_PAGES, Math.ceil((Number(total) || 0) / HOLDINGS_NEWS_LIMIT)));
  return Array.from({length: pages}, (_, i) => i * HOLDINGS_NEWS_LIMIT);
}

/** Every name an index goes by in a headline, from its one label (INDICES): "Bank NIFTY" -> BANK NIFTY, BANKNIFTY,
 *  NIFTY BANK and its F&O root. [] for a stock. */
export function indexNames(symbol: string): string[] {
  const index = (INDICES as ReadonlyArray<{symbol: string; label: string}>).find((i) => i.symbol === symbol);
  if (!index) return [];
  const label = index.label.toUpperCase();
  const before = /^(\w+) NIFTY$/.exec(label);
  return [...new Set([symbol, label, label.replace(/ /g, ''), ...(before ? [`NIFTY ${before[1]}`] : [])])];
}

/** The symbols of your positions, holdings and today's ideas in one sorted `about` value (with each index's names):
 *  one stable read for both cards, whatever order the reads answered in. '' when you have none: nothing is asked.
 *  The broker takes at most 2,000 characters of `about` (knowledge_controller): every stock you hold or trade is
 *  always in it, the ideas' stocks in name order while they fit ABOUT_MAX (the rest are still counted from the feed). */
export const ABOUT_MAX = 1900;
export function holdingsAbout(mine: Pick<Mine, 'positions' | 'holdings' | 'ideas'>): string {
  const names = (list: ReadonlyArray<string>) => list.flatMap((s) => [s, ...indexNames(s)]);
  const asked = new Set(names([...(mine.positions || []), ...(mine.holdings || [])]));
  let size = [...asked].join(',').length;
  for (const name of names([...(mine.ideas || [])].sort())) {
    if (asked.has(name)) continue;
    if (size + 1 + name.length > ABOUT_MAX) break;
    asked.add(name);
    size += 1 + name.length;
  }
  return [...asked].sort().join(',');
}

/** The stories on one symbol of yours. An index is rarely tagged, so its headline names count; the bare word NIFTY
 *  inside another index's name ("Nifty Bank") is not NIFTY. */
export function storiesOnSymbol(stories: ReadonlyArray<StoryView>, symbol: string): StoryView[] {
  const names = indexNames(symbol);
  if (!names.length) return storiesOn(stories, symbol) as StoryView[];
  // another index's names are cut first, except a name inside this index's own (NIFTY in NIFTY 50, SENSEX in SENSEX 50)
  const others = (INDICES as ReadonlyArray<{symbol: string}>).filter((i) => i.symbol !== symbol)
    .flatMap((i) => indexNames(i.symbol)).filter((n) => !names.some((own) => own.includes(n)));
  const byKey = new Map(stories.map((s) => [s.key, s]));
  const cut = stories.map((s) => ({...s, title: others.reduce((t, n) => t.split(n).join(' '), String(s.title || '').toUpperCase())}));
  return (storiesOn(cut, symbol, names) as StoryView[]).map((s) => byKey.get(s.key) as StoryView);
}

export type HoldingsRead = 'ok' | 'loading' | 'failed' | 'cut';
const NOT_CHECKED: Record<Exclude<HoldingsRead, 'ok'>, string> = {
  loading: 'Checking the news\u2026',
  failed: 'The news read failed, so this was not checked',
  cut: 'No story among the newest read; more stories exist',
};

/** One row for EVERY symbol you hold or trade: its stories, or plainly that none was found, or why it was not checked. */
export function holdingLines(stories: ReadonlyArray<StoryView>, mine: Mine, read: HoldingsRead): SymbolRow[] {
  const symbols = [...new Set([...(mine.positions || []), ...(mine.holdings || [])])];
  const unique = [...new Map(stories.map((s) => [s.key, s])).values()];
  const rows = symbols.map((symbol) => {
    const row = rowOf(symbol, storiesOnSymbol(unique, symbol), mine);
    return row.stories.length ? row : {...row, note: read === 'ok' ? NO_STORY_LINE : NOT_CHECKED[read]};
  });
  return rows.sort((a, b) => Number(!a.stories.length) - Number(!b.stories.length) || TIES.indexOf(a.tie) - TIES.indexOf(b.tie)
    || ms(b.newestAt) - ms(a.newestAt) || a.symbol.localeCompare(b.symbol));
}

/** T-3952: how far the names read has come. `first`: its first page (undefined while it is read); `more`: its later
 *  pages. Every page answered and none left = ok; a page still being read = loading; a later page that failed or more
 *  stories than NAMES_NEWS_PAGES hold = cut (a name with no story then says more stories exist, never "no story"). */
export function namesReadState(first: {page?: {hasMore?: boolean} | null} | undefined, firstFailed: boolean,
  more: ReadonlyArray<{data?: unknown; isError?: boolean}> = []): HoldingsRead {
  if (!first) return firstFailed ? 'failed' : 'loading';
  if (more.some((q) => q.isError)) return 'cut';
  if (more.some((q) => !q.data)) return 'loading';
  const last = (more.length ? more[more.length - 1].data : first) as {page?: {hasMore?: boolean} | null};
  return last?.page?.hasMore ? 'cut' : 'ok';
}

/** T-3952: the page's view with both cards of your names answered from the names read (`stories`: its pages, then the
 *  feed's): a row for every stock you hold or trade, and today's ideas' stocks with a story in the chosen window. */
export function namesView(grouped: NewsView, stories: ReadonlyArray<StoryView>, mine: Mine, read: HoldingsRead): NewsView {
  const unique = [...new Map(stories.map((s) => [s.key, s])).values()];
  return {...grouped, mine: holdingLines(unique, mine, read), watch: groupBySymbol(unique, mine).watch};
}

/** The page's grouped, ranked view. */
export function groupBySymbol(stories: ReadonlyArray<StoryView>, mine: Mine = {}): NewsView {
  const sets = tieSets(mine);
  const bySym = new Map<string, StoryView[]>();
  const market: StoryView[] = [];
  // an index, commodity or currency is a row only when it is yours (an index position); otherwise the story is market news
  const rowSymbols = (story: StoryView) => story.symbols.filter((sym) => symbolKind(sym) === 'stock' || Object.values(sets).some((set) => set.has(sym)));
  for (const story of stories) {
    const named = rowSymbols(story);
    if (!named.length) { market.push(story); continue; }
    // T-3099 (owner: "duplicate"): a story naming ten stocks drew ten rows with one headline. It sits under each stock of
    // yours; with none of yours, once, under the first stock it names.
    const yours = named.filter((sym) => Object.values(sets).some((set) => set.has(sym)));
    for (const sym of yours.length ? yours : named.slice(0, 1)) {
      const list = bySym.get(sym) || [];
      if (!list.some((s) => s.key === story.key)) list.push(story);
      bySym.set(sym, list);
    }
  }
  // owner 16 Nov 2026: a list article that only mentions a stock is "also mentioned in" on that stock's row (a row of
  // yours is drawn for it), never one of its stories
  const alsoIn = new Map<string, StoryView[]>();
  for (const story of stories) {
    for (const sym of story.mentions || []) {
      if (!bySym.has(sym) && !Object.values(sets).some((set) => set.has(sym))) continue;
      const list = alsoIn.get(sym) || [];
      if (!list.some((s) => s.key === story.key)) list.push(story);
      alsoIn.set(sym, list);
    }
  }
  for (const sym of alsoIn.keys()) if (!bySym.has(sym)) bySym.set(sym, []);
  const rows: SymbolRow[] = [...bySym].map(([symbol, list]) => ({...rowOf(symbol, list, mine), ...(alsoIn.has(symbol) ? {alsoIn: alsoIn.get(symbol)} : {})}));
  rows.sort((a, b) => TIES.indexOf(a.tie) - TIES.indexOf(b.tie) || ms(b.newestAt) - ms(a.newestAt) || a.symbol.localeCompare(b.symbol));
  const mineRows = rows.filter((r) => r.tie === 'position' || r.tie === 'holding');
  const watchRows = rows.filter((r) => r.tie === 'idea');
  return {mine: mineRows, watch: watchRows, other: rows.filter((r) => r.tie === 'other'),
    market: market.sort((x, y) => Number(widelyReported(y)) - Number(widelyReported(x))
      || Number(Boolean(y.india)) - Number(Boolean(x.india)) || newestFirst(x, y))};
}

/** The symbols the page should ask prices for: every stock of yours in the news that Kite's holdings did not already
 *  price, capped so one batched read stays small. */
export function symbolsNeedingPrice(view: Pick<NewsView, 'mine' | 'watch'> & {other?: ReadonlyArray<SymbolRow>}, have: ReadonlyMap<string, number>, cap = OWN_PRICED, otherCap = OTHER_PRICED): string[] {
  // an index's move comes from the index read the shell already makes, never from a stock price read
  const own = [...view.mine, ...view.watch].map((r) => r.symbol).filter((s) => !have.has(s) && symbolKind(s) !== 'index').slice(0, cap);
  // T-3881 (17 Nov in session: BANKBARODA, INDUSINDBK, ABB, YESBANK, CUMMINSIND each 'move n/a' under Other stocks
  // while Home showed their moves): the other stocks the card shows before "more" join the same one batched read
  const other = (view.other || []).filter((r) => r.stories.length).map((r) => r.symbol)
    .filter((s) => !have.has(s) && symbolKind(s) === 'stock').slice(0, otherCap);
  return [...new Set([...own, ...other])];
}
