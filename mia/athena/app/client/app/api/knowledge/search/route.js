import { NextResponse } from 'next/server';

const AI = () => `http://127.0.0.1:${process.env.AI_PORT || '8000'}`;

const CACHE_TTL_MS = 15000;
const SEARCH_TIMEOUT_MS = 3500;
const cache = new Map();

function cacheKey(query) {
  return query || '__default__';
}

function getFreshCache(key) {
  const entry = cache.get(key);
  if (!entry) return null;
  if (Date.now() - entry.at > CACHE_TTL_MS) return null;
  return entry.payload;
}

function setCache(key, payload) {
  cache.set(key, { at: Date.now(), payload });
}

function normalizePayload(data) {
  const base = data && typeof data === 'object' ? data : {};
  const items = Array.isArray(base.items)
    ? base.items
    : Array.isArray(base.results)
    ? base.results
    : [];
  return {
    ...base,
    items,
    results: Array.isArray(base.results) ? base.results : items,
    count: Number.isFinite(Number(base.count)) ? Number(base.count) : items.length,
  };
}

function traceHeaders(request) {
  const h = new Headers();
  const rid = request.headers.get('x-request-id');
  const cid = request.headers.get('x-correlation-id');
  const page = request.headers.get('x-client-page');
  const action = request.headers.get('x-client-action');
  if (rid) h.set('x-request-id', rid);
  if (cid) h.set('x-correlation-id', cid);
  if (page) h.set('x-client-page', page);
  if (action) h.set('x-client-action', action);
  return h;
}

async function fetchKnowledgeSearch(pathWithQuery, headers) {
  const res = await fetch(`${AI()}${pathWithQuery}`, {
    cache: 'no-store',
    signal: AbortSignal.timeout(SEARCH_TIMEOUT_MS),
    headers,
  });
  if (!res.ok) {
    return null;
  }
  return normalizePayload(await res.json());
}

export async function GET(request) {
  const url = new URL(request.url);
  const query = url.search || '';
  const key = cacheKey(query);
  const cached = getFreshCache(key);
  if (cached) {
    return NextResponse.json(cached, { status: 200 });
  }
  const started = Date.now();
  const headers = traceHeaders(request);
  try {
    let data = await fetchKnowledgeSearch(`/knowledge/search${query}`, headers);
    if (!data) {
      console.info('[athena-proxy] GET /api/knowledge/search -> upstream non-200', `${Date.now() - started}ms`, request.headers.get('x-request-id') || '-');
      return NextResponse.json(cached || { count: 0, items: [], results: [], offline: true }, { status: 200 });
    }

    const symbol = (url.searchParams.get('symbol') || '').trim();
    if (symbol && Array.isArray(data.items) && data.items.length === 0) {
      const retryParams = new URLSearchParams(url.searchParams);
      retryParams.delete('symbol');
      const retryQuery = retryParams.toString();
      const retried = await fetchKnowledgeSearch(`/knowledge/search${retryQuery ? `?${retryQuery}` : ''}`, headers);
      if (retried && Array.isArray(retried.items) && retried.items.length > 0) {
        data = {
          ...retried,
          fallback: {
            ...(retried.fallback && typeof retried.fallback === 'object' ? retried.fallback : {}),
            removedSymbolFilter: true,
            originalSymbol: symbol,
          },
        };
      }
    }

    console.info('[athena-proxy] GET /api/knowledge/search ->', 200, `${Date.now() - started}ms`, request.headers.get('x-request-id') || '-');
    setCache(key, data);
    return NextResponse.json(data, { status: 200 });
  } catch {
    console.warn('[athena-proxy] GET /api/knowledge/search -> fallback', `${Date.now() - started}ms`, request.headers.get('x-request-id') || '-');
    return NextResponse.json(cached || { count: 0, items: [], results: [], offline: true }, { status: 200 });
  }
}
