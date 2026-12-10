// T-1223: the News page's mapper (News moved under AI). Turns GET /api/news pages (hooks/useNews) into story views for
// the primitives. Wording and ordering only: attribution, outlets, outlet counts and India context come
// from lib/market-display, the same helpers the old page used, so labels stay identical.
import {
  feedResponseText, indiaImpactLabel, mergeStories, newsAttribution, newsOutlet, reportedOutletsText, sortStoriesByPublication, storyKey,
} from '@/lib/market-display';
import {istClock, istDate, istDateKey, istDateTime, timestampAge} from '@/lib/ist-format';
import {safeHttpUrl} from '@/lib/safe-url';
import {storyMentions, storySymbols} from '@/lib/story-match';
import type {NewsPageBody, NewsStory} from '@/hooks/useNews';
import {markView, storedReadWhy, timesLine, type MarkView} from './intel';

export const NEWS_PAGE_SIZE = 60;   // one "Load more" page
/** T-3268: the page opens with ONE read of two pages' worth of its tab's stories (a full screen of cards; the server
 *  pages the AI service itself, lib/api-client getMarketNews allows 120); "Load more" adds 60 at a time after it. */
export const FIRST_PAGE_SIZE = 2 * NEWS_PAGE_SIZE;
export const FIRST_OFFSETS: readonly number[] = [0];
export const pageLimit = (offset: number): number => (offset === 0 ? FIRST_PAGE_SIZE : NEWS_PAGE_SIZE);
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


/** One outlet's report of a story (T-3099, the server's near-duplicate rule joined them). */
export interface ReportView {key: string; title: string; publisher: string; url: string | null; published: string; summary: string}

export interface StoryView {
  key: string;
  /** T-3109: the server's id (a dedup key), which its briefing is read by; null when it gave none */
  id: string | null;
  /** stocks the story only mentions (a list article): shown as "also mentioned in", never as their story */
  mentions: string[];
  title: string;
  url: string | null;
  attribution: string;
  /** T-1485: the outlet alone (publisher), shown after the time on the story row */
  outlet: string;
  region: string;
  publishedAt: string | null;
  published: string;
  publishedTitle: string;
  outlets: string;
  /** T-1475: the NSE symbols the story is matched to (each chip opens the Contract quick view) */
  symbols: string[];
  /** T-3738: why a story carries no stock, in words, from the AI service's one resolver ("" when it has one or names none) */
  subjectNote: string;
  /** the feed's own text; "" when it gave only the headline (`headlineOnly`, the story says so in plain words) */
  summary: string;
  headlineOnly: boolean;
  /** when MarketMind stored it, and how long after publication: the honest age of what is on the screen */
  captured: string;
  firstReported: string;
  /** every outlet's report, newest first, and how many there are in all */
  reports: ReportView[];
  reportCount: number;
  outletCount: number;
  context: Array<{key: string; label: string; text: string}>;
  india: boolean;
  /** T-3611 step 8: the AI news store's marks (null: an old stored headline, which has none) */
  marks: MarkView | null;
  /** "Published 14:05 IST · first seen 14:50 IST" */
  times: string;
}

type Item = NewsStory & {region?: string; publishedAt?: string; description?: string; tickers?: unknown[];
  detail?: string | null; ingestedAt?: string | null; firstReportedAt?: string | null; reportCount?: number;
  reports?: Array<{id?: string | null; title?: string; publisher?: string; url?: string | null; publishedAt?: string; summary?: string}>;
  verification?: {sourceCount?: number};
  indiaImpact?: Array<{channel?: string; interpretation?: string}>;
  entity?: StoryEntity | null};

/** T-3738: which company a story is about, the AI service's one resolver (aiad.news.entities), as the server relays it. */
export interface StoryEntity {status?: string; symbol?: string | null; companies?: number; list_article?: boolean}

/** T-3738: the words for a story that carries no stock, from the resolver's answer only (never a guessed symbol and no
 *  matching of names here): a list or several companies, or a name two companies share. '' for a story about one company,
 *  only a market, or no company at all. Pure. */
export function subjectNote(entity: StoryEntity | null | undefined): string {
  const status = String(entity?.status || '');
  const n = Math.max(0, Math.floor(Number(entity?.companies) || 0));
  if (status === 'MULTIPLE') {
    const what = n ? `${n} ${n === 1 ? 'company' : 'companies'}` : 'several companies';
    return entity?.list_article ? `In a list of ${what}: not about one company` : `Names ${what}: not about one of them alone`;
  }
  if (status === 'AMBIGUOUS') return 'Company not identified: the name fits more than one listed company';
  return '';
}

/** A story row's time (IST): "14:05 IST" today, "29 Oct" before, "time n/a" when the source gave none. */
export function rowTime(value: string | null | undefined, now = Date.now()): string {
  if (!value || !Number.isFinite(Date.parse(value))) return 'time n/a';
  return istDateKey(value) === istDateKey(now) ? `${istClock(value)} IST` : istDate(value);
}

/** T-3069 (owner decision 6 Nov 2026 on T-2776: the capture lag stays and is labelled): how late a story can be. The
 * figures are the 5 Nov news-impact study's median capture delay behind the filing (local-data/reviews/2026-11-05-news-impact.txt). */
export const ACCEPTED_LAG = 'Stories usually arrive 45-70 min after they are published (median, 5 Nov 2026), accepted for now.';

/** "Captured 14:20 IST, 35 min after it was published." (T-3099, T-3069: how late a story reached this screen). */
export function capturedText(ingestedAt: unknown, publishedAt: unknown): string {
  const at = Date.parse(String(ingestedAt));
  if (!Number.isFinite(at)) return '';
  const when = `Captured ${istDateTime(at)} IST`;
  const pub = Date.parse(String(publishedAt));
  if (!Number.isFinite(pub) || at < pub) return `${when}.`;
  const mins = Math.round((at - pub) / 60_000);
  return `${when}, ${mins >= 120 ? `${Math.round(mins / 60)} h` : `${mins} min`} after it was published.`;
}

/** T-3814 (live 17 Nov: "From Mint Markets: CANADA-FOREX/:CANADA FX DEBT-Canadian dollar hits ..."): a news wire's
 *  routing slug before its text ("CANADA-FOREX/:CANADA FX DEBT-") is no words for a reader; the text after it is kept. */
const WIRE_SLUG = /^[A-Z][A-Z0-9-]*\/[A-Z0-9-]*:\s*(?:[A-Z0-9][A-Z0-9 &.]*?-(?=[A-Z][a-z]))?/;   // the wire's "/" marks it
export const unwire = (text: string): string => String(text || '').replace(WIRE_SLUG, '').trim();

/** T-4312 (live review 20 Nov 2026: 'From NSE corporate announcements: Filing: Change in Director(s)' under the headline
 *  'Change in Director(s)'): a snippet that only says the headline again (up to a short label or outlet beside it) is no
 *  summary, so the story reads as headline only. */
const REPEAT_REST = 20;
const squash = (text: string) => text.toLowerCase().replace(/[^a-z0-9]+/g, '');
export function repeatsTitle(summary: string, title: string): boolean {
  const a = squash(summary), b = squash(title);
  if (!a) return true;
  if (!b) return false;
  // "Filing: Allotment of Securities" under "Indegene Limited: Allotment of Securities": the text after its label is the headline's
  const unlabelled = squash(summary.replace(/^[^:]{1,30}:\s*/, ''));
  if (b.includes(a) || (unlabelled && b.endsWith(unlabelled))) return true;
  return a.includes(b) && a.replace(b, '').length <= REPEAT_REST;
}

export function mapStory(raw: NewsStory, now = Date.now()): StoryView {
  const item = raw as Item;
  const shown = unwire(String(item.description || '').replace(/^No summary (was )?provided by (the )?source\.?$/, '').trim());
  const summary = repeatsTitle(shown, unwire(item.title || '')) ? '' : shown;
  const reports = Array.isArray(item.reports) ? item.reports : [];
  return {
    key: storyKey(item),
    id: item.id ? String(item.id) : null,
    title: unwire(item.title || '') || 'Untitled story',
    url: safeHttpUrl(item.url),   // T-2498: the one outside-link rule
    attribution: newsAttribution(item),
    outlet: newsOutlet(item),
    region: item.region || 'Global',
    publishedAt: item.publishedAt || null,
    published: formatPublishedAt(item.publishedAt, now),
    publishedTitle: timestampAge(item.publishedAt, now).title || 'Publication time, not time fetched. Older context is not a live update.',
    outlets: reportedOutletsText(item),
    symbols: storySymbols({tickers: item.tickers}).slice(0, 4),   // T-3583: the one story-symbol rule
    // owner 16 Nov 2026: stocks only mentioned in a list article: "also mentioned in", never this story's subject
    mentions: (storyMentions as (s: unknown) => string[])({tickers: item.tickers, mentions: (item as {mentions?: unknown[]}).mentions}).slice(0, 8),
    subjectNote: subjectNote(item.entity),

    summary,
    headlineOnly: !summary,
    captured: capturedText(item.ingestedAt, item.firstReportedAt || item.publishedAt),
    firstReported: item.firstReportedAt && item.firstReportedAt !== item.publishedAt ? `${istDateTime(item.firstReportedAt)} IST` : '',
    reports: reports.map((r, i) => ({key: r.id || `${r.url || r.title}-${i}`, title: r.title || '', publisher: r.publisher || '', url: safeHttpUrl(r.url),
      published: r.publishedAt ? `${istDateTime(r.publishedAt)} IST` : 'Publication time unavailable', summary: unwire(r.summary || '')})),
    reportCount: Math.max(reports.length, Number(item.reportCount) || 1),
    outletCount: Math.max(0, Math.floor(Number(item.verification?.sourceCount) || 0)),
    context: (item.indiaImpact || []).map((c, i) => ({key: `${c.channel}-${i}`, label: indiaImpactLabel(c), text: c.interpretation || ''})),
    india: Boolean(item.indiaImpact?.length),
    marks: markView(item.marks),
    times: timesLine(item.publishedAt, item.ingestedAt),
  };
}

export interface FeedView {
  stories: StoryView[];      // newest first, undated last
  loaded: number;
  matching: number;
  total: number;
  /** T-3099: the reports the server grouped into `total` stories, and the non-news pages it left out */
  reportsTotal: number;
  hiddenNotNews: number;
  hasMore: boolean;
  nextOffset: number;
  status: string;
  refreshing: boolean;
  errors: FailedSource[];
  officialSources: SourceHealthView[];
  noSources: string;
}

type Body = NewsPageBody & {reportsTotal?: number; hiddenNotNews?: number; fetchedAt?: string; ingestion?: {refreshing?: boolean; sourceCount?: number; errors?: unknown[]; sources?: unknown[]; namesNote?: string | null};
  freshness?: {source?: string | null; reason?: string | null} | null};

export interface SourceHealthView { id: string; name: string; state: string; line: string; lastItemAt: string | null; lastOkAt: string | null;
  /** T-4084: its last good read, the last one that listed anything (`lastOkAt` also counts an answer that listed
   *  nothing); `noGoodRead`: it lists nothing or fails now and no read with items is on record */
  lastItemsAt: string | null; noGoodRead: boolean;
  about: string; errors: string[] }
const CLASS_WORD: Record<string, string> = {OFFICIAL: 'official issuer', SECONDARY: 'publisher', AGGREGATOR: 'aggregator'};
/** T-3611: a registry source's facts in one plain line: kind of source, how often read, how long kept, reuse, credit. */
function aboutLine(o: Record<string, unknown>): string {
  const parts: string[] = [];
  if (typeof o.classification === 'string' && o.classification) parts.push(CLASS_WORD[o.classification] || o.classification.toLowerCase());
  const poll = Number(o.pollingSeconds);
  if (poll > 0) parts.push(`read at most every ${Math.round(poll / 60)} min`);
  const days = Number(o.retentionDays);
  if (days > 0) parts.push(`kept ${days} days`);
  if (typeof o.redistribution === 'string' && o.redistribution.startsWith('NONE')) parts.push('shown to you only, never republished');
  if (typeof o.attribution === 'string' && o.attribution) parts.push(o.attribution);
  return parts.join(' · ');
}
const HEALTH_WORD: Record<string, string> = {OK: 'answering', EMPTY: 'answering, lists nothing now', FAILING: 'failing',
  STALE: 'no fresh answer', NEVER_READ: 'not read yet',
  DISABLED: 'switched off', DEGRADED: 'degraded', LICENSING_REVIEW: 'licence under review', DISCOVERED: 'not checked yet',
  VERIFIED: 'checked, not on yet', APPROVED: 'approved, not on yet'};
/**
 * T-3609: each official feed (NSE filings, RBI, SEBI) with its own health from the AI news store: answering, failing
 * (with its error), no fresh answer, or not read yet; never folded into "no news". Publisher feeds stay in the counts.
 */
export function officialSourceHealth(ingestion: {sources?: unknown[]} | null | undefined): SourceHealthView[] {
  const list = Array.isArray(ingestion?.sources) ? ingestion!.sources! : [];
  return list.filter((s) => s && typeof s === 'object' && ['OFFICIAL', 'AGGREGATOR'].includes(String((s as Record<string, unknown>).tier))).map((s) => {
    const o = s as Record<string, unknown>;
    const state = String(o.health || 'NEVER_READ');
    const error = (state === 'FAILING' || state === 'DEGRADED') && typeof o.lastError === 'string' && o.lastError ? `: ${o.lastError}` : '';
    const history = Array.isArray(o.errorHistory) ? o.errorHistory : [];
    return {id: String(o.sourceId || ''), name: String(o.name || o.sourceId || 'Official source'), state,
      line: `${HEALTH_WORD[state] || state.toLowerCase()}${error}`,
      lastItemAt: typeof o.lastItemAt === 'string' ? o.lastItemAt : null, lastOkAt: typeof o.lastOkAt === 'string' ? o.lastOkAt : null,
      lastItemsAt: typeof o.lastItemsAt === 'string' ? o.lastItemsAt : null,
      noGoodRead: typeof o.lastItemsAt !== 'string' && ['EMPTY', 'FAILING', 'STALE'].includes(state),
      about: aboutLine(o),
      errors: history.flatMap((e) => (e && typeof e === 'object' && typeof (e as Record<string, unknown>).error === 'string'
        ? [String((e as Record<string, unknown>).error)] : []))};
  });
}

/** `kind`: a Google News search, an official source or an outlet's own feed; `since`: its last good answer when the
 *  registry knows it; `why` / `missing`: the failure and what the reader misses, in plain words (T-3814). */
export interface FailedSource { source: string; error: string; at: string | null; kind?: FailedKind; since?: string | null; why?: string; missing?: string }
export type FailedKind = 'google' | 'official' | 'outlet';
const pick = (o: Record<string, unknown>, keys: string[]) => {
  for (const k of keys) { const v = o[k]; if (typeof v === 'string' && v.trim()) return v.trim(); }
  return '';
};
const MISSING: Record<FailedKind, string> = {
  google: 'A Google News search. Most of its stories also come from the outlets’ own feeds.',
  official: 'New filings or notices from this source wait until it answers; the stories already stored stay.',
  outlet: 'This outlet’s new stories wait until it answers; the stories already stored stay.',
};
/** T-3814: a feed error in plain words. */
export function failureWhy(error: string): string {
  if (/\b429\b|too many requests/i.test(error)) return 'refused for asking too often; asked again on the next read';
  if (/no rss items/i.test(error)) return 'answered with an empty list';
  if (/invalid rss|html/i.test(error)) return 'answered with a web page instead of a feed';
  if (/timed? ?out/i.test(error)) return 'did not answer in time';
  if (/\b40[34]\b/.test(error)) return 'refused the request';
  if (/\b5\d\d\b/.test(error)) return 'had an error on its side';
  return error;
}
/** T-3814 (owner 17 Nov 2026: "Feed: Partial · 2 failed"): the failed sources by kind for the Feed tile, e.g.
 *  "8 Google searches · 2 official". */
export function failureCounts(failures: ReadonlyArray<FailedSource>): string {
  const n = (k: FailedKind) => failures.filter((f) => (f.kind || 'outlet') === k).length;
  return [[n('google'), 'Google search', 'Google searches'], [n('official'), 'official', 'official'], [n('outlet'), 'outlet', 'outlets']]
    .filter(([c]) => Number(c) > 0).map(([c, one, many]) => `${c} ${Number(c) === 1 ? one : many}`).join(' · ');
}
/**
 * T-1435: every source the last feed read could not fetch, named, with the reason and when. The server sends
 * ingestion.errors as [{source, error}] (aiad collector); a string entry or another key name (name, outlet, message,
 * reason) is read too, so a failed source is never reduced to a count. "when" = the entry's own time, else the feed's
 * fetchedAt (the read the failure belongs to).
 */
export function failedSources(ingestion: {errors?: unknown[]; sources?: unknown[]} | null | undefined, fetchedAt?: string | null): FailedSource[] {
  const list = Array.isArray(ingestion?.errors) ? ingestion!.errors! : [];
  const registry = new Map((Array.isArray(ingestion?.sources) ? ingestion!.sources! : []).filter((s) => s && typeof s === 'object')
    .map((s) => [String((s as Record<string, unknown>).name || ''), s as Record<string, unknown>]));
  return list.map((e): FailedSource => {
    const o = (typeof e === 'string' ? {error: e} : e && typeof e === 'object' ? e : {}) as Record<string, unknown>;
    const source = pick(o, ['source', 'name', 'outlet', 'feed', 'url']) || 'News source';
    const error = pick(o, ['error', 'message', 'reason', 'detail']) || 'Request failed';
    const known = registry.get(source);
    const kind: FailedKind = /^google /i.test(source) ? 'google' : known?.tier === 'OFFICIAL' ? 'official' : 'outlet';
    return {source, error, at: pick(o, ['at', 'failed_at', 'failedAt', 'when', 'timestamp']) || fetchedAt || null,
      kind, since: typeof known?.lastOkAt === 'string' ? known.lastOkAt : null, why: failureWhy(error), missing: MISSING[kind]};
  });
}

/** Merge the loaded pages (offset order), then filter by region, NSE link and search words. */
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
  const first = bodies[0];
  const last = bodies[bodies.length - 1];
  const ingestion = first?.ingestion || null;
  const refreshing = Boolean(ingestion?.refreshing);
  // T-3837: the AI service says so when the company names stories are matched with are not current
  const namesNote = typeof ingestion?.namesNote === 'string' && ingestion.namesNote ? ` · ${ingestion.namesNote}` : '';
  return {
    stories: sortStoriesByPublication(filtered).map((s: NewsStory) => mapStory(s, now)),
    loaded: items.length,
    matching: filtered.length,
    total: Number(first?.total || 0),
    reportsTotal: Number(first?.reportsTotal || 0),
    hiddenNotNews: Number(first?.hiddenNotNews || 0),
    hasMore: Boolean(last?.page?.hasMore),
    // A page without page.nextOffset continues after every record already received (the old page's rule): falling
    // back to 0 re-requested the first page, so 'Load more stories' did nothing.
    nextOffset: Number(last?.page?.nextOffset ?? bodies.reduce((n, body) => n + (Array.isArray(body.items) ? body.items.length : 0), 0)),
    status: refreshing ? 'Checking configured news sources…'
      : first?.fetchedAt ? `Feed updated ${formatPublishedAt(first.fetchedAt, now)} · ${feedResponseText(ingestion)}${namesNote}`
        : 'Waiting for the first source response',
    refreshing,
    errors: failedSources(ingestion, first?.fetchedAt),
    officialSources: officialSourceHealth(ingestion),
    // T-4217: an answer from the stored headlines says why the AI service's page was not used (it asked us to slow down,
    // is off, took too long), never "no sources responded" when the service was not even asked or answered 429
    noSources: first?.freshness?.source === 'server-store' ? `${storedReadWhy(first.freshness.reason).text} · no stored headlines to show.`
      : ingestion?.sourceCount ? `${feedResponseText(ingestion)}, but no recent stories were returned.`
      : 'No configured news sources responded. Check the AI service logs, then try refreshing.',
  };
}

/** The toolbar's count: what is drawn out of what exists, the reports they join, what was left out. Plain words. */
export function countLine(feed: Pick<FeedView, 'matching' | 'loaded' | 'total' | 'reportsTotal' | 'hiddenNotNews'>): string {
  const reports = feed.reportsTotal > feed.total ? ` from ${feed.reportsTotal} reports` : '';
  const hidden = feed.hiddenNotNews ? ` · ${feed.hiddenNotNews} non-market pages left out` : '';
  return `${feed.matching} shown · ${feed.loaded} of ${feed.total} stories loaded${reports}${hidden}`;
}
