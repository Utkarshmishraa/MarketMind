// T-2448 (owner 30 Oct 2026): News ranked by what touches the trader, pure (no DOM, no fetch). Stories already mapped
// (./model StoryView, with the NSE `symbols` each is matched to) plus the trader's own symbols in; three groups out:
//   1. "Your positions and holdings"  a story names a stock you hold or have an open position in (act now / watch)
//   2. "Your watchlist and today's ideas"  a story names a stock on your outside-call watchlist or in a live MarketMind idea
//   3. "The market"  everything else (index, sector and world stories)
// A story sits in the highest group it qualifies for; inside a group the newest comes first (undated last). The stock's
// move today sits beside each story: Kite's own day change for a holding, else the batched price read the page already
// has; nothing is invented ("not available" when no price). Read only: nothing here is an order, and nothing here
// approves or sizes a trade.
import type {StoryView} from './model';

export type NewsGroupId = 'mine' | 'watch' | 'market';
export interface StockMove {pct: number | null; text: string}
export interface RankedStory {story: StoryView; why: string; stock: string | null; move: StockMove | null}
export interface NewsGroup {id: NewsGroupId; title: string; hint: string; stories: RankedStory[]}

export const GROUP_TEXT: Record<NewsGroupId, {title: string; hint: string}> = {
  mine: {title: 'Your positions and holdings', hint: 'Stories about stocks you hold or have an open position in'},
  watch: {title: 'Your watchlist and today\'s ideas', hint: 'Stories about stocks on your outside-call watchlist or in a live MarketMind idea'},
  market: {title: 'The market', hint: 'Index, sector and world stories'},
};
export const MOVE_UNAVAILABLE = 'move today not available';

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
};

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

export const moveText = (pct: number | null | undefined): string => (typeof pct === 'number' && Number.isFinite(pct)
  ? `${pct >= 0 ? '+' : '−'}${Math.abs(pct).toFixed(2)}% today` : MOVE_UNAVAILABLE);

const publishedMs = (s: StoryView) => Date.parse(String(s.publishedAt)) || 0;
const newestFirst = (a: RankedStory, b: RankedStory) => publishedMs(b.story) - publishedMs(a.story);

export interface Mine {positions?: string[]; holdings?: string[]; watchlist?: string[]; ideas?: string[]; moves?: Map<string, number>}

/** The grouped, ranked board. Empty groups are left out. */
export function rankStories(stories: ReadonlyArray<StoryView>, mine: Mine = {}): NewsGroup[] {
  const pos = new Set(mine.positions || []), held = new Set(mine.holdings || []);
  const wl = new Set(mine.watchlist || []), ideas = new Set(mine.ideas || []);
  const moves = mine.moves || new Map<string, number>();
  const groups: Record<NewsGroupId, RankedStory[]> = {mine: [], watch: [], market: []};
  const first = (story: StoryView, test: (sym: string) => boolean) => story.symbols.find(test) || null;
  for (const story of stories) {
    let id: NewsGroupId = 'market', stock: string | null = null, why = '';
    const p = first(story, (s) => pos.has(s)), h = first(story, (s) => held.has(s));
    const w = first(story, (s) => wl.has(s)), i = first(story, (s) => ideas.has(s));
    if (p || h) { id = 'mine'; stock = p || h; why = p && h ? `You hold ${p} and have an open position in it` : p ? `You have an open position in ${p}` : `You hold ${h}`; }
    else if (w || i) { id = 'watch'; stock = w || i; why = w ? `${w} is on your outside-call watchlist` : `${i} is in a live MarketMind idea today`; }
    else { stock = story.symbols[0] || null; why = story.india ? 'Can move Indian markets' : stock ? 'A stock you do not hold' : 'Market-wide'; }
    const pct = stock && moves.has(stock) ? (moves.get(stock) as number) : null;
    groups[id].push({story, why, stock, move: stock ? {pct, text: moveText(pct)} : null});
  }
  return (['mine', 'watch', 'market'] as const).filter((id) => groups[id].length)
    .map((id) => ({id, ...GROUP_TEXT[id], stories: groups[id].sort(newestFirst)}));
}

/** The symbols the page should ask prices for: every symbol of a story in group 1 or 2 that Kite's holdings did not already
 *  price, capped so one batched read stays small. */
export function symbolsNeedingPrice(groups: ReadonlyArray<NewsGroup>, have: ReadonlyMap<string, number>, cap = 20): string[] {
  const want: string[] = [];
  for (const g of groups) if (g.id !== 'market') for (const r of g.stories) if (r.stock && !have.has(r.stock) && !want.includes(r.stock)) want.push(r.stock);
  return want.slice(0, cap);
}
