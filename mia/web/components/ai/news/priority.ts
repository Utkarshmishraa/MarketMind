// T-2448 / T-2490 (owner 30 Oct 2026: "look at the screen and understand what has to be done"): News grouped BY SYMBOL
// and ranked by what touches the trader, pure (no DOM, no fetch). Stories already mapped (./model StoryView, with the NSE
// `symbols` each is matched to) plus the trader's own symbols in; out:
//   mine    one row per stock you have an open position in or hold (positions first, then holdings)
//   watch   one row per stock on your outside-call watchlist or in a live MarketMind idea today (watchlist first)
//   other   one row per other stock in the news
//   india   stories that name no stock but have a channel into Indian markets
//   market  every other story that names no stock
// A symbol's tie is its highest one (position > holding > watchlist > idea > other); inside a section rows go by tie,
// then the newest story first. A row holds EVERY loaded story naming its symbol (newest first), so its count is honest.
// The stock's move today: Kite's own day change for a holding, else the batched price read the page already has;
// nothing is invented ("move today not available"). Read only: nothing here is an order, approves or sizes a trade.
import type {StoryView} from './model';

export type Tie = 'position' | 'holding' | 'watchlist' | 'idea' | 'other';
export const TIES: readonly Tie[] = ['position', 'holding', 'watchlist', 'idea', 'other'];
/** the one word per tie, on the row chip */
export const TIE_WORD: Record<Tie, string> = {position: 'Position', holding: 'Holding', watchlist: 'Watchlist', idea: 'Idea', other: 'In the news'};
export const MOVE_UNAVAILABLE = 'move today not available';

export interface StockMove {pct: number | null; text: string}
export interface SymbolRow {symbol: string; tie: Tie; ties: Tie[]; why: string; move: StockMove; stories: StoryView[]; newestAt: string | null; india: boolean}
export interface NewsView {
  mine: SymbolRow[];
  watch: SymbolRow[];
  other: SymbolRow[];
  india: StoryView[];
  market: StoryView[];
  /** distinct stories naming a stock in mine or watch */
  touching: number;
}

/** "RELIANCE26NOVFUT" / "NIFTY2511324500CE" / "RELIANCE" -> the stock or index it is about ("RELIANCE", "NIFTY"). */
export const underlyingOf = (tradingsymbol: unknown): string => {
  const m = /^[A-Z][A-Z&-]*/.exec(String(tradingsymbol ?? '').trim().toUpperCase());
  return m ? m[0] : '';
};

const symbolSet = (list: ReadonlyArray<unknown>, derive = false) => new Set(list
  .map((s) => (derive ? underlyingOf(s) : String(s ?? '').trim().toUpperCase())).filter(Boolean));

/** Symbols of the open Kite positions (GET /broker/kite/positions net rows with a quantity): the underlying of each contract. */
export function positionSymbols(kiteBody: unknown): string[] {
  const net = (kiteBody as {net?: unknown[]} | null | undefined)?.net;
  return [...symbolSet((Array.isArray(net) ? net : [])
    .filter((r) => r && typeof r === 'object' && Number((r as {quantity?: unknown}).quantity) !== 0)
    .map((r) => (r as {tradingsymbol?: unknown}).tradingsymbol), true)];
}

/** Symbols of the held shares (Kite holdings rows). */
export function holdingSymbols(rows: ReadonlyArray<unknown> | null | undefined): string[] {
  return [...symbolSet((rows || []).filter((r) => r && Number((r as {quantity?: unknown}).quantity) > 0)
    .map((r) => (r as {symbol?: unknown; tradingsymbol?: unknown}).symbol || (r as {tradingsymbol?: unknown}).tradingsymbol))];
}

/** Underlyings of the open outside calls (GET outside-calls/watchlist cards: WATCHING or BOUGHT). */
export function watchlistSymbols(body: unknown): string[] {
  const cards = (body as {cards?: unknown[]} | null | undefined)?.cards;
  return [...symbolSet((Array.isArray(cards) ? cards : []).map((c) => (c as {tradingsymbol?: unknown})?.tradingsymbol), true)];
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
export const moveText = (pct: number | null | undefined): string => {
  const t = movePct(pct);
  return t ? `${t} today` : MOVE_UNAVAILABLE;
};

const ms = (iso: string | null | undefined) => Date.parse(String(iso)) || 0;
const newestFirst = (a: StoryView, b: StoryView) => ms(b.publishedAt) - ms(a.publishedAt);

/** What a news symbol is (T-2490): one rule. An index (NIFTY50, NIFTYBANK, BANKNIFTY, SENSEX, ...), a commodity (XAUUSD,
 *  CRUDEOIL, ...), a currency pair (USDINR, EURUSD, ...) or a stock. Indices and commodities are market news, not stocks. */
export type SymbolKind = 'index' | 'commodity' | 'currency' | 'stock';
const INDEX_NAME = /^(NIFTY(\d+|BANK|IT|NEXT50|FIN|MIDCAP\d*)?|BANKNIFTY|FINNIFTY|MIDCPNIFTY|SENSEX|BANKEX|INDIAVIX|DJI|SPX|NDX|IXIC|FTSE|DAX|NIKKEI|HSI)$/;
const COMMODITY_NAME = /^(X(AU|AG|PT|PD)[A-Z]{3}|GOLD|SILVER|CRUDEOIL|BRENT|WTI|NATURALGAS|COPPER|ALUMINIUM|ZINC|NICKEL|LEAD)$/;
const CURRENCY = new Set(['USD', 'INR', 'EUR', 'GBP', 'JPY', 'CNY', 'AUD', 'CAD', 'CHF', 'SGD', 'HKD', 'AED']);
export function symbolKind(symbol: string): SymbolKind {
  const s = String(symbol || '').trim().toUpperCase();
  if (INDEX_NAME.test(s)) return 'index';
  if (COMMODITY_NAME.test(s)) return 'commodity';
  if (/^[A-Z]{6}$/.test(s) && CURRENCY.has(s.slice(0, 3)) && CURRENCY.has(s.slice(3))) return 'currency';
  return 'stock';
}

export interface Mine {positions?: string[]; holdings?: string[]; watchlist?: string[]; ideas?: string[]; moves?: ReadonlyMap<string, number>}

const WHY: Record<Tie, (s: string) => string> = {
  position: (s) => `You have an open position in ${s}`,
  holding: (s) => `You hold ${s}`,
  watchlist: (s) => `${s} is on your outside-call watchlist`,
  idea: (s) => `${s} is in a live MarketMind idea today`,
  other: () => 'A stock you do not hold or watch',
};

/** The page's grouped, ranked view. */
export function groupBySymbol(stories: ReadonlyArray<StoryView>, mine: Mine = {}): NewsView {
  const sets: Record<Exclude<Tie, 'other'>, Set<string>> = {position: new Set(mine.positions || []), holding: new Set(mine.holdings || []),
    watchlist: new Set(mine.watchlist || []), idea: new Set(mine.ideas || [])};
  const moves = mine.moves || new Map<string, number>();
  const bySym = new Map<string, StoryView[]>();
  const india: StoryView[] = [], market: StoryView[] = [];
  // an index, commodity or currency is a row only when it is yours (an index position); otherwise the story is market news
  const rowSymbols = (story: StoryView) => story.symbols.filter((sym) => symbolKind(sym) === 'stock' || Object.values(sets).some((set) => set.has(sym)));
  for (const story of stories) {
    const named = rowSymbols(story);
    if (!named.length) { (story.india ? india : market).push(story); continue; }
    for (const sym of named) {
      const list = bySym.get(sym) || [];
      if (!list.some((s) => s.key === story.key)) list.push(story);
      bySym.set(sym, list);
    }
  }
  const rows: SymbolRow[] = [...bySym].map(([symbol, list]) => {
    const ties = TIES.filter((t) => t !== 'other' && sets[t].has(symbol));
    const tie: Tie = ties[0] || 'other';
    const sorted = [...list].sort(newestFirst);
    const pct = moves.has(symbol) ? (moves.get(symbol) as number) : null;
    return {symbol, tie, ties: ties.length ? ties : ['other'], why: ties.length === 2 && ties[0] === 'position' && ties[1] === 'holding'
      ? `You hold ${symbol} and have an open position in it` : WHY[tie](symbol),
    move: {pct, text: moveText(pct)}, stories: sorted, newestAt: sorted[0]?.publishedAt || null, india: sorted.some((s) => s.india)};
  });
  rows.sort((a, b) => TIES.indexOf(a.tie) - TIES.indexOf(b.tie) || ms(b.newestAt) - ms(a.newestAt) || a.symbol.localeCompare(b.symbol));
  const mineRows = rows.filter((r) => r.tie === 'position' || r.tie === 'holding');
  const watchRows = rows.filter((r) => r.tie === 'watchlist' || r.tie === 'idea');
  const touching = new Set([...mineRows, ...watchRows].flatMap((r) => r.stories.map((s) => s.key))).size;
  return {mine: mineRows, watch: watchRows, other: rows.filter((r) => r.tie === 'other'),
    india: india.sort(newestFirst), market: market.sort(newestFirst), touching};
}

/** The stocks of yours (mine + watch rows) with a move today known, biggest move (either way) first. */
export function biggestMove(view: Pick<NewsView, 'mine' | 'watch'>): SymbolRow | null {
  const known = [...view.mine, ...view.watch].filter((r) => typeof r.move.pct === 'number');
  return known.sort((a, b) => Math.abs(b.move.pct as number) - Math.abs(a.move.pct as number))[0] || null;
}

/** The symbols the page should ask prices for: every stock of yours in the news that Kite's holdings did not already
 *  price, capped so one batched read stays small. */
export function symbolsNeedingPrice(view: Pick<NewsView, 'mine' | 'watch'>, have: ReadonlyMap<string, number>, cap = 20): string[] {
  return [...view.mine, ...view.watch].map((r) => r.symbol).filter((s) => !have.has(s)).slice(0, cap);
}
