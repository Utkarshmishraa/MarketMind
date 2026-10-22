'use client';
import {useRef} from 'react';
import {useQuery, useQueryClient} from '@tanstack/react-query';
import {useLiveQuery} from '@/lib/use-live-query';
import {getDashboardMarket} from '@/lib/api-client';
import {orchestratorBaseUrl} from '@/lib/backend-transport';
import {QUERY_KEYS} from '@/hooks/query-core';
import {useMarketIndices} from '@/hooks/useMarketIndices';

// T-129: same-origin proxy in the browser (no direct :8001 call); internal URL on the server.
export const ORCHESTRATOR_URL = orchestratorBaseUrl();

async function getJson(url, ms = 8000, init) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), ms);
  try {
    const response = await fetch(url, {cache: 'no-store', signal: controller.signal, ...init});
    const body = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(body.detail || `HTTP ${response.status}`);
    return body;
  } finally { clearTimeout(timer); }
}

/** Dashboard quote cadence follows the market phase: fast during the session, quiet when closed. */
export function dashboardPollIntervals(phaseId) {
  return ['OPENING', 'SESSION', 'AUCTION'].includes(phaseId)
    ? {indices: 5_000, companies: 15_000}
    : {indices: 60_000, companies: 60_000};
}

export function useOrchestratorIdeas() {
  const read = useLiveQuery({key: ['orchestrator', '/api/orchestrator/ideas/top?n=10'],
    url: `${ORCHESTRATOR_URL}/api/orchestrator/ideas/top?n=10`, intervalMs: 60_000});
  return {...read, error: read.error ? 'Research service unavailable — retained results may be old.' : '', reload: read.refetch};
}

// T-213: index levels, India VIX and breadth from MIA's Kite-built Insight data service (:8004), relayed by the
// Orchestrator with its verdict (status, source timestamp). Not the remote reference feed. A failed refresh keeps
// the last values and its reason (e.g. "Kite session expired"); the strip then marks every tile stale.
export function useInsightIndices(ms = 60_000) {
  const query = useMarketIndices(ms);
  return {data: query.data ?? null, error: query.error?.message || ''};
}

// The banner names the reason (status code / gate detail, timeout, network) instead of a bare "unavailable", so a
// failure causes stay distinct: upstream unavailable, timeout, or offline.
export function scanStatusError(error) {
  const reason = error?.name === 'AbortError' ? 'timed out'
    : error?.name === 'TypeError' ? 'network error (MIA web client not reachable)'
      : String(error?.message || '').trim();
  return reason ? `Scan status unavailable: ${reason}` : 'Scan status unavailable';
}

export function useScanStatus(getStatus) {
  const read = useLiveQuery({key: ['server', '/api/tickers/scan/status'], queryFn: getStatus, intervalMs: 10_000});
  return {...read, error: read.error ? scanStatusError(new Error(read.error)) : '', at: read.updatedAt, reload: read.refetch};
}

export function useIndexCatalogue() {
  const query = useQuery({queryKey: QUERY_KEYS.dashboardMarket('indices'), queryFn: () => getDashboardMarket('indices'),
    retry: false, staleTime: 60_000, refetchOnWindowFocus: false});
  return {rows: query.data?.indices || [], error: query.error ? 'Index catalogue unavailable' : ''};
}

function readDashboardMarket(client, resource, params, staleTime) {
  return client.fetchQuery({queryKey: QUERY_KEYS.dashboardMarket(resource, params),
    queryFn: () => getDashboardMarket(resource, params), staleTime, retry: false});
}

// Index membership with Kite quotes in 50-symbol batches; membership survives a failed quote session.
export function useIndexUniverse(providerSymbol, interval = 60_000) {
  const client = useQueryClient();
  const previous = useRef(null);
  const name = (providerSymbol || '').replace(/^NSE:/, '');
  const read = useLiveQuery({key: ['dashboard-universe', providerSymbol], enabled: Boolean(providerSymbol), intervalMs: interval,
    queryFn: async () => {
        const [indexResult, membershipResult] = await Promise.allSettled([
          readDashboardMarket(client, 'quotes', `symbols=${encodeURIComponent(providerSymbol)}`, Math.min(interval, 15_000)),
          readDashboardMarket(client, 'members', `symbol=${encodeURIComponent(name)}`, Math.min(interval, 15_000)),
        ]);
        const indexQuote = indexResult.status === 'fulfilled' ? (indexResult.value.quotes || [])[0] || null : null;
        if (membershipResult.status === 'rejected') throw new Error('membership');
        const membership = membershipResult.value, members = membership.members || [];
        const batches = [];
        for (let i = 0; i < members.length; i += 50) {
          batches.push(readDashboardMarket(client, 'quotes',
            new URLSearchParams(members.slice(i, i + 50).map(row => ['symbols', row.provider_symbol])).toString(),
            Math.min(interval, 15_000)));
        }
        const results = await Promise.allSettled(batches);
        if (!active) return;
        const bySymbol = new Map(results.flatMap(r => r.status === 'fulfilled' ? r.value.quotes || [] : []).map(row => [row.instrument, row]));
        const failed = results.some(r => r.status === 'rejected') || indexResult.status === 'rejected';
        return {
          name, indexQuote, source: membership.source,
          status: membership.status === 'UNSUPPORTED' ? 'UNSUPPORTED' : failed ? 'DEGRADED' : membership.status || 'OK',
          error: membership.status === 'UNSUPPORTED' ? 'No verified company list for this index yet.'
            : failed ? 'Live quotes unavailable — Kite session needs a refresh. Showing membership only.' : '',
          items: members.map(row => {
            const quote = bySymbol.get(row.provider_symbol);
            return {
              symbol: row.symbol, companyName: row.name, sector: row.sector || 'Unclassified',
              currentPrice: quote?.last_price, dayChangePct: quote?.change_pct, dayOpen: quote?.open,   // T-835
              quoteStatus: quote?.status || 'MISSING', quoteTimestamp: quote?.timestamp,
            };
          }),
        };
    }});
  if (read.data) previous.current = read.data;
  if (read.error) return {...(read.data || {name, items: []}), status: 'UNAVAILABLE', error: 'Company list unavailable.'};
  if (read.data) return read.data;
  // T-1017: keep the previous index's named list until the new index replaces it atomically.
  if (previous.current?.items.length) return {...previous.current, status: 'SWITCHING', switchingTo: name, error: ''};
  return {name, items: [], indexQuote: null, status: 'LOADING', source: '', error: ''};
}
