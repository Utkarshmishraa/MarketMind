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
import {failedSources, type FailedSource, type StoryView} from './model';
import {type NewsView, type SymbolRow} from './priority';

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

/** T-2572: each News KPI tile's (?) text, the one place: what the number is and where it comes from, then what to do when
 *  it is amber or red. Plain words only (tests/t2567-kpi-help.test.js). */
export const NEWS_KPI_HELP = Object.freeze({
  yours: 'How many of your open positions and holdings are named in the stories shown, from the news feed matched to your Kite positions and holdings. Amber means at least one: read its stories first.',
  watch: 'How many stocks in today’s ideas are named in the stories shown, from the news feed. It is never red; read them before you take one of those ideas.',
  market: 'Stories that name no single stock, such as rates, currency, money flows, sectors or indices, from the news feed. It is never red; they can move the whole market at once.',
  newest: 'How long ago the newest story shown was published, from the news feed. It is never red; a long gap can mean a quiet market or a slow feed, so check Feed next to it.',
  feed: 'Whether the news feed is being read and when it last answered, from the news service. Amber or red means the feed has stopped or is late: the stories shown may be old.',
});

const IDS = [
  ['yours', 'Your trades and holdings', NEWS_KPI_HELP.yours, 'Stocks named in the news, matched to your Kite positions and holdings'],
  ['watch', 'Today’s ideas', NEWS_KPI_HELP.watch, 'Stocks named in the news, matched to the Desk’s ideas'],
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
}

export function newsKpis(pages: ReadonlyArray<NewsPageBody | undefined>, {stories, view, mineState = 'ok', aiOff = false, aiBusy = '', failed = false, now = Date.now(), closed = false}: NewsKpiInput): NewsKpi[] {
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
  const feed = aiOff ? ['Stored', 'AI is off', 'act'] : ing.refreshing ? ['Refreshing', 'reading sources', 'info']
    : failures.length ? ['Partial', `${failures.length} failed`, 'act']
      : aiBusy ? ['OK', aiBusy, 'info'] : ['OK', outlets ? `${outlets} outlets` : 'all read', 'ok'];
  const feedKpi: NewsKpi = {id: i4, label: l4, value: feed[0], change: feed[1], state: feed[2] as NewsKpi['state'], help: h4, source: s4, failures, outlets, ...base};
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
        change: `${stories_(rows)} ${stories_(rows) === 1 ? 'story' : 'stories'}`, state: rows.length ? tone : 'info', help, source, ...base});
  // a line that says "no story" is not a stock in the news
  return [count(i0, l0, h0, s0, view.mine.filter((r) => r.stories.length), 'act'), count(i1, l1, h1, s1, view.watch, 'dec'), marketKpi, newestKpi, feedKpi];
}

/** Rows a card shows before "more" (the rest under "more" in place; every row opens the drawer). T-3099: 6 rows left
 *  half the screen empty under the cards with hundreds of stories waiting behind "more". */
export const ROWS_IN_CARD = 14;

export interface CardPlan {
  id: 'mine' | 'watch' | 'yours' | 'other' | 'market' | 'none' | 'loading';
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

const titled = (t: string, n: number) => `${t} · ${n}`;

/** The cards in reading order (design 8.2): your trades and holdings (act), today's ideas (watch), market-wide
 *  stories (no stock named), then other stocks. Empty sections are left out; a feed that failed, is empty or matches
 *  nothing is ONE line. */
export function newsCardPlan(view: NewsView, {status, error = '', loaded, matching, refreshing = false, noSources = '', mineState = 'ok', unread = []}: CardPlanInput): CardPlan[] {
  // T-2565 (owner 31 Oct): the feed's first read pending is one titled loading card, never a blank grid. The section
  // cards are the answer's own (a section with no story is left out, Your trades and holdings changes form, the rows fill
  // the width), so a fixed set of section cards would move when the feed lands; this one card is removed, not moved, and
  // the answer's cards are drawn in its place with nothing below them to push
  if (status === 'loading') return [{id: 'loading', title: 'Market news', urgency: 'info', line: 'Reading the news feed…'}];
  if (status === 'error') return [{id: 'none', title: 'Market news', urgency: 'info', state: 'na', line: error || 'Could not load market news'}];
  if (!loaded) {
    return [{id: 'none', title: refreshing ? 'Checking the news feed' : 'No stories', urgency: 'info',
      line: refreshing ? 'News sources are being refreshed; this page updates when the read completes.' : noSources}];
  }
  if (!matching) return [{id: 'none', title: 'No stories match', urgency: 'info', line: 'No stories match these filters. Widen the window or clear the search.'}];
  const footer = unread.length && mineState !== 'none' ? `Not read: ${unread.join(', ')}` : undefined;
  const out: CardPlan[] = [];
  if (view.mine.length) out.push({id: 'mine', title: titled('Your trades and holdings', view.mine.length), urgency: 'act', count: view.mine.length, rows: view.mine, footer});
  if (view.watch.length) {
    out.push({id: 'watch', title: titled('Today’s ideas', view.watch.length), urgency: 'watch', count: view.watch.length, rows: view.watch,
      footer: view.mine.length ? undefined : footer});
  }
  if (!view.mine.length && !view.watch.length) {
    out.push({id: 'yours', title: 'Your trades and holdings', urgency: 'info', footer,
      line: mineState === 'loading' ? 'Reading your positions, holdings and ideas…'
        : mineState === 'none' ? 'Your positions, holdings and ideas could not be read, so no story is matched to them.'
          : 'No story shown names a stock you hold, trade, watch or have an idea on.'});
  }
  if (view.market.length) out.push({id: 'market', title: titled('Market-wide', view.market.length), urgency: 'info', count: view.market.length, stories: view.market});
  if (view.other.length) out.push({id: 'other', title: titled('Other stocks', view.other.length), urgency: 'info', count: view.other.length, rows: view.other});
  return out;
}
