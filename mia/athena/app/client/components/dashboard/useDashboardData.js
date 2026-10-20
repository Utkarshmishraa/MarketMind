'use client';
import {useCallback, useEffect, useRef, useState} from 'react';
import {getDashboardMarket} from '@/lib/api-client';
import {orchestratorBaseUrl} from '@/lib/backend-transport';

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

export function startPolling(load, ms) {
  const timer = setInterval(() => { if (typeof document === 'undefined' || !document.hidden) load(); }, ms);
  return () => clearInterval(timer);
}

function usePolling(load, ms) {
  useEffect(() => {
    load();
    return startPolling(load, ms);
  }, [load, ms]);
}

/** Dashboard quote cadence follows the market phase: fast during the session, quiet when closed. */
export function dashboardPollIntervals(phaseId) {
  return ['OPENING', 'SESSION', 'AUCTION'].includes(phaseId)
    ? {indices: 5_000, companies: 15_000}
    : {indices: 60_000, companies: 60_000};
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
export function useInsightIndices(ms = 60_000) {
  const [state, setState] = useState({data: null, error: ''});
  const busy = useRef(false);
  const load = useCallback(async () => {
    // An 8 s request can outlive the 5 s session poll. Keep one refresh in flight so a slow quote queue does not
    // amplify itself; after a failure, the next scheduled poll still retries normally.
    if (busy.current) return;
    busy.current = true;
    try {
      // React StrictMode can remount the hook during development while the first request is still pending.
      // Share that request across hook instances too; each mounted instance still applies its own result.
      if (!insightIndicesInFlight) {
        insightIndicesInFlight = getJson(`${ORCHESTRATOR_URL}/api/market/indices`)
          .finally(() => { insightIndicesInFlight = null; });
      }
      const body = await insightIndicesInFlight;
      // An unavailable provider answers 200 with status UNAVAILABLE: keep the last values and show the reason.
      if (body?.status === 'UNAVAILABLE') { setState(previous => ({...previous, error: body.detail || 'Index feed unavailable'})); return; }
      setState({data: body, error: ''});
    }
    catch (error) {
      const reason = error?.name === 'AbortError' ? 'Index feed timed out' : error?.message || 'Index feed unavailable';
      setState(previous => ({...previous, error: reason}));
    } finally { busy.current = false; }
  }, []);
  usePolling(load, ms);
  return state;
}

let insightIndicesInFlight = null;

export function useServiceHealth() {
  const [state, setState] = useState({data: null, error: false, at: null});
  const load = useCallback(async () => {
    try { setState({data: await getJson(`${ORCHESTRATOR_URL}/health`, 5000), error: false, at: Date.now()}); }
    catch { setState(previous => ({...previous, error: true})); }
  }, []);
  usePolling(load, 60_000);
  return state;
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
  const [state, setState] = useState({data: null, error: '', at: null});
  const load = useCallback(async () => {
    try { setState({data: await getStatus(), error: '', at: Date.now()}); }
    catch (error) { setState(previous => ({...previous, error: scanStatusError(error)})); }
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
export function useIndexUniverse(providerSymbol, interval = 60_000) {
  const [state, setState] = useState({name: '', items: [], indexQuote: null, status: 'LOADING', source: '', error: ''});
  useEffect(() => {
    if (!providerSymbol) return;
    let active = true, busy = false;
    const name = providerSymbol.replace(/^NSE:/, '');
    // T-1017 (owner 18 Oct): switching the index used to empty the list, so the map became a skeleton and redrew (the
    // 'flicker'). The current companies stay on screen, under their own name, until the new list replaces them in one step.
    setState(prev => (prev.items.length && prev.name !== name
      ? {...prev, status: 'SWITCHING', switchingTo: name, error: ''}
      : {name, items: [], indexQuote: null, status: 'LOADING', source: '', error: ''}));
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
              currentPrice: quote?.last_price, dayChangePct: quote?.change_pct, dayOpen: quote?.open,   // T-835
              quoteStatus: quote?.status || 'MISSING', quoteTimestamp: quote?.timestamp,
            };
          }),
        });
      } catch {
        if (active) setState(previous => ({...previous, items: [], status: 'UNAVAILABLE', error: 'Company list unavailable.'}));
      } finally { busy = false; }
    }
    load();
    const stopPolling = startPolling(load, interval);
    return () => { active = false; stopPolling(); };
  }, [providerSymbol, interval]);
  return state;
}
