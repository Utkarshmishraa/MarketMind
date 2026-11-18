// @ts-nocheck T-4123: JSDoc backlog of tsconfig.checkjs.json; delete this line once the file checks clean
import { serverBackend } from '@/lib/front-door.cjs';
import { serviceTokenHeaders } from '@/lib/server/service-token.server.js';
import { LOOPBACK_WRITE_HEADER } from '@/lib/host-guard.mjs';

export function createBrokerService({
  backendUrl = () => serverBackend('broker'),
  request = (...args) => fetch(...args),
  timeout = seconds => AbortSignal.timeout(seconds),
  tokenHeaders = () => serviceTokenHeaders(),   // T-1190: the server's write routes need the service token
} = {}) {
  return {
    // only called after brokerController's owner check: the owner's mark (T-1768) goes with it, the broker refuses without
    saveKiteCredentials: async (body) => {
      const response = await request(`${backendUrl()}/kite/credentials`, {
        method: 'POST', headers: { 'Content-Type': 'application/json', ...tokenHeaders(), [LOOPBACK_WRITE_HEADER]: '1' },
        body: JSON.stringify(body),
        cache: 'no-store', signal: timeout(10000),
      });
      const data = await response.json().catch(() => ({}));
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
