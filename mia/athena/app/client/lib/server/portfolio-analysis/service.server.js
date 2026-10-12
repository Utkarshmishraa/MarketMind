import { serverBackend } from '@/lib/server-backends.js';
import { portfolioAnalysisFallbackDto, portfolioAnalysisResponseDto } from './dto.js';

const CACHE_TTL_MS = 8000;

function traceHeaders(request, path) {
  const headers = {};
  const get = (name) => request?.headers?.get?.(name) || '';
  const requestId = get('x-request-id');
  const correlationId = get('x-correlation-id');
  let page = get('x-client-page');
  if (!page) {
    try {
      page = get('referer') ? new URL(get('referer')).pathname : '-';
    } catch {
      page = '-';
    }
  }
  const action = get('x-client-action') || `GET /api${path}`;
  if (requestId) headers['x-request-id'] = requestId;
  if (correlationId) headers['x-correlation-id'] = correlationId;
  if (page) headers['x-client-page'] = page;
  if (action) headers['x-client-action'] = action;
  return headers;
}

export function createPortfolioAnalysisService({
  backendUrl = () => serverBackend('athena'),
  request = (...args) => fetch(...args),
  now = Date.now,
  logger = console,
} = {}) {
  const inflight = new Map();
  const cache = new Map();

  function cached(key) {
    const entry = cache.get(key);
    return entry && now() - entry.at <= CACHE_TTL_MS ? entry : null;
  }

  function fallback(key) {
    const stale = cache.get(key);
    return { status: 200, body: portfolioAnalysisResponseDto(stale ? stale.data : portfolioAnalysisFallbackDto(now)) };
  }

  return {
    async get(query = '', requestContext = null) {
      const start = now();
      const key = query || '__default__';
      const fresh = cached(key);
      if (fresh) return { status: 200, body: portfolioAnalysisResponseDto(fresh.data) };

      if (inflight.has(key)) {
        const pending = await inflight.get(key);
        return { status: pending.status, body: portfolioAnalysisResponseDto(pending.data) };
      }

      const path = `/zerodha/portfolio-analysis${query}`;
      try {
        const pending = (async () => {
          const response = await request(`${backendUrl()}${path}`, {
            cache: 'no-store', signal: AbortSignal.timeout(25000), headers: traceHeaders(requestContext, path),
          });
          const data = await response.json().catch(() => ({}));
          logger.info?.('[athena-proxy] GET /api/zerodha/portfolio-analysis ->', response.status, `${now() - start}ms`, requestContext?.headers?.get?.('x-request-id') || '-');
          if (response.ok) cache.set(key, { at: now(), data });
          return { status: response.status, data };
        })();
        inflight.set(key, pending);
        const result = await pending;
        if (result.status < 200 || result.status >= 300) return fallback(key);
        return { status: 200, body: portfolioAnalysisResponseDto(result.data) };
      } catch (error) {
        logger.warn?.('[athena-proxy] GET /api/zerodha/portfolio-analysis -> failed', `${now() - start}ms`, requestContext?.headers?.get?.('x-request-id') || '-', error?.message || error);
        return fallback(key);
      } finally {
        inflight.delete(key);
      }
    },
  };
}

export const portfolioAnalysisService = createPortfolioAnalysisService();
