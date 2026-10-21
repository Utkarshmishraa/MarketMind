'use client';

import { useEffect, useState } from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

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

  useEffect(() => {
    // Enables TanStack Query browser devtools integrations to locate the app client.
    window.__TANSTACK_QUERY_CLIENT__ = client;
  }, [client]);

  // 6 Oct: the header's single refresh control (window event 'mia-refresh', lib/mia-refresh.js) re-reads every
  // active query, so React Query pages refresh without wiring anything themselves.
  useEffect(() => {
    const onRefresh = () => { client.invalidateQueries(); };
    window.addEventListener('mia-refresh', onRefresh);
    return () => window.removeEventListener('mia-refresh', onRefresh);
  }, [client]);

  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}
