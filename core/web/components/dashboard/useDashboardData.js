'use client';
import {useEffect, useRef} from 'react';
import {useQuery, useQueryClient} from '@tanstack/react-query';
import {liveResult, useLiveQuery} from '@/lib/use-live-query';
import {getDashboardMarket} from '@/lib/api-client';
import {ideasBaseUrl} from '@/lib/backend-transport';
import {QUERY_KEYS, useDataset} from '@/hooks/query-core';
import {useMarketIndices} from '@/hooks/useMarketIndices';
import {useHeldChoice} from '@/lib/held-choice';
import {DAY_TYPE_PATH} from './day-type-model';

// T-129: same-origin proxy in the browser (no direct :8001 call); internal URL on the server.
export const ORCHESTRATOR_URL = ideasBaseUrl();

/** Dashboard quote cadence follows the market phase: fast during the session, quiet when closed. */
export function dashboardPollIntervals(phaseId) {
  return ['SESSION', 'AUCTION'].includes(phaseId)
    ? {indices: 5_000, companies: 15_000}
    : {indices: 60_000, companies: 60_000};
}

export function useIdeaList() {
  const read = liveResult(useDataset('topIdeas'));
  return {...read, error: read.error ? 'Research service unavailable — retained results may be old.' : '', reload: read.refetch};
}

// T-213: index levels, India VIX and breadth from core's Kite-built Insight data service (:8004), relayed by the
// Orchestrator with its verdict (status, source timestamp). Not the remote reference feed. A failed refresh keeps
// the last values and its reason (e.g. "Kite session expired"); the strip then marks every tile stale.
export function useInsightIndices(ms = 60_000) {
  const query = useMarketIndices(ms);
  return {data: query.data ?? null, error: query.error?.message || '', refetch: query.refetch, at: query.dataUpdatedAt};
}

// The banner names the reason (status code / gate detail, timeout, network) instead of a bare "unavailable", so a
// failure causes stay distinct: upstream unavailable, timeout, or offline.
export function scanStatusError(error) {
  const reason = error?.name === 'AbortError' ? 'timed out'
    : error?.name === 'TypeError' ? 'network error (web app not reachable)'
      : String(error?.message || '').trim();
  return reason ? `Scan status unavailable: ${reason}` : 'Scan status unavailable';
}

/** T-3610: the research scan is the ideas service's daily ranking (POST /api/ideas/list/scan); its progress is that
 *  service's scan state (GET /api/ideas/list/status: state, done of total). Was the broker's retired ticker scanner. */
export const RESEARCH_SCAN_STATUS_PATH = '/api/ideas/list/status';
export function researchScanStatus(body) {
  const done = Number(body?.done), total = Number(body?.total);
  const counted = body?.done != null && Number.isFinite(done) && Number.isFinite(total) && total > 0;
  return {running: body?.state === 'RUNNING', symbolsProcessed: counted ? done : null, symbolsTotal: counted ? total : null,
    progressPct: counted ? Math.round(Math.min(done, total) / total * 100) : null};
}
export function useScanStatus() {
  const read = useLiveQuery({key: ['orchestrator', RESEARCH_SCAN_STATUS_PATH], url: `${ORCHESTRATOR_URL}${RESEARCH_SCAN_STATUS_PATH}`,
    intervalMs: 10_000, market: true, select: researchScanStatus});
  return {...read, error: read.error ? scanStatusError(new Error(read.error)) : '', at: read.updatedAt, reload: read.refetch};
}

/** Owner 7 Nov 2026: the live move of the watchlist's picks, once the list's session has opened (before that Home also reads the stored stories). Every tab shares one poll (a `url` read) at the page's quote period, slower off-market. */
export const WATCHLIST_LIVE_PATH = '/api/ideas/premarket-plan/watchlist-live';
export function useWatchlistLive(block, ms, {includeUpcoming = false} = {}) {
  return useLiveQuery({key: ['orchestrator', WATCHLIST_LIVE_PATH], url: `${ORCHESTRATOR_URL}${WATCHLIST_LIVE_PATH}`, intervalMs: ms,
    market: true, enabled: block?.state === 'PAST' || (includeUpcoming && block?.state === 'UPCOMING')}).data;
}

/** T-3761 / T-3762: the day-type call by the first hour and its record (GET /api/ideas/day-type; the night's stored table and the
 *  service's NIFTY 50 bars), for Home's Trade ideas card. Owner and tester screens only (the front door's private list). */
export function useDayType(on = true) {
  return useLiveQuery({key: ['orchestrator', DAY_TYPE_PATH], url: `${ORCHESTRATOR_URL}${DAY_TYPE_PATH}`, intervalMs: 60_000, market: true, enabled: on});
}

/** Owner 12 Nov 2026: the Next up scanner's shortlist (GET /api/ideas/next-up, from the ideas service's memory; it
 *  changes once per 5-minute close), for the Charts rail. */
export const NEXT_UP_PATH = '/api/ideas/next-up';
export function useNextUp(ms = 60_000) {
  return useLiveQuery({key: ['orchestrator', NEXT_UP_PATH], url: `${ORCHESTRATOR_URL}${NEXT_UP_PATH}`, intervalMs: ms, market: true});
}

/** Owner 12 Nov 2026: each pick's sector, from the heatmap's own member list (GET /kite/dashboard/members, NSE's
 *  NIFTY 500 file kept by the broker: no quotes, no Kite call), read once a day. Map symbol -> sector; empty until read. */
export const SECTOR_MAP_INDEX = 'NIFTY 500';
export const sectorMapOf = body => new Map((body?.members || []).filter(m => m && m.symbol && m.sector).map(m => [String(m.symbol), String(m.sector)]));
const NO_SECTORS = new Map();
export function useSectorMap() {
  const query = useQuery({queryKey: QUERY_KEYS.dashboardMarket('members', `symbol=${SECTOR_MAP_INDEX}`),
    queryFn: () => getDashboardMarket('members', `symbol=${encodeURIComponent(SECTOR_MAP_INDEX)}`).then(sectorMapOf),
    retry: false, staleTime: 6 * 3600_000, refetchOnWindowFocus: false});
  return query.data || NO_SECTORS;
}

export function useIndexCatalogue() {
  const query = useQuery({queryKey: QUERY_KEYS.dashboardMarket('indices'), queryFn: () => getDashboardMarket('indices'),
    retry: false, staleTime: 60_000, refetchOnWindowFocus: false});
  return {rows: query.data?.indices || [], error: query.error ? 'Index catalogue unavailable' : '', refetch: query.refetch, at: query.dataUpdatedAt};
}

// T-1328: a quote batch the server answered with PENDING rows or an `error` (Kite still fetching, the market-data service
// busy) is never reused from the cache: the quick re-read below must reach the server again.
const batchesOf = body => body?.quote_batches || [body];
const unsettled = body => batchesOf(body).some(b => Boolean(b?.error || b?.failed) || (b?.quotes || []).some(row => row.status === 'PENDING'));
function readDashboardMarket(client, resource, params, staleTime) {
  return client.fetchQuery({queryKey: QUERY_KEYS.dashboardMarket(resource, params),
    queryFn: () => getDashboardMarket(resource, params), retry: false,
    staleTime: query => (unsettled(query.state.data) ? 0 : staleTime)});
}

/** T-1328: how soon the heatmap asks again while some quotes are still loading, and for how many tries (then the
 * normal cadence). Short, bounded: Kite REST answers the instruments the stream does not hold within a few seconds. */
export const UNIVERSE_RETRY = Object.freeze({ms: 3_000, tries: 6});

/** Pure: the universe's state line from the per-company quote states and the server's batch reasons. */
export function universeStatus({membership, items, reasons, failed}) {
  if (membership.status === 'UNSUPPORTED') return {status: 'UNSUPPORTED', error: 'No verified company list for this index yet.', pending: 0};
  const pending = items.filter(i => i.quoteStatus === 'PENDING').length;
  const priced = items.filter(i => Number.isFinite(Number(i.dayChangePct))).length;
  const why = [...new Set(reasons)].join('; ');
  if (failed || (why && !priced)) {
    return {status: 'DEGRADED', pending,
      error: `Live quotes could not be read${why ? ` (${why})` : ''} · company list only · retrying`};
  }
  const words = [pending ? `${pending} of ${items.length} quotes still loading from Kite…` : '',
    why ? `Some quotes are older than usual (${why}).` : ''].filter(Boolean).join(' ');
  return {status: pending ? 'FILLING' : membership.status || 'OK', pending, error: words};
}

// T-3268: index membership and its Kite quotes in ONE read (/kite/dashboard/universe: the server reads the member list,
// then every 50-symbol batch side by side); membership survives a failed quote batch, which names its reason.
// T-1328: no quote of the index itself here (nothing showed it; it cost one more Kite quote per poll and its failure
// marked the whole map DEGRADED). The index level is the shell's one /api/market/indices read.
export async function readIndexUniverse(client, name, interval) {
  let membership;
  try { membership = await readDashboardMarket(client, 'universe', `symbol=${encodeURIComponent(name)}`, Math.min(interval, 15_000)); }
  catch { throw new Error('membership'); }
  const members = membership.members || [];
  const batches = membership.quote_batches || [];
  const bySymbol = new Map(batches.flatMap(b => b.quotes || []).map(row => [row.instrument, row]));
  const failed = batches.some(b => b.failed);
  const reasons = batches.flatMap(b => [b.error, b.failed].filter(Boolean));
  const items = members.map(row => {
    const quote = bySymbol.get(row.provider_symbol);
    return {
      symbol: row.symbol, companyName: row.name, sector: row.sector || 'Unclassified',
      currentPrice: quote?.last_price, dayChangePct: quote?.change_pct, dayOpen: quote?.open,   // T-835
      quoteStatus: quote?.status || (failed ? 'PENDING' : 'MISSING'), quoteTimestamp: quote?.timestamp,
    };
  });
  return {name, source: membership.source, items, ...universeStatus({membership, items, reasons, failed})};
}

/** T-4056 (owner 17 Nov 2026: "sometime data for particular index is not loading when clicked"): the read asks again
 *  soon while quotes are still loading, a batch failed or the read itself failed (it said "retrying" and waited a whole
 *  poll period, a minute off-market). Pure. */
export const universeWaiting = (data, error) => Boolean(error) || Boolean(data?.pending) || data?.status === 'DEGRADED';

export function useIndexUniverse(providerSymbol, interval = 60_000) {
  const client = useQueryClient();
  const retry = useRef({key: '', tries: 0});
  const name = (providerSymbol || '').replace(/^NSE:/, '');
  const read = useLiveQuery({key: ['dashboard-universe', providerSymbol], enabled: Boolean(providerSymbol), intervalMs: interval, market: true,
    queryFn: () => readIndexUniverse(client, name, interval)});
  // T-1328: while quotes are still loading (or a batch failed), ask again soon, a bounded number of times per index;
  // the normal cadence takes over after that, and the state line says what is missing.
  const refetch = read.refetch;
  const waiting = universeWaiting(read.data, read.error);
  // T-1017 / T-4056: the last list WITH companies stays drawn, under its own name and marked updating, until the picked
  // index answers (lib/held-choice.ts); an index with no list (UNSUPPORTED) is drawn at once but never held, so the next
  // switch still has a list to show
  const held = useHeldChoice(providerSymbol, read.data, Boolean(read.data), Boolean(read.data?.items?.length));
  if (retry.current.key !== providerSymbol) retry.current = {key: providerSymbol, tries: 0};
  useEffect(() => {
    if (!waiting || retry.current.tries >= UNIVERSE_RETRY.tries) return undefined;
    const timer = setTimeout(() => { retry.current.tries += 1; refetch(); }, UNIVERSE_RETRY.ms);
    return () => clearTimeout(timer);
  }, [waiting, refetch, read.updatedAt, read.isFetching, providerSymbol]);   // a failed re-read changes no updatedAt: its end re-arms
  if (read.data && !waiting) retry.current.tries = 0;
  return universeShown({data: read.data, error: read.error, held, name, refetch, at: read.updatedAt});
}

/** The universe the page draws, pure: the picked index's answer; while it is on its way the last list held (SWITCHING,
 *  named, `switchingTo` the picked one); before any list, LOADING. A failed read keeps its last list and says so. */
export function universeShown({data, error, held, name, refetch = undefined, at = null}) {
  if (error) return {...(data || {name, items: []}), status: 'UNAVAILABLE', error: 'Company list could not be read · retrying', refetch, at};
  if (data) return {...data, refetch, at};
  if (held?.updating && held.value?.items?.length) return {...held.value, status: 'SWITCHING', switchingTo: name, error: '', refetch, at};
  return {name, items: [], status: 'LOADING', source: '', error: '', refetch, at};
}
