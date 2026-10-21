import { serverBackend } from '@/lib/server-backends.js';

export function createBrokerService({
  backendUrl = () => serverBackend('server'),
  request = (...args) => fetch(...args),
  timeout = seconds => AbortSignal.timeout(seconds),
} = {}) {
  return {
    saveKiteCredentials: async (body) => {
      const response = await request(`${backendUrl()}/broker/kite/credentials`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
        cache: 'no-store', signal: timeout(10000),
      });
      const data = await response.json().catch(() => ({}));
      return { status: response.status, ok: response.ok, data };
    },
    getKiteLogin: async () => {
      const response = await request(`${backendUrl()}/broker/kite/login`, {
        cache: 'no-store', redirect: 'manual', signal: timeout(10000),
      });
      return { status: response.status, location: response.headers.get('location') || '' };
    },
  };
}

export const brokerService = createBrokerService();
