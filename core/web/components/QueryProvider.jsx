'use client';

import { useEffect, useState } from 'react';
import { QueryClient, QueryClientProvider, notifyManager } from '@tanstack/react-query';
import { useDataHubBridge } from '@/hooks/query-core';
import { getDataHub } from '@/lib/data-hub';

// T-586 follow-up: the tab's data hub starts as the app's code loads, so its hello reaches the other tabs of this browser
// (and their answer comes back) before the first read of the page: a new tab joins as a follower and loads from the
// leader's answers instead of fetching everything once more.
if (typeof window !== 'undefined') getDataHub();

// T-1227 root cause: React Query hands every result to the components through notifyManager, whose default scheduler is
// setTimeout(0). A frozen page clock (Playwright clock.pauseAt in the fixed-time specs; a throttled background tab)
// never fires that timer, so a page showed "Checking…" with its answer already in the cache. A microtask flushes the
// same batch without a timer.
if (typeof queueMicrotask === 'function') notifyManager.setScheduler(queueMicrotask);

// Single shared QueryClient for the whole app. TanStack Query is the source
// of truth for all server-derived data: pages seed their cache via
// `useQuery`, and WebSocket subscriptions push live updates straight into
// that same cache via `queryClient.setQueryData(...)`. Any component reading
// the same query key (in any page) automatically re-renders with the fresh
// value — no prop drilling, no duplicated fetch/poll logic per page.
export default function QueryProvider({ children }) {
  const [client] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            staleTime: 15_000,
            gcTime: 600_000,
            structuralSharing: true,
            refetchOnWindowFocus: false,
            retry: 1,
          },
        },
      })
  );

  // T-586 follow-up: answers another tab of this browser fetched land here at once; change events re-read what they name
  useDataHubBridge(client);

  useEffect(() => {
    // Enables TanStack Query browser devtools integrations to locate the app client.
    window.__TANSTACK_QUERY_CLIENT__ = client;
  }, [client]);

  // 6 Oct: the header's single refresh control (window event 'mia-refresh', lib/mia-refresh.ts) re-reads every
  // active query, so React Query pages refresh without wiring anything themselves.
  useEffect(() => {
    const onRefresh = () => { client.invalidateQueries(); };
    window.addEventListener('mia-refresh', onRefresh);
    return () => window.removeEventListener('mia-refresh', onRefresh);
  }, [client]);

  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}
