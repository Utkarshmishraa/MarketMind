// T-1403 P7 / T-2490 / T-2507 (design 8.2, "Which stories touch my trades, watchlist and the market?"): the News KPI strip,
// pure (unit-tested in tests/t2490-news-view.test.ts), one tile per card in the cards' order, then freshness:
//   1 Your trades and holdings  your positions and holdings in the news (stocks), and in how many stories
//   2 Today's ideas             today's ideas in the news (stocks)
//   3 Market-wide               stories that name no stock (a channel into Indian markets first)
//   4 Newest                    how long ago the newest story shown was published
//   5 Feed                      is the news feed being read (failed sources by name in its drawer, outlets that answered)
// Each stock's move today is on its row. Counting and wording only: stories, tickers and India channels come from the
// server; moves from Kite / the price read.
import type {NewsPageBody} from '@/hooks/useNews';
import {storedReadWhy} from './intel';
import {failedSources, failureCounts, type FailedSource, type StoryView} from './model';
import {type NewsView, type SymbolRow} from './priority';

type Body = NewsPageBody & {fetchedAt?: string; ingestion?: {refreshing?: boolean; sourceCount?: number; errors?: unknown[]; sources?: unknown[]};
  freshness?: {source?: string | null; reason?: string | null} | null};
export interface NewsKpi {
  id: string; label: string; value: string | null; unit?: string; change?: string; changeValue?: number; changeKind?: 'price' | 'money';
  reason?: string; loading?: boolean;
  /** the shared shell session is verified off-market; last-fetch age is historical context */
  closed?: boolean;
  /** the Feed KPI: each source that failed, named (T-1435), and the outlets that answered */
  failures?: FailedSource[];
  outlets?: number | null;
  asOf?: string | null; staleAfterS?: number; state?: 'ok' | 'act' | 'crit' | 'dec' | 'info'; help: string; source: string;
}

/** T-4218 (live 19 Nov 2026: "Partial · 2 failed" named nothing): the failed feeds by name, the first three and how many
 *  more. The tile's line has room for "2 failed" only, so the names are in its hover; the drawer names each source with
 *  its reason. */
export function failedNamesLine(failures: ReadonlyArray<FailedSource>): string {
  return `${failures.slice(0, 3).map((f) => f.source).join(', ')}${failures.length > 3 ? ` +${failures.length - 3} more` : ''}`;
}

/** The stale limit of the feed: it is re-read every minute; 15 minutes without a fetch is stale. */
export const NEWS_STALE_AFTER_S = 900;

/** T-2572: each News KPI tile's (?) text, the one place: what the number is and where it comes from, then what to do when
 *  it is amber or red. Plain words only (tests/t2567-kpi-help.test.js). */
export const NEWS_KPI_HELP = Object.freeze({
  yours: 'Your positions and holdings named in stories, from the news feed. Amber: at least one.',
  watch: 'Stocks of today’s ideas named in stories, from the news feed. Never red or amber.',
  market: 'Stories on rates, currency, flows, sectors or indices, from the news feed. Never red.',
  newest: 'Age of the newest story, from the news feed. Never red; a long gap: check Feed.',
  feed: 'Feed read and last answer, from the news service. Amber or red: stopped or late.',
});

const IDS = [
  ['yours', 'Your trades and holdings', NEWS_KPI_HELP.yours, 'Stocks named in the news, matched to your Kite positions and holdings'],
  ['watch', 'Today’s ideas', NEWS_KPI_HELP.watch, 'Stocks named in the news, matched to the trade ideas'],
  ['market', 'Market-wide', NEWS_KPI_HELP.market, 'News stories that name no single stock, with their impact on India'],
  ['newest', 'Newest', NEWS_KPI_HELP.newest, 'The publication time of the newest story shown'],
  ['feed', 'Feed', NEWS_KPI_HELP.feed, 'The news service: when it last read its sources and whether its AI summaries are on'],
] as const;

/** "12" "min ago" / "3" "h ago" from a publication time, or null. */
export function agoParts(iso: string | null | undefined, now: number): {value: string; unit: string} | null {
  const t = Date.parse(String(iso));
  if (!Number.isFinite(t)) return null;
  const mins = Math.max(0, Math.round((now - t) / 60_000));
  return mins >= 120 ? {value: String(Math.round(mins / 60)), unit: 'h ago'} : {value: String(mins), unit: 'min ago'};
}

const newestOf = (stories: ReadonlyArray<StoryView>) => stories.reduce<string | null>((best, s) => (s.publishedAt && Number.isFinite(Date.parse(s.publishedAt))
  && (!best || Date.parse(s.publishedAt) > Date.parse(best)) ? s.publishedAt : best), null);

export interface NewsKpiInput {
  /** the stories shown (filtered), and their by-symbol view */
  stories: ReadonlyArray<StoryView>;
  view: NewsView;
  /** the reads of your positions / holdings / ideas: still loading, read (some may be missing), or none answered */
  mineState?: 'loading' | 'ok' | 'none';
  aiOff?: boolean;
  /** T-1296: 'AI busy · status N s old' when the AI status read was slow (never 'off') */
  aiBusy?: string;
  failed?: boolean;
  now?: number;
  closed?: boolean;
  /** T-3952: set when the window holds more stories on your names than the names read took (`read` of `total`) */
  namesCut?: {read: number; total: number};
}

export function newsKpis(pages: ReadonlyArray<NewsPageBody | undefined>, {stories, view, mineState = 'ok', aiOff = false, aiBusy = '', failed = false, now = Date.now(), closed = false, namesCut}: NewsKpiInput): NewsKpi[] {
  const bodies = pages.filter(Boolean) as Body[];
  const first = bodies[0];
  const [[i0, l0, h0, s0], [i1, l1, h1, s1], [i2, l2, h2, s2], [i3, l3, h3, s3], [i4, l4, h4, s4]] = IDS;
  if (!first) {
    return IDS.map(([id, label, help, source]) => (failed ? {id, label, value: null, reason: 'the news feed did not answer', help, source}
      : {id, label, value: null, loading: true, help, source}));
  }
  const base = {asOf: first.fetchedAt || null, staleAfterS: NEWS_STALE_AFTER_S, closed};
  const ing = first.ingestion || {};
  const failures = failedSources(ing, first.fetchedAt);
  const outlets = ing.sourceCount === undefined ? null : Number(ing.sourceCount);
  // T-3953: a read answered from the older stored headlines is never "OK all read"; the tile says why in the page's words
  const stored = first.freshness?.source === 'server-store';
  const feed = aiOff ? ['Stored', 'AI is off', 'act'] : stored ? ['Stored', storedReadWhy(first.freshness?.reason).short, 'act']
    : ing.refreshing ? ['Refreshing', 'reading sources', 'info']
    : failures.length ? ['Partial', `${failures.length} failed`, 'act']
      : aiBusy ? ['OK', aiBusy, 'info'] : ['OK', outlets ? `${outlets} outlets` : 'all read', 'ok'];
  // T-3814 (owner 17 Nov 2026: "Partial · 2 failed" said nothing): the tile's hover names the kinds that failed; its
  // drawer names each source, why, its last good answer and what the reader misses
  const failedWhat = failures.length && !aiOff && !ing.refreshing ? `Failed: ${failedNamesLine(failures)} (${failureCounts(failures)}) · open for each source and what it costs` : undefined;
  const feedKpi: NewsKpi = {id: i4, label: l4, value: feed[0], change: feed[1], reason: failedWhat, state: feed[2] as NewsKpi['state'], help: h4, source: s4, failures, outlets, ...base};
  const marketKpi: NewsKpi = {id: i2, label: l2, value: String(view.market.length), unit: view.market.length === 1 ? 'story' : 'stories', state: 'info', help: h2, source: s2, ...base};
  const newest = agoParts(newestOf(stories), now);
  const newestKpi: NewsKpi = {id: i3, label: l3, value: newest?.value ?? null, unit: newest?.unit, reason: newest ? undefined : 'no dated story shown', state: 'info', help: h3, source: s3, ...base};

  if (mineState === 'loading') {
    return [{id: i0, label: l0, value: null, loading: true, help: h0, source: s0}, {id: i1, label: l1, value: null, loading: true, help: h1, source: s1},
      marketKpi, newestKpi, feedKpi];
  }
  const noneWhy = 'your positions, holdings and ideas could not be read';
  const stories_ = (rows: ReadonlyArray<SymbolRow>) => new Set(rows.flatMap((r) => r.stories.map((s) => s.key))).size;
  const count = (id: string, label: string, help: string, source: string, rows: ReadonlyArray<SymbolRow>, tone: NewsKpi['state']): NewsKpi =>
    (mineState === 'none' ? {id, label, value: null, reason: noneWhy, help, source, ...base}
      : {id, label, value: String(rows.length), unit: rows.length === 1 ? 'stock' : 'stocks',
        change: `${stories_(rows)} ${stories_(rows) === 1 ? 'story' : 'stories'}`, state: rows.length ? tone : 'info', help, source, ...base,
        // T-3952: counted from the newest stories only when the window holds more than the names read takes
        ...(namesCut ? {reason: `Counted from the newest ${namesCut.read} of ${namesCut.total} stories on your names in this window`} : {})});
  // a line that says "no story" is not a stock in the news
  return [count(i0, l0, h0, s0, view.mine.filter((r) => r.stories.length), 'act'), count(i1, l1, h1, s1, view.watch, 'dec'), marketKpi, newestKpi, feedKpi];
}

/** Rows a card shows before "more" (the rest under "more" in place; every row opens the drawer). T-3099: 6 rows left
 *  half the screen empty under the cards with hundreds of stories waiting behind "more". */
export const ROWS_IN_CARD = 14;

export interface CardPlan {
  /** mine, watch, yours, other, market, none, loading; market-<group> (UI WP-2 N1: market-wide stories by kind); world-<group> */
  id: string;
  title: string;
  urgency: 'act' | 'watch' | 'info';
  count?: number;
  rows?: SymbolRow[];
  stories?: StoryView[];
  /** a one-line state (empty, nothing of yours) or the reason a card is not available (state 'na') */
  line?: string;
  state?: 'na';
  /** the reads of yours that failed, named (honest: a stock you hold may be missing) */
  footer?: string;
}

export interface CardPlanInput {
  status: 'loading' | 'error' | 'ok';
  error?: string;
  loaded: number;
  matching: number;
  refreshing?: boolean;
  noSources?: string;
  mineState?: 'loading' | 'ok' | 'none';
  unread?: string[];
  /** a search, a story filter or one symbol narrows the page: an empty card says nothing matches, not that nothing exists */
  narrowed?: boolean;
  /** the window holds more stories than are loaded: the kind cards count the loaded ones only and say so */
  partial?: {loaded: number; total: number};
}

const titled = (t: string, n: number) => `${t} · ${n}`;

/** The one line the page shows instead of section cards while the feed is read, failed or is empty; null when it has
 *  stories (India and World share it). T-4056: a choice that matches nothing keeps every card, each saying so. */
function feedStateCard({status, error = '', loaded, refreshing = false, noSources = '', narrowed = false}: CardPlanInput): CardPlan[] | null {
  // T-2565 (owner 31 Oct): the feed's first read pending is one titled loading card, never a blank grid. T-4050: the
  // page holds it until the feed AND your positions, holdings, ideas and their stories are read (NewsBoard), so every
  // card arrives at once; a card that grew from a loading line would push the cards under it
  if (status === 'loading') return [{id: 'loading', title: 'Market news', urgency: 'info', line: 'Reading the news feed…'}];
  if (status === 'error') return [{id: 'none', title: 'Market news', urgency: 'info', state: 'na', line: error || 'Could not load market news'}];
  // a choice (an index, a symbol, a filter) with no story keeps every card, each saying so
  if (!loaded && !(narrowed && !refreshing)) {
    return [{id: 'none', title: refreshing ? 'Checking the news feed' : 'No stories', urgency: 'info',
      line: refreshing ? 'News sources are being refreshed; this page updates when the read completes.' : noSources}];
  }
  return null;
}

/** T-4056 (owner 17 Nov 2026: cards appear and disappear when a choice changes): the line of a card with nothing for
 *  this choice. The card keeps its place; only its line says why it is empty. */
const emptyLine = (input: CardPlanInput, none: string) => (input.narrowed || !input.matching ? 'Nothing here matches these filters.' : none);
const section = (id: string, title: string, urgency: CardPlan['urgency'], n: number, extra: Partial<CardPlan>, input: CardPlanInput, none: string): CardPlan =>
  (n ? {id, title: titled(title, n), urgency, count: n, ...extra} : {id, title, urgency, line: emptyLine(input, none), ...(extra.footer ? {footer: extra.footer} : {})});

/** T-4285: a story that can change a position: a company or regulator event, or one marked high impact. */
export const canMovePosition = (story: StoryView): boolean =>
  Boolean(story.marks?.high) || story.marks?.category === 'Company' || story.marks?.category === 'Regulator';

/** The cards in reading order (design 8.2): your trades and holdings (act), today's ideas (watch), market-wide
 *  stories (no stock named) by kind, then other stocks. T-4056 / T-4050 (owner 17 Nov 2026): the same cards in the same
 *  order for every answer and every choice; a section with nothing says so in one line in its own place (it used to be
 *  left out, so the cards jumped columns when a read landed or a filter changed). A feed that failed or is empty is ONE
 *  line; the first read pending is one loading card, replaced by every card at once. */
export function newsCardPlan(view: NewsView, input: CardPlanInput): CardPlan[] {
  const {mineState = 'ok', unread = []} = input;
  const state = feedStateCard(input);
  if (state) return state;
  const footer = unread.length && mineState !== 'none' ? `Not read: ${unread.join(', ')}` : undefined;
  const mineNone = mineState === 'loading' ? 'Reading your positions, holdings and ideas…'
    : mineState === 'none' ? 'Your positions, holdings and ideas could not be read, so no story is matched to them.'
      : 'No story shown names a stock you hold, trade, watch or have an idea on.';
  // T-3968 (17 Nov: the KPI said '6 stocks', this card '· 15'): the card counts what its KPI counts, your stocks with
  // a story; the quiet ones stay on its 'No news' line and are not a count of news
  const told = view.mine.filter((r) => r.stories.length).length;
  // T-4285 (live review 20 Nov 2026: 'Act now' on an ETF notice): the card is act-now only when a story on one of your stocks can
  // change a position (a company or regulator event, or a high-impact story); a routine filing or an unclassified one is watch
  const urgency = view.mine.some((r) => r.stories.some(canMovePosition)) ? 'act' as const : 'watch' as const;
  const mine = view.mine.length ? {id: 'mine', title: told ? titled('Your trades and holdings', told) : 'Your trades and holdings', urgency, ...(told ? {count: told} : {}), rows: view.mine, footer}
    : {id: 'mine', title: 'Your trades and holdings', urgency: 'watch' as const, line: mineState === 'ok' ? emptyLine(input, mineNone) : mineNone, footer};
  return [mine,
    section('watch', 'Today’s ideas', 'watch', view.watch.length, {rows: view.watch}, input, 'No story shown names a stock of today’s ideas.'),
    ...marketCards(view.market, input, namedStories(view)),
    section('other', 'Other stocks', 'info', view.other.length, {rows: view.other}, input, 'No other stock is named in a story.')];
}

/** UI WP-2 (spec N1, owner review 16 Nov: one Market-wide card of 115 stories scrolled inside while the other columns
 *  stood empty): the stories that name no stock, one card per kind, in this order. The kind is the news store's own
 *  category mark (./intel CATEGORY_WORD); a story from outside India is Global whatever its category. A story with no
 *  mark (an old stored headline) stays under "Market-wide" ("Other market news" beside the kind cards). */
export const MARKET_GROUPS = Object.freeze([
  ['economy', 'Economy'], ['regulator', 'Regulator'], ['global', 'Global'], ['companies', 'Companies'], ['filings', 'Filings'],
] as const);
const KIND_OF_CATEGORY: Record<string, string> = {Economy: 'economy', Regulator: 'regulator', Company: 'companies', 'Routine filing': 'filings'};

export function marketGroup(story: StoryView): string {
  if (story.region !== 'IN') return 'global';
  return KIND_OF_CATEGORY[story.marks?.category || ''] || 'market';
}

/** T-4288 (live review 20 Nov 2026: News › India said no Economy or Regulator story while Insights counted some): the
 *  stories that name a stock are listed under the stock, not in a kind card; they are counted once here so an empty kind
 *  card can say where its stories are. */
export function namedStories(view: Pick<NewsView, 'mine' | 'watch' | 'other'>): StoryView[] {
  const seen = new Map<string, StoryView>();
  for (const row of [...view.mine, ...view.watch, ...view.other]) for (const s of row.stories) seen.set(s.key, s);
  return [...seen.values()];
}

export function marketCards(stories: ReadonlyArray<StoryView>, input: CardPlanInput = {status: 'ok', loaded: 1, matching: 1}, named: ReadonlyArray<StoryView> = []): CardPlan[] {
  const by = new Map<string, StoryView[]>();
  for (const s of stories) { const g = marketGroup(s); by.set(g, [...(by.get(g) || []), s]); }
  const elsewhere = new Map<string, number>();
  for (const s of named) { const g = marketGroup(s); elsewhere.set(g, (elsewhere.get(g) || 0) + 1); }
  return [...MARKET_GROUPS, ['market', 'Other market news'] as const].map(([g, title]) => {
    const list = by.get(g) || [];
    const n = elsewhere.get(g) || 0;
    // the kind is empty here only because every story of it names a stock: say so, with the count (the Insights tab counts them)
    const none = n ? `${n} ${n === 1 ? 'story' : 'stories'} of this kind in this window name${n === 1 ? 's' : ''} a stock and ${n === 1 ? 'is' : 'are'} listed under it.` : 'No story of this kind in this window.';
    // what the count in the title leaves out, so it can be read beside the Insights tab's count of the same kind
    const left = list.length ? [n ? `${n} more name${n === 1 ? 's' : ''} a stock and ${n === 1 ? 'is' : 'are'} listed under it.` : '',
      input.partial ? `Counted in the newest ${input.partial.loaded} of ${input.partial.total} stories; Load more reads on.` : ''].filter(Boolean).join(' ') : '';
    return section(g === 'market' ? 'market' : `market-${g}`, title, 'info', list.length, {stories: list, ...(left ? {footer: left} : {})}, input, none);
  });
}

/** UI WP-2 (spec N2: News › World repeated the India page): the world feed by where it matters, never your trades or
 *  today's ideas (India's cards): the stories with an India effect first (watch), then the United States, then the rest
 *  of the world. The region is the news service's own (aiad/news/collector.py: IN, US, GLOBAL or a country). */
export const WORLD_GROUPS = Object.freeze([
  ['india', 'India effect', 'watch'], ['us', 'United States', 'info'], ['rest', 'Rest of the world', 'info'], ['in', 'India', 'info'],
] as const);
const REGION_GROUP: Record<string, string> = {US: 'us', IN: 'in'};
export function worldGroup(s: StoryView): string {
  return s.india ? 'india' : REGION_GROUP[s.region] || 'rest';
}

export function worldCardPlan(stories: ReadonlyArray<StoryView>, input: CardPlanInput): CardPlan[] {
  const state = feedStateCard(input);
  if (state) return state;   // loading, failed or empty: one line
  // T-4056: every group keeps its card; an empty one says so in its place
  return WORLD_GROUPS.map(([g, title, urgency]) => {
    const list = stories.filter((s) => worldGroup(s) === g);
    return section(`world-${g}`, title, urgency, list.length, {stories: list}, input, 'No story from here in this window.');
  });
}

/** The World tab's KPI strip: stories in the world feed, how many carry an India effect, then India's own Newest and Feed
 *  tiles (`india`: newsKpis of the same read, so the Feed tile keeps its drawer). */
export function worldKpis(india: ReadonlyArray<NewsKpi>, pages: ReadonlyArray<NewsPageBody | undefined>, input: NewsKpiInput): NewsKpi[] {
  const keep = india.filter((k) => k.id === 'newest' || k.id === 'feed');
  if (!pages.some(Boolean)) {
    return [{id: 'world', label: 'World stories', value: null, loading: !input.failed, reason: input.failed ? 'the news feed did not answer' : undefined, help: WORLD_HELP.world, source: WORLD_HELP.world},
      {id: 'effect', label: 'India effect', value: null, loading: !input.failed, reason: input.failed ? 'the news feed did not answer' : undefined, help: WORLD_HELP.effect, source: WORLD_HELP.effect}, ...keep];
  }
  const n = input.stories.length, effect = input.stories.filter((s) => s.india).length;
  const base = {asOf: keep[0]?.asOf ?? null, staleAfterS: NEWS_STALE_AFTER_S, closed: input.closed};
  return [{id: 'world', label: 'World stories', value: String(n), unit: n === 1 ? 'story' : 'stories', state: 'info', help: WORLD_HELP.world, source: WORLD_HELP.world, ...base},
    {id: 'effect', label: 'India effect', value: String(effect), unit: effect === 1 ? 'story' : 'stories', state: effect ? 'dec' : 'info', help: WORLD_HELP.effect, source: WORLD_HELP.effect, ...base},
    ...keep];
}
const WORLD_HELP = Object.freeze({
  world: 'Stories from outside India shown on this tab, from the news feed. Never red.',
  effect: 'World stories with a stated channel into Indian markets, from the news feed. Never red.',
});
