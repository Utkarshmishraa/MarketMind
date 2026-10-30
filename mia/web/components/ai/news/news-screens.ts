// T-1403 P7 / T-2490 (owner 30 Oct 2026: "look at the screen and understand what has to be done"): the News KPI strip,
// pure (unit-tested in tests/t2490-news-view.test.ts). It answers the page's questions in numbers, from what is on the
// screen (the filtered stories and their by-symbol view, ./priority), not vanity counts:
//   1 Your stocks    how many of your stocks (positions, holdings, watchlist, ideas) are in the news, and in how many stories
//   2 Biggest move   the biggest move today among them (symbol + signed %), or why it is not known
//   3 Newest on yours  how long ago the newest story about one of them was published
//   4 Feed           is the news feed being read (failed sources by name in its drawer, outlets that answered)
//   5 India effect   stories with a channel into Indian markets
//   6 Newest story   the newest story of any kind (the 6th: hidden at 1366, one click away in the drawer of the 5th)
// Counting and wording only: stories, tickers and India effect come from the server; moves from Kite / the price read.
import type {NewsPageBody} from '@/hooks/useNews';
import {failedSources, type FailedSource, type StoryView} from './model';
import {biggestMove, movePct, type NewsView, type SymbolRow} from './priority';

type Body = NewsPageBody & {fetchedAt?: string; ingestion?: {refreshing?: boolean; sourceCount?: number; errors?: unknown[]}};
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

/** The stale limit of the feed: it is re-read every minute; 15 minutes without a fetch is stale. */
export const NEWS_STALE_AFTER_S = 900;

const IDS = [
  ['yours', 'Your stocks', 'Your stocks (open positions, holdings, outside-call watchlist, live ideas) named in the stories shown', 'news tickers × your positions, holdings, watchlist, ideas'],
  ['mover', 'Biggest move', 'The biggest move today among your stocks in the news', 'Kite holdings day change, else last price against the previous close'],
  ['fresh', 'Newest on yours', 'How long ago the newest story about one of your stocks was published', 'max publishedAt of your stocks\' stories'],
  ['feed', 'Feed', 'Is the news feed being read', 'news feed state (ingestion, AI)'],
  ['india', 'India effect', 'Stories with a channel into Indian markets (rates, currency, flows, sectors)', 'news items · indiaImpact'],
  ['newest', 'Newest story', 'How long ago the newest story shown was published', 'max publishedAt'],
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
  /** the reads of your positions / holdings / watchlist / ideas: still loading, read (some may be missing), or none answered */
  mineState?: 'loading' | 'ok' | 'none';
  aiOff?: boolean;
  /** T-1296: 'AI busy · status N s old' when the AI status read was slow (never 'off') */
  aiBusy?: string;
  failed?: boolean;
  now?: number;
  closed?: boolean;
}

export function newsKpis(pages: ReadonlyArray<NewsPageBody | undefined>, {stories, view, mineState = 'ok', aiOff = false, aiBusy = '', failed = false, now = Date.now(), closed = false}: NewsKpiInput): NewsKpi[] {
  const bodies = pages.filter(Boolean) as Body[];
  const first = bodies[0];
  const [[i0, l0, h0, s0], [i1, l1, h1, s1], [i2, l2, h2, s2], [i3, l3, h3, s3], [i4, l4, h4, s4], [i5, l5, h5, s5]] = IDS;
  if (!first) {
    return IDS.map(([id, label, help, source]) => (failed ? {id, label, value: null, reason: 'the news feed did not answer', help, source}
      : {id, label, value: null, loading: true, help, source}));
  }
  const base = {asOf: first.fetchedAt || null, staleAfterS: NEWS_STALE_AFTER_S, closed};
  const ing = first.ingestion || {};
  const failures = failedSources(ing, first.fetchedAt);
  const outlets = ing.sourceCount === undefined ? null : Number(ing.sourceCount);
  const feed = aiOff ? ['Stored', 'AI is off', 'act'] : ing.refreshing ? ['Refreshing', 'reading sources', 'info']
    : failures.length ? ['Partial', `${failures.length} failed`, 'act']
      : aiBusy ? ['OK', aiBusy, 'info'] : ['OK', outlets ? `${outlets} outlets` : 'all read', 'ok'];
  const feedKpi: NewsKpi = {id: i3, label: l3, value: feed[0], change: feed[1], state: feed[2] as NewsKpi['state'], help: h3, source: s3, failures, outlets, ...base};
  const indiaCount = stories.filter((s) => s.india).length;
  const indiaKpi: NewsKpi = {id: i4, label: l4, value: String(indiaCount), unit: indiaCount === 1 ? 'story' : 'stories', state: 'info', help: h4, source: s4, ...base};
  const newest = agoParts(newestOf(stories), now);
  const newestKpi: NewsKpi = {id: i5, label: l5, value: newest?.value ?? null, unit: newest?.unit, reason: newest ? undefined : 'no dated story shown', state: 'info', help: h5, source: s5, ...base};

  if (mineState === 'loading') {
    return [{id: i0, label: l0, value: null, loading: true, help: h0, source: s0}, {id: i1, label: l1, value: null, loading: true, help: h1, source: s1},
      {id: i2, label: l2, value: null, loading: true, help: h2, source: s2}, feedKpi, indiaKpi, newestKpi];
  }
  const yours = [...view.mine, ...view.watch];
  const none = mineState === 'none';
  const noneWhy = 'your positions, holdings, watchlist and ideas could not be read';
  const held = view.mine.length > 0;
  const yoursKpi: NewsKpi = none ? {id: i0, label: l0, value: null, reason: noneWhy, help: h0, source: s0, ...base}
    : {id: i0, label: l0, value: String(yours.length), unit: yours.length === 1 ? 'stock' : 'stocks',
      change: `${view.touching} ${view.touching === 1 ? 'story' : 'stories'}`, state: held ? 'act' : yours.length ? 'dec' : 'info', help: h0, source: s0, ...base};
  const big = biggestMove(view);
  const moverKpi: NewsKpi = big ? {id: i1, label: l1, value: big.symbol, change: movePct(big.move.pct) as string, changeValue: big.move.pct as number, changeKind: 'price',
    state: big.tie === 'position' || big.tie === 'holding' ? 'act' : 'info', help: h1, source: s1, ...base}
    : {id: i1, label: l1, value: null, reason: none ? noneWhy : yours.length ? 'move today not available for your stocks in the news' : 'no story names your stocks', help: h1, source: s1, ...base};
  const fresh = agoParts(newestOf(yours.flatMap((r) => r.stories)), now);
  const freshKpi: NewsKpi = fresh ? {id: i2, label: l2, value: fresh.value, unit: fresh.unit, state: 'info', help: h2, source: s2, ...base}
    : {id: i2, label: l2, value: null, reason: none ? noneWhy : yours.length ? 'no dated story about your stocks' : 'no story names your stocks', help: h2, source: s2, ...base};
  return [yoursKpi, moverKpi, freshKpi, feedKpi, indiaKpi, newestKpi];
}

/** Rows a card shows before "more" (the rest under "more" in place; every row opens the drawer). */
export const ROWS_IN_CARD = 6;

export interface CardPlan {
  id: 'mine' | 'watch' | 'yours' | 'other' | 'india' | 'market' | 'none';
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
}

/** Grid columns each card takes (T-2490): few cards share the whole row width (2 cards on 3 columns: 2 + 1; one card: all)
 *  so the page is never half empty; 4+ cards, or a one-column phone, keep one column each. */
export function cardWidths(count: number, cols: number | null): number[] {
  const c = Math.max(1, cols || 1);
  if (count < 1 || count >= c) return Array.from({length: Math.max(0, count)}, () => 1);
  const base = Math.floor(c / count), extra = c % count;
  return Array.from({length: count}, (_, i) => base + (i < extra ? 1 : 0));
}

const titled = (t: string, n: number) => `${t} · ${n}`;

/** The cards in reading order: what touches you first (act, watch), then other stocks, then stories naming no stock.
 *  Empty sections are left out; a feed that failed, is empty or matches nothing is ONE line. */
export function newsCardPlan(view: NewsView, {status, error = '', loaded, matching, refreshing = false, noSources = '', mineState = 'ok', unread = []}: CardPlanInput): CardPlan[] {
  if (status === 'loading') return [];
  if (status === 'error') return [{id: 'none', title: 'Market news', urgency: 'info', state: 'na', line: error || 'Could not load market news'}];
  if (!loaded) {
    return [{id: 'none', title: refreshing ? 'Checking the news feed' : 'No stories', urgency: 'info',
      line: refreshing ? 'News sources are being refreshed; this page updates when the read completes.' : noSources}];
  }
  if (!matching) return [{id: 'none', title: 'No stories match', urgency: 'info', line: 'No stories match these filters. Widen the window or clear the search.'}];
  const footer = unread.length && mineState !== 'none' ? `Not read: ${unread.join(', ')}` : undefined;
  const out: CardPlan[] = [];
  if (view.mine.length) out.push({id: 'mine', title: titled('Your positions and holdings', view.mine.length), urgency: 'act', count: view.mine.length, rows: view.mine, footer});
  if (view.watch.length) {
    out.push({id: 'watch', title: titled('Watchlist and today\'s ideas', view.watch.length), urgency: 'watch', count: view.watch.length, rows: view.watch,
      footer: view.mine.length ? undefined : footer});
  }
  if (!view.mine.length && !view.watch.length) {
    out.push({id: 'yours', title: 'Your stocks', urgency: 'info', footer,
      line: mineState === 'loading' ? 'Reading your positions, holdings, watchlist and ideas…'
        : mineState === 'none' ? 'Your positions, holdings, watchlist and ideas could not be read, so no story is matched to them.'
          : 'No story shown names a stock you hold, trade, watch or have an idea on.'});
  }
  if (view.other.length) out.push({id: 'other', title: titled('Other stocks in the news', view.other.length), urgency: 'info', count: view.other.length, rows: view.other});
  if (view.india.length) out.push({id: 'india', title: titled('India effect, no stock named', view.india.length), urgency: 'info', count: view.india.length, stories: view.india});
  if (view.market.length) out.push({id: 'market', title: titled('Market-wide', view.market.length), urgency: 'info', count: view.market.length, stories: view.market});
  return out;
}
