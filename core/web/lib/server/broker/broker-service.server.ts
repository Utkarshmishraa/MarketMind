import { serverBackend } from '@/lib/front-door.cjs';
import { serviceTokenHeaders } from '@/lib/server/service-token.server';
import { LOOPBACK_WRITE_HEADER } from '@/lib/host-guard.mjs';

type Fetch = (input: string, init?: RequestInit) => Promise<Response>;
export type BrokerService = ReturnType<typeof createBrokerService>;
export function createBrokerService({
  backendUrl = () => serverBackend('broker'),
  request = ((input, init) => fetch(input, init)) as Fetch,
  timeout = (ms: number) => AbortSignal.timeout(ms),
  tokenHeaders = () => serviceTokenHeaders() as Record<string, string>,   // T-1190: the server's write routes need the service token
}: {backendUrl?: () => string; request?: Fetch; timeout?: (ms: number) => AbortSignal; tokenHeaders?: () => Record<string, string>} = {}) {
  return {
    // only called after brokerController's owner check: the owner's mark (T-1768) goes with it, the broker refuses without
    saveKiteCredentials: async (body: unknown) => {
      const response = await request(`${backendUrl()}/kite/credentials`, {
        method: 'POST', headers: { 'Content-Type': 'application/json', ...tokenHeaders(), [LOOPBACK_WRITE_HEADER]: '1' },
        body: JSON.stringify(body),
        cache: 'no-store', signal: timeout(10000),
      });
      const data: Record<string, unknown> = await response.json().catch(() => ({}));
      return { status: response.status, ok: response.ok, data };
    },
    getKiteLogin: async (account = '') => {
      // T-3313: a second account's login names it; the primary account's call is unchanged
      const query = account ? `?${new URLSearchParams({ account })}` : '';
      const response = await request(`${backendUrl()}/kite/login${query}`, {
        cache: 'no-store', redirect: 'manual', signal: timeout(10000),
      });
      return { status: response.status, location: response.headers.get('location') || '' };
    },
  };
}

export const brokerService = createBrokerService();
