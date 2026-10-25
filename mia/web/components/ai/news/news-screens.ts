// T-1403 P7 (T-1394 section 6.6): the News › India / World KPI strip from the loaded GET /api/news pages. Pure
// (unit-tested in tests/t1403-page-screens.test.js). Counting and wording only: every story, its outlets, tickers and
// India effect come from the server. /api/news carries no sentiment field, so the spec's "Negative tone" KPI is
// "India effect" (stories with an India transmission channel) until the feed sends a tone (owner decision).
import type {NewsPageBody, NewsStory} from '@/hooks/useNews';
import {istDateKey} from '@/lib/ist-format';
import {mergeStories} from '@/lib/market-display';
import {failedSources, type FailedSource} from './model';

type Item = NewsStory & {region?: string; publishedAt?: string; tickers?: unknown[]; indiaImpact?: unknown[]; verification?: {sourceCount?: number}};
type Body = NewsPageBody & {fetchedAt?: string; ingestion?: {refreshing?: boolean; sourceCount?: number; errors?: unknown[]}};
export interface NewsKpi {
  id: string; label: string; value: string | null; unit?: string; change?: string; reason?: string; loading?: boolean;
  /** the shared shell session is verified off-market; last-fetch age is historical context */
  closed?: boolean;
  /** the Feed KPI: each source that failed, named (T-1435) */
  failures?: FailedSource[];
  asOf?: string | null; staleAfterS?: number; state?: 'ok' | 'act' | 'crit' | 'dec' | 'info'; help: string; source: string;
}

/** The stale limit of the feed: it is re-read every minute; 15 minutes without a fetch is stale. */
export const NEWS_STALE_AFTER_S = 900;
const inTab = (it: Item, tab: 'india' | 'world') => ((it.region || 'Global') === 'IN') === (tab === 'india');

export function newsKpis(pages: ReadonlyArray<NewsPageBody | undefined>, {tab, aiOff = false, aiBusy = '', failed = false, now = Date.now(), closed = false}:
  {tab: 'india' | 'world'; aiOff?: boolean; /** T-1296: 'AI busy · status N s old' when the AI status read was slow (never 'off') */
    aiBusy?: string; failed?: boolean; now?: number; closed?: boolean}): NewsKpi[] {
  const bodies = pages.filter(Boolean) as Body[];
  const first = bodies[0];
  const ids = [['today', 'Stories today', 'Stories published today (IST) in this tab', 'news items · publishedAt'],
    ['stocks', 'About NSE stocks', 'Stories matched to an NSE stock or index', 'news items · tickers'],
    ['newest', 'Newest', 'How long ago the newest story in this tab was published', 'max publishedAt'],
    ['india', 'India effect', 'Stories with a channel into Indian markets (rates, currency, flows, sectors)', 'news items · indiaImpact'],
    ['outlets', 'Outlets', 'News sources that answered the last fetch', 'ingestion.sourceCount'],
    ['feed', 'Feed', 'Is the news feed being read', 'news feed state (ingestion, AI)']] as const;
  if (!first) {
    return ids.map(([id, label, help, source]) => (failed ? {id, label, value: null, reason: 'the news feed did not answer', help, source}
      : {id, label, value: null, loading: true, help, source}));
  }
  const items = (bodies.reduce<NewsStory[]>((all, b) => mergeStories(all, Array.isArray(b.items) ? b.items : []), []) as Item[]).filter((it) => inTab(it, tab));
  const at = first.fetchedAt || null;
  const base = {asOf: at, staleAfterS: NEWS_STALE_AFTER_S, closed};
  const today = istDateKey(now);
  const times = items.map((it) => Date.parse(String(it.publishedAt))).filter(Number.isFinite);
  const todays = items.filter((it) => istDateKey(it.publishedAt) === today);
  const lastHour = times.filter((t) => now - t <= 3600_000).length;
  const linked = items.filter((it) => Array.isArray(it.tickers) && it.tickers.length);
  const names = [...new Set(linked.flatMap((it) => (it.tickers as unknown[]).map((t) => (typeof t === 'string' ? t : String((t as {symbol?: string})?.symbol || '')))))].filter(Boolean);
  const newest = times.length ? Math.max(...times) : null;
  const mins = newest === null ? null : Math.max(0, Math.round((now - newest) / 60_000));
  const india = items.filter((it) => Array.isArray(it.indiaImpact) && it.indiaImpact.length);
  const ing = first.ingestion || {};
  const top = Math.max(0, ...items.map((it) => Number(it.verification?.sourceCount) || 0));
  const failures = failedSources(ing, first.fetchedAt);
  const errors = failures.length;
  const feed = aiOff ? ['Stored', 'AI is off: not analysed', 'act'] : ing.refreshing ? ['Refreshing', 'reading sources', 'info']
    : errors ? ['Partial', `${errors} source${errors === 1 ? '' : 's'} failed`, 'act']
      : aiBusy ? ['OK', aiBusy, 'info'] : ['OK', 'all sources read', 'ok'];
  const [[, l0, h0, s0], [, l1, h1, s1], [, l2, h2, s2], [, l3, h3, s3], [, l4, h4, s4], [, l5, h5, s5]] = ids;
  return [
    {id: 'today', label: l0, value: String(todays.length), change: lastHour ? `+${lastHour} in 1 h` : 'none in 1 h', state: 'info', help: h0, source: s0, ...base},
    {id: 'stocks', label: l1, value: String(linked.length), change: names.slice(0, 2).join(', ') || undefined, state: linked.length ? 'dec' : 'info', help: h1, source: s1, ...base},
    {id: 'newest', label: l2, value: mins === null ? null : mins >= 120 ? String(Math.round(mins / 60)) : String(mins), unit: mins === null ? undefined : mins >= 120 ? 'h ago' : 'min ago',
      reason: mins === null ? 'no dated story in this tab' : undefined, state: 'info', help: h2, source: s2, ...base},
    {id: 'india', label: l3, value: String(india.length), unit: india.length === 1 ? 'story' : 'stories', state: 'info', help: h3, source: s3, ...base},
    {id: 'outlets', label: l4, value: ing.sourceCount === undefined ? null : String(ing.sourceCount), change: top ? `${top} on the top story` : undefined,
      reason: ing.sourceCount === undefined ? 'the feed did not report its sources' : undefined, state: 'info', help: h4, source: s4, ...base},
    {id: 'feed', label: l5, value: feed[0], change: feed[1], state: feed[2] as NewsKpi['state'], help: h5, source: s5, failures, ...base},
  ];
}
