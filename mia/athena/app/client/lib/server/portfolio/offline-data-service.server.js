import { serverBackend } from '@/lib/server-backends.js';
import { offlineDataFallbackDto, offlineDataResponseDto } from './offline-data-dto.js';

const CACHE_TTL_MS = 20000;

export function createOfflineDataService({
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
      const started = now();
      try {
        const response = await request(`${backendUrl()}/zerodha/offline-data/status`, {
          cache: 'no-store', signal: timeout(8000), headers,
        });
        logger.info('[athena-proxy] GET /api/zerodha/offline-data/status ->', response.status, `${now() - started}ms`, requestId);
        if (!response.ok) return { status: 200, body: cachedPayload || offlineDataFallbackDto() };
        const body = offlineDataResponseDto(await response.json());
        cachedPayload = body;
        cachedAt = now();
        return { status: 200, body };
      } catch {
        logger.warn('[athena-proxy] GET /api/zerodha/offline-data/status -> fallback', `${now() - started}ms`, requestId);
        return { status: 200, body: cachedPayload || offlineDataFallbackDto() };
      }
    },
  };
}

export const offlineDataService = createOfflineDataService();
