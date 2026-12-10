// T-2507 wave 1 (audit M10): the ONE matcher of news stories to NSE symbols. The News page groups by it (home of the
// stories) and filters to one symbol (/news?symbol=, the link the Options and other pages give), Holdings lists the stories
// on what you hold and the Dashboard counts the stories on your trades and ideas. Pure; no fetch.
// Was: dashboard/template.js mySymbols / tickersOf / newsView's filter, portfolio/holdings-view.js newsBySymbol,
// ai/news/model.ts symbols mapping and the News grouping's symbol list.

// A served JSON body: its fields are read as the server sends them.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Served = Record<string, any>;
const SYMBOL = /^[A-Z0-9&_.-]{1,30}$/;
// T-4084: the AI service tags two indices by its market names; every page knows them by their F&O root. This is the one
// map (the other indices are tagged by their root already: aiad.news.sources).
const MARKET_TAGS: Readonly<Record<string, string>> = {NIFTY50: 'NIFTY', NIFTYBANK: 'BANKNIFTY'};
const word = (t: unknown): string => {
  const raw = String(typeof t === 'string' ? t : (t as Served)?.symbol || (t as Served)?.ticker || '').trim().toUpperCase();
  return MARKET_TAGS[raw] || raw;
};

/** The names a news read asks about for one symbol: the symbol and, for an index, the AI service's tag for it. */
export function aboutNames(symbol: string): string[] {
  return [symbol, ...Object.keys(MARKET_TAGS).filter(tag => MARKET_TAGS[tag] === symbol)];
}

/** The NSE symbols a story names: the mapped story's `symbols`, else the feed item's `tickers` (strings or
 *  {symbol | ticker}); upper case, valid symbols only, each once, in the story's order. */
export function storySymbols(story: Served | null | undefined): string[] {
  const raw: unknown[] = Array.isArray(story?.symbols) ? story.symbols : Array.isArray(story?.tickers) ? story.tickers : [];
  return [...new Set(raw.map(word).filter(s => SYMBOL.test(s)))];
}

/** Symbol -> the stories naming it, in the stories' order (each story once per symbol). With `symbols`, only those. */
/** The stocks a story only mentions (the news service's `mentions`: named in a list article, not its subject), upper
 *  case, never one of its own symbols. Owner 16 Nov 2026: such a story is "also mentioned in" for that stock, never
 *  its main story, and never counted as news about it. */
export function storyMentions(story: Served | null | undefined): string[] {
  const own = new Set(storySymbols(story));
  return [...new Set((Array.isArray(story?.mentions) ? story.mentions : []).map((m: unknown) => String(m).toUpperCase()).filter((m: string) => m && !own.has(m)))];
}

/** symbol -> the stories that only mention it (storyMentions), for `symbols` (all when null). */
export function storiesMentioning<S extends Served>(stories: readonly S[] | null | undefined, symbols: Iterable<unknown> | null = null): Map<string, S[]> {
  const want = symbols ? new Set([...symbols].map(s => String(s).toUpperCase())) : null;
  const out = new Map<string, S[]>();
  for (const story of stories || []) {
    for (const sym of storyMentions(story)) {
      if (want && !want.has(sym)) continue;
      out.set(sym, [...(out.get(sym) || []), story]);
    }
  }
  return out;
}

export function storiesAbout<S extends Served>(stories: readonly S[] | null | undefined, symbols: Iterable<unknown> | null = null): Map<string, S[]> {
  const want = symbols ? new Set([...symbols].map(s => String(s).toUpperCase())) : null;
  const out = new Map<string, S[]>();
  for (const story of stories || []) {
    for (const sym of storySymbols(story)) {
      if (want && !want.has(sym)) continue;
      const list = out.get(sym) || [];
      if (!list.includes(story)) list.push(story);
      out.set(sym, list);
    }
  }
  return out;
}

/** The stories about one symbol (the News page's `?symbol=` filter): those tagged with it. Tags come from the AI service's
 *  one name matcher (aiad.news.collector), which tells a company from a word that only looks like it (T-3571) and one
 *  index from another; no page matches a headline. Story order kept; [] for no symbol. */
export function storiesOn<S extends Served>(stories: readonly S[] | null | undefined, symbol: unknown): S[] {
  const sym = String(symbol || '').trim().toUpperCase();
  if (!SYMBOL.test(sym)) return [];
  const named = new Set(storiesAbout(stories, [sym]).get(sym) || []);
  return (stories || []).filter(s => named.has(s));
}

/** The trader's symbols in Ideas monitor: the underlyings of the open trades and of the ideas waiting. */
export function monitorSymbols(monitor: Served | null | undefined): string[] {
  const {trades, ideas} = monitorSymbolSets(monitor);
  return [...new Set([...trades, ...ideas])];
}

/** The monitor's symbols kept apart: open trades (`active`) and waiting trade ideas (`queue`), each upper-case, once. */
export function monitorSymbolSets(monitor: Served | null | undefined): {trades: string[]; ideas: string[]} {
  const under = (v: unknown): string => String(v || '').toUpperCase().match(/^[A-Z&-]+/)?.[0] || '';
  const trades = new Set<string>();
  const ideas = new Set<string>();
  for (const row of monitor?.active || []) {
    const s = row.underlying || row.symbol || under(row.tradingsymbol);
    if (s) trades.add(String(s).toUpperCase());
  }
  for (const item of monitor?.queue?.items || []) {
    const s = item.symbol || item.payload?.contract?.underlying || under(item.payload?.contract?.tradingsymbol);
    if (s) ideas.add(String(s).toUpperCase());
  }
  return {trades: [...trades], ideas: [...ideas]};
}
