import http from 'http';
import { serverBackendRequestOptions } from '@/lib/server-backends.js';
import { tickerUniverseOfflineDto } from './universe-dto.js';

const lastUniverseByQuery = new Map();

function traceHeaders(request, path) {
  const headers = {};
  const requestId = request.headers.get('x-request-id');
  const correlationId = request.headers.get('x-correlation-id');
  let page = request.headers.get('x-client-page');
  if (!page) {
    try {
      const referer = request.headers.get('referer');
      page = referer ? new URL(referer).pathname : '-';
    } catch {
      page = '-';
    }
  }
  const action = request.headers.get('x-client-action') || `GET /api${path}`;
  if (requestId) headers['x-request-id'] = requestId;
  if (correlationId) headers['x-correlation-id'] = correlationId;
  if (page) headers['x-client-page'] = page;
  if (action) headers['x-client-action'] = action;
  return headers;
}

function backendRequest(method, path, timeoutMs, headers) {
  return new Promise((resolve, reject) => {
    const req = http.request(
      serverBackendRequestOptions('athena', path, method, headers),
      (res) => {
        const parts = [];
        res.on('data', (chunk) => parts.push(chunk));
        res.on('end', () => {
          const raw = Buffer.concat(parts).toString('utf-8');
          if (!raw) {
            resolve({ status: res.statusCode || 502, data: {} });
            return;
          }
          try {
            resolve({ status: res.statusCode || 502, data: JSON.parse(raw) });
          } catch {
            reject(new Error('backend non-json response'));
          }
        });
      }
    );
    req.setTimeout(timeoutMs, () => {
      req.destroy();
      reject(new Error('backend timeout'));
    });
    req.on('error', reject);
    req.end();
  });
}

export function createTickerUniverseService({ requestBackend = backendRequest, now = Date.now } = {}) {
  const cache = new Map();

  return {
    async getUniverse(request) {
      const query = new URL(request.url).search || '';
      const path = `/tickers/universe${query}`;
      try {
        const result = await requestBackend('GET', path, 45000, traceHeaders(request, path));
        if (result.status >= 200 && result.status < 300 && result.data && typeof result.data === 'object') {
          cache.set(query, { data: result.data, savedAt: now() });
        }
        return result;
      } catch {
        const cached = cache.get(query);
        if (cached?.data) return { status: 200, data: { ...cached.data, stale: true } };
        return { status: 200, data: tickerUniverseOfflineDto() };
      }
    },

    async syncUniverse(request, { forceRefresh }) {
      const params = new URLSearchParams();
      params.set('force_refresh', forceRefresh ? 'true' : 'false');
      const path = `/tickers/universe/sync?${params.toString()}`;
      return requestBackend('POST', path, 180000, traceHeaders(request, path));
    },
  };
}

export const tickerUniverseService = createTickerUniverseService();
