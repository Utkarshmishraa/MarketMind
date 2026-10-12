import { serverBackend } from '@/lib/server-backends.js';
import { candleReportFallbackDto, candleReportResponseDto } from './candle-report-dto.js';

const CACHE_TTL_MS = 20000;
const COLD_TIMEOUT_MS = 12000;
const WARM_TIMEOUT_MS = 5000;

export function createCandleReportService({
  backendUrl = () => serverBackend('athena'),
  request = (...args) => fetch(...args),
  timeout = milliseconds => AbortSignal.timeout(milliseconds),
  now = () => Date.now(),
  logger = console,
} = {}) {
  let cachedPayload = null;
  let cachedAt = 0;

  return {
    async get({ headers, requestId = '-' }) {
      if (cachedPayload && now() - cachedAt <= CACHE_TTL_MS) return { status: 200, body: cachedPayload };

      const timeoutMs = cachedPayload ? WARM_TIMEOUT_MS : COLD_TIMEOUT_MS;
      const started = now();
      try {
        const response = await request(`${backendUrl()}/zerodha/candles/report`, {
          cache: 'no-store',
          signal: timeout(timeoutMs),
          headers,
        });
        logger.info('[athena-proxy] GET /api/zerodha/candles/report ->', response.status, `${now() - started}ms`, requestId);
        if (!response.ok) return { status: 200, body: cachedPayload || candleReportFallbackDto() };
        const data = candleReportResponseDto(await response.json());
        cachedPayload = data;
        cachedAt = now();
        return { status: 200, body: data };
      } catch {
        logger.warn('[athena-proxy] GET /api/zerodha/candles/report -> fallback', `${now() - started}ms`, requestId);
        return { status: 200, body: cachedPayload || candleReportFallbackDto() };
      }
    },
  };
}

export const candleReportService = createCandleReportService();
