import { serverBackend } from '@/lib/server-backends.js';
import { livePricesErrorDto, livePricesResponseDto } from './live-prices-dto.js';

const unavailable = () => ({ status: 503, body: { source: 'none', prices: [], errors: ['live_prices_unavailable'] } });

export function createLivePricesService({
  backendUrl = () => serverBackend('athena'),
  request = (...args) => fetch(...args),
  timeout = milliseconds => AbortSignal.timeout(milliseconds),
} = {}) {
  return {
    async get(requestContext) {
      const symbols = new URL(requestContext.url).searchParams.get('symbols');
      const query = symbols ? `?symbols=${encodeURIComponent(symbols)}` : '';
      try {
        const response = await request(`${backendUrl()}/zerodha/live-prices${query}`, {
          method: 'GET',
          cache: 'no-store',
          signal: timeout(20000),
        });
        let body;
        try { body = await response.json(); } catch { body = null; }
        if (!response.ok) return { status: response.status, body: livePricesErrorDto(body) };
        return { status: 200, body: livePricesResponseDto(body) };
      } catch {
        return unavailable();
      }
    },
  };
}

export const livePricesService = createLivePricesService();
