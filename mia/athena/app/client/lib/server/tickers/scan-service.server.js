import http from 'http';
import { serverBackendRequestOptions } from '@/lib/server-backends.js';
import { tickerScanOfflineDto, tickerScanNonJsonDto } from './scan-dto.js';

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

function backendRequest(method, path, timeoutMs, headers = {}, nonJson = 'reject') {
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
            if (nonJson === 'raw') {
              resolve({ status: res.statusCode || 502, data: tickerScanNonJsonDto(raw) });
            } else {
              reject(new Error('backend non-json response'));
            }
          }
        });
        res.on('error', reject);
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

export function createTickerScanService({ requestBackend = backendRequest, now = Date.now } = {}) {
  let lastGoodStatus = null;
  let lastGoodAt = 0;

  return {
    async getStatus(request) {
      const path = '/tickers/scan/status';
      try {
        const result = await requestBackend('GET', path, 10000, traceHeaders(request, path));
        if (result.status >= 200 && result.status < 300 && result.data && typeof result.data === 'object') {
          lastGoodStatus = result.data;
          lastGoodAt = now();
        }
        return result;
      } catch (error) {
        if (lastGoodStatus && typeof lastGoodStatus === 'object') {
          return {
            status: 200,
            data: {
              ...lastGoodStatus,
              stale: true,
              staleAgeMs: Math.max(0, now() - lastGoodAt),
              lastError: lastGoodStatus.lastError || (error instanceof Error ? error.message : 'backend-unreachable'),
            },
          };
        }
        return { status: 200, data: tickerScanOfflineDto(error) };
      }
    },

    async run(request, { forceUniverseRefresh, maxSymbols }) {
      const params = new URLSearchParams();
      if (forceUniverseRefresh) params.set('force_universe_refresh', 'true');
      if (Number(maxSymbols) > 0) params.set('max_symbols', String(Number(maxSymbols)));
      const query = params.toString();
      const path = `/tickers/scan/run${query ? `?${query}` : ''}`;
      return requestBackend('POST', path, 6000, {}, 'raw');
    },
  };
}

export const tickerScanService = createTickerScanService();
