'use client';
import {useCallback, useEffect, useRef, useState} from 'react';
import {getDashboardMarket, getMarketNews} from '@/lib/api-client';
import {orchestratorBaseUrl} from '@/lib/backend-transport';
import {DAY_REFRESH_MS, getPersonalDay} from '@/lib/day-summary';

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

function usePolling(load, ms) {
  useEffect(() => {
    load();
    const timer = setInterval(() => { if (!document.hidden) load(); }, ms);
    return () => clearInterval(timer);
  }, [load, ms]);
}

export function useOrchestratorIdeas() {
  const [state, setState] = useState({data: null, error: ''});
  const busy = useRef(false);
  const load = useCallback(async () => {
    if (busy.current) return; busy.current = true;
    try { setState({data: await getJson(`${ORCHESTRATOR_URL}/api/orchestrator/ideas/top?n=10`), error: ''}); }
    catch { setState(previous => ({...previous, error: 'Research service unavailable — retained results may be old.'})); }
    finally { busy.current = false; }
  }, []);
  usePolling(load, 60_000);
  return {...state, reload: load};
}

// T-213: index levels, India VIX and breadth from MIA's Kite-built Insight data service (:8004), relayed by the
// Orchestrator with its verdict (status, source timestamp). Not the remote reference feed. A failed refresh keeps
// the last values and its reason (e.g. "Kite session expired"); the strip then marks every tile stale.
export function useInsightIndices() {
  const [state, setState] = useState({data: null, error: ''});
  const load = useCallback(async () => {
    try { setState({data: await getJson(`${ORCHESTRATOR_URL}/api/market/indices`), error: ''}); }
    catch (error) {
      const reason = error?.name === 'AbortError' ? 'Index feed timed out' : error?.message || 'Index feed unavailable';
      setState(previous => ({...previous, error: reason}));
    }
  }, []);
  usePolling(load, 60_000);
  return state;
}

// T-256: the Trade Tracker's one day block (same numbers as Session control and the Orchestrator). `error` keeps the last
// block; the stat then shows it with the failure noted. No block yet = unknown ("—"), never 0.
export function usePersonalDay() {
  const [state, setState] = useState({data: null, asOf: null, error: ''});
  const load = useCallback(async () => {
    try { const {asOf, day} = await getPersonalDay(); setState({data: day, asOf, error: ''}); }
    catch (error) { setState(previous => ({...previous, error: error instanceof Error ? error.message : 'Day summary unavailable'})); }
  }, []);
  usePolling(load, DAY_REFRESH_MS);
  return state;
}

export function useServiceHealth() {
  const [state, setState] = useState({data: null, error: false});
  const load = useCallback(async () => {
    try { setState({data: await getJson(`${ORCHESTRATOR_URL}/health`, 5000), error: false}); }
    catch { setState(previous => ({...previous, error: true})); }
  }, []);
  usePolling(load, 60_000);
  return state;
}

export function useLatestNews() {
  const [state, setState] = useState({data: null, error: false});
  const load = useCallback(async () => {
    try { setState({data: await getMarketNews({limit: 3, windowHours: 72}), error: false}); }
    catch { setState(previous => ({...previous, error: true})); }
  }, []);
  usePolling(load, 120_000);
  return state;
}

export function useScanStatus(getStatus) {
  const [state, setState] = useState({data: null, error: ''});
  const load = useCallback(async () => {
    try { setState({data: await getStatus(), error: ''}); }
    catch { setState(previous => ({...previous, error: 'Scan status unavailable'})); }
  }, [getStatus]);
  usePolling(load, 10_000);
  return {...state, reload: load};
}

export function useIndexCatalogue() {
  const [state, setState] = useState({rows: [], error: ''});
  useEffect(() => {
    let active = true;
    getDashboardMarket('indices')
      .then(data => active && setState({rows: data.indices || [], error: ''}))
      .catch(() => active && setState({rows: [], error: 'Index catalogue unavailable'}));
    return () => { active = false; };
  }, []);
  return state;
}

// Index membership with Kite quotes in 50-symbol batches; membership survives a failed quote session.
export function useIndexUniverse(providerSymbol) {
  const [state, setState] = useState({name: '', items: [], indexQuote: null, status: 'LOADING', source: '', error: ''});
  useEffect(() => {
    if (!providerSymbol) return;
    let active = true, busy = false;
    const name = providerSymbol.replace(/^NSE:/, '');
    setState({name, items: [], indexQuote: null, status: 'LOADING', source: '', error: ''});
    async function load() {
      if (busy) return; busy = true;
      try {
        const [indexResult, membershipResult] = await Promise.allSettled([
          getDashboardMarket('quotes', `symbols=${encodeURIComponent(providerSymbol)}`),
          getDashboardMarket('members', `symbol=${encodeURIComponent(name)}`),
        ]);
        if (!active) return;
        const indexQuote = indexResult.status === 'fulfilled' ? (indexResult.value.quotes || [])[0] || null : null;
        if (membershipResult.status === 'rejected') throw new Error('membership');
        const membership = membershipResult.value, members = membership.members || [];
        const batches = [];
        for (let i = 0; i < members.length; i += 50) {
          batches.push(getDashboardMarket('quotes', new URLSearchParams(members.slice(i, i + 50).map(row => ['symbols', row.provider_symbol])).toString()));
        }
        const results = await Promise.allSettled(batches);
        if (!active) return;
        const bySymbol = new Map(results.flatMap(r => r.status === 'fulfilled' ? r.value.quotes || [] : []).map(row => [row.instrument, row]));
        const failed = results.some(r => r.status === 'rejected') || indexResult.status === 'rejected';
        setState({
          name, indexQuote, source: membership.source,
          status: membership.status === 'UNSUPPORTED' ? 'UNSUPPORTED' : failed ? 'DEGRADED' : membership.status || 'OK',
          error: membership.status === 'UNSUPPORTED' ? 'No verified company list for this index yet.'
            : failed ? 'Live quotes unavailable — Kite session needs a refresh. Showing membership only.' : '',
          items: members.map(row => {
            const quote = bySymbol.get(row.provider_symbol);
            return {
              symbol: row.symbol, companyName: row.name, sector: row.sector || 'Unclassified',
              currentPrice: quote?.last_price, dayChangePct: quote?.change_pct,
              quoteStatus: quote?.status || 'MISSING', quoteTimestamp: quote?.timestamp,
            };
          }),
        });
      } catch {
        if (active) setState(previous => ({...previous, items: [], status: 'UNAVAILABLE', error: 'Company list unavailable.'}));
      } finally { busy = false; }
    }
    load();
    const timer = setInterval(() => { if (!document.hidden) load(); }, 60_000);
    return () => { active = false; clearInterval(timer); };
  }, [providerSymbol]);
  return state;
}
