import { serverBackend } from '@/lib/server-backends.js';
import { holdingsFailureDto, holdingsResponseDto } from './holdings-dto.js';

const CACHE_TTL_MS = 8000;

export function createHoldingsService({
  backendUrl = () => serverBackend('athena'),
  request = (...args) => fetch(...args),
  timeout = seconds => AbortSignal.timeout(seconds),
  now = () => Date.now(),
  logger = console,
} = {}) {
  const inflight = new Map();
  const cache = new Map();

  function cached(key) {
    const entry = cache.get(key);
    return entry && now() - entry.at <= CACHE_TTL_MS ? entry : null;
  }

  function success(entry) {
    return { status: 200, body: holdingsResponseDto(entry.data), source: entry.src, syncedAt: entry.syncedAt };
  }

  function staleOrFailure(key, status, detail, fallback) {
    const stale = cache.get(key);
    return stale ? success(stale) : {
      status: status >= 400 ? status : 502,
      body: holdingsFailureDto(detail, fallback),
      source: 'unavailable',
      syncedAt: '',
    };
  }

  async function requestHoldings(portfolio, path, headers, requestId, startedAt) {
    const response = await request(`${backendUrl()}${path}`, {
      cache: 'no-store',
      signal: timeout(12000),
      headers,
    });
    let data;
    try {
      data = await response.json();
    } catch {
      const error = new Error('Invalid holdings JSON');
      error.name = 'MalformedHoldingsResponseError';
      throw error;
    }
    const src = response.headers.get('X-Holdings-Source') || '';
    const syncedAt = response.headers.get('X-Holdings-Synced-At') || '';
    logger.info('[athena-proxy] GET /api/zerodha/holdings ->', response.status, `${now() - startedAt}ms`, requestId);
    if (response.ok) {
      // Validate and project before caching, so malformed provider data never looks like an empty portfolio.
      const projected = holdingsResponseDto(data);
      const entry = { at: now(), data: projected, src, syncedAt };
      cache.set(portfolio, entry);
      return { status: response.status, data: projected, src, syncedAt };
    }
    return { status: response.status, data, src, syncedAt };
  }

  async function get({ portfolio, path, headers, requestId = '-' }) {
    const key = portfolio;
    const hit = cached(key);
    if (hit) return success(hit);

    const active = inflight.get(key);
    if (active) {
      const pending = await active;
      if (pending.status < 200 || pending.status >= 300) return staleOrFailure(key, pending.status, pending.data?.detail);
      return success({ data: pending.data, src: pending.src, syncedAt: pending.syncedAt });
    }

    const startedAt = now();
    const pending = requestHoldings(portfolio, path, headers, requestId, startedAt);
    inflight.set(key, pending);
    try {
      const result = await pending;
      if (result.status < 200 || result.status >= 300) return staleOrFailure(key, result.status, result.data?.detail);
      return success({ data: result.data, src: result.src, syncedAt: result.syncedAt });
    } catch (error) {
      const malformed = (error instanceof TypeError && error.message === 'Invalid holdings response')
        || error?.name === 'MalformedHoldingsResponseError';
      const fallback = malformed ? 'MarketMind server returned invalid holdings data' : 'MarketMind server unreachable from the web app';
      logger.warn('[athena-proxy] GET /api/zerodha/holdings -> failed', `${now() - startedAt}ms`, requestId, malformed ? 'Invalid holdings response' : 'Upstream unavailable');
      return staleOrFailure(key, malformed ? 502 : 503, fallback, fallback);
    } finally {
      inflight.delete(key);
    }
  }

  return { get };
}

export const holdingsService = createHoldingsService();
