// T-1223: the News page's mapper (News moved under AI). Turns GET /api/news pages (hooks/useNews) into story views for
// the primitives. Wording and ordering only: attribution, outlet counts, keyword-match labels and India context come
// from lib/market-display, the same helpers the old page used, so labels stay identical.
import {
  feedResponseText, indiaImpactLabel, mergeStories, newsAttribution, reportedOutletsText, sortStoriesByPublication, storyKey, tickerMatchText,
} from '@/lib/market-display';
import {istDateTime, timestampAge} from '@/lib/ist-format';
import type {NewsPageBody, NewsStory} from '@/hooks/useNews';

export const NEWS_PAGE_SIZE = 60;   // the server's largest page (lib/api-client getMarketNews clamps to 60)
export const WINDOWS = [
  {hours: 72, label: 'Recent · 3 days'},
  {hours: 168, label: '7 days · includes older context'},
  {hours: 720, label: '30 days · includes older context'},
] as const;

export function formatPublishedAt(value: unknown, now = Date.now()): string {
  if (!value) return 'Publication time unavailable';
  const date = new Date(String(value));
  return Number.isNaN(date.getTime())
    ? 'Publication time unavailable'
    : `${timestampAge(value, now).title ? '0 s ago · ' : ''}${istDateTime(value)} IST`;
}

export function safeExternalUrl(value: unknown): string | null {
  try {
    const url = new URL(String(value));
    return ['http:', 'https:'].includes(url.protocol) ? url.href : null;
  } catch {
    return null;
  }
}

export interface StoryView {
  key: string;
  title: string;
  url: string | null;
  attribution: string;
  region: string;
  publishedAt: string | null;
  published: string;
  publishedTitle: string;
  outlets: string;
  tickers: string | null;
  /** T-1475: the NSE symbols the story is matched to (each chip opens the Contract quick view) */
  symbols: string[];
  summary: string;
  context: Array<{key: string; label: string; text: string}>;
  india: boolean;
}

type Item = NewsStory & {region?: string; publishedAt?: string; description?: string; tickers?: unknown[];
  indiaImpact?: Array<{channel?: string; interpretation?: string}>};

export function mapStory(raw: NewsStory, now = Date.now()): StoryView {
  const item = raw as Item;
  return {
    key: storyKey(item),
    title: item.title || 'Untitled story',
    url: safeExternalUrl(item.url),
    attribution: newsAttribution(item),
    region: item.region || 'Global',
    publishedAt: item.publishedAt || null,
    published: formatPublishedAt(item.publishedAt, now),
    publishedTitle: timestampAge(item.publishedAt, now).title || 'Publication time, not time fetched. Older context is not a live update.',
    outlets: reportedOutletsText(item),
    tickers: Array.isArray(item.tickers) && item.tickers.length ? item.tickers.map(tickerMatchText).join(' · ') : null,
    symbols: [...new Set((Array.isArray(item.tickers) ? item.tickers : [])
      .map((t) => String(typeof t === 'string' ? t : (t as {symbol?: string})?.symbol || '').trim().toUpperCase())
      .filter((s) => /^[A-Z0-9&_.-]{1,30}$/.test(s)))].slice(0, 4),
    summary: item.description || 'No summary was provided by the source.',
    context: (item.indiaImpact || []).map((c, i) => ({key: `${c.channel}-${i}`, label: indiaImpactLabel(c), text: c.interpretation || ''})),
    india: Boolean(item.indiaImpact?.length),
  };
}

export interface FeedView {
  stories: StoryView[];      // feed (pinned removed), newest first, undated last
  pinned: StoryView[];
  regions: string[];
  loaded: number;
  matching: number;
  total: number;
  hasMore: boolean;
  nextOffset: number;
  status: string;
  refreshing: boolean;
  errors: FailedSource[];
  noSources: string;
}

type Body = NewsPageBody & {fetchedAt?: string; ingestion?: {refreshing?: boolean; sourceCount?: number; errors?: unknown[]}};

export interface FailedSource { source: string; error: string; at: string | null }
const pick = (o: Record<string, unknown>, keys: string[]) => {
  for (const k of keys) { const v = o[k]; if (typeof v === 'string' && v.trim()) return v.trim(); }
  return '';
};
/**
 * T-1435: every source the last feed read could not fetch, named, with the reason and when. The server sends
 * ingestion.errors as [{source, error}] (aiad collector); a string entry or another key name (name, outlet, message,
 * reason) is read too, so a failed source is never reduced to a count. "when" = the entry's own time, else the feed's
 * fetchedAt (the read the failure belongs to).
 */
export function failedSources(ingestion: {errors?: unknown[]} | null | undefined, fetchedAt?: string | null): FailedSource[] {
  const list = Array.isArray(ingestion?.errors) ? ingestion!.errors! : [];
  return list.map((e): FailedSource => {
    if (typeof e === 'string') return {source: 'News source', error: e, at: fetchedAt || null};
    const o = (e && typeof e === 'object' ? e : {}) as Record<string, unknown>;
    return {source: pick(o, ['source', 'name', 'outlet', 'feed', 'url']) || 'News source',
      error: pick(o, ['error', 'message', 'reason', 'detail']) || 'Request failed',
      at: pick(o, ['at', 'failed_at', 'failedAt', 'when', 'timestamp']) || fetchedAt || null};
  });
}

/** Merge the loaded pages (offset order), then filter by region and search words, pin the two newest India stories. */
export function mapFeed(pages: ReadonlyArray<NewsPageBody | undefined>, {region = 'All', linkedOnly = false, search = ''} = {}, now = Date.now()): FeedView {
  const bodies = pages.filter(Boolean) as Body[];
  const items = bodies.reduce<NewsStory[]>((all, body) => mergeStories(all, Array.isArray(body.items) ? body.items : []), []);
  const words = search.toLowerCase();
  const filtered = items.filter((it) => {
    const item = it as Item;
    // T-1403 P7: the World tab is every story outside India
    const where = item.region || 'Global';
    return (region === 'All' || (region === 'WORLD' ? where !== 'IN' : where === region))
      && (!linkedOnly || (Array.isArray(item.tickers) && item.tickers.length > 0))
      && `${item.title || ''} ${item.description || ''}`.toLowerCase().includes(words);
  });
  const pinnedRaw = [...filtered]
    .sort((a, b) => Number(Boolean((b as Item).indiaImpact?.length)) - Number(Boolean((a as Item).indiaImpact?.length))
      || (Date.parse(String((b as Item).publishedAt)) || 0) - (Date.parse(String((a as Item).publishedAt)) || 0))
    .slice(0, 2);
  const pinnedKeys = new Set(pinnedRaw.map(storyKey));
  const first = bodies[0];
  const last = bodies[bodies.length - 1];
  const ingestion = first?.ingestion || null;
  const refreshing = Boolean(ingestion?.refreshing);
  return {
    stories: sortStoriesByPublication(filtered.filter((it) => !pinnedKeys.has(storyKey(it)))).map((s: NewsStory) => mapStory(s, now)),
    pinned: pinnedRaw.map((s) => mapStory(s, now)),
    regions: ['All', ...new Set(items.map((it) => (it as Item).region || 'Global'))],
    loaded: items.length,
    matching: filtered.length,
    total: Number(first?.total || 0),
    hasMore: Boolean(last?.page?.hasMore),
    // A page without page.nextOffset continues after every record already received (the old page's rule): falling
    // back to 0 re-requested the first page, so 'Load more stories' did nothing.
    nextOffset: Number(last?.page?.nextOffset ?? bodies.reduce((n, body) => n + (Array.isArray(body.items) ? body.items.length : 0), 0)),
    status: refreshing ? 'Checking configured news sources…'
      : first?.fetchedAt ? `Feed updated ${formatPublishedAt(first.fetchedAt, now)} · ${feedResponseText(ingestion)}`
        : 'Waiting for the first source response',
    refreshing,
    errors: failedSources(ingestion, first?.fetchedAt),
    noSources: ingestion?.sourceCount ? `${feedResponseText(ingestion)}, but no recent stories were returned.`
      : 'No configured news sources responded. Check the AI service logs, then try refreshing.',
  };
}
