import { serverBackend } from '@/lib/server-backends.js';

export function createBrokerService({
  backendUrl = () => serverBackend('athena'),
  request = (...args) => fetch(...args),
  timeout = seconds => AbortSignal.timeout(seconds),
} = {}) {
  async function requestAthena(path, init = {}) {
    const response = await request(`${backendUrl()}${path}`, {
      cache: 'no-store', ...init, signal: init.signal ?? timeout(10000),
    });
    const data = await response.json().catch(() => ({}));
    return { status: response.status, ok: response.ok, data, location: response.headers?.get?.('location') || '' };
  }

  return {
    listAccounts: () => requestAthena('/broker/accounts'),
    createAccount: (body) => requestAthena('/broker/accounts', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) }),
    activateAccount: (id) => requestAthena(`/broker/accounts/${encodeURIComponent(id)}/activate`, { method: 'PUT' }),
    updateAccount: (id, body) => requestAthena(`/broker/accounts/${encodeURIComponent(id)}`, { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }),
    removeAccount: (id) => requestAthena(`/broker/accounts/${encodeURIComponent(id)}`, { method: 'DELETE' }),
    getActive: () => requestAthena('/broker/active'),
    getKiteStatus: () => requestAthena('/broker/kite/status'),
    saveKiteCredentials: (body) => requestAthena('/broker/kite/credentials', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
    }),
    getKiteLogin: async () => {
      const response = await request(`${backendUrl()}/broker/kite/login`, {
        cache: 'no-store', redirect: 'manual', signal: timeout(10000),
      });
      return { status: response.status, location: response.headers.get('location') || '' };
    },
    connectKite: (body) => requestAthena('/broker/kite/connect', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }),
    completeKite: (body) => requestAthena('/broker/kite/complete', {
      method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body), signal: timeout(20000),
    }),
    disconnectKite: () => requestAthena('/broker/kite/disconnect', { method: 'POST' }),
    getKiteDiagnostics: () => requestAthena('/broker/kite/diagnostics'),
  };
}

export const brokerService = createBrokerService();
