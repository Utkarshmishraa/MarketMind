import { NextResponse } from 'next/server';

const AI = () => `http://127.0.0.1:${process.env.AI_PORT || '8000'}`;

const CACHE_TTL_MS = 15000;
const COLD_TIMEOUT_MS = 6000;
const WARM_TIMEOUT_MS = 1500;
let cachedPayload = null;
let cachedAt = 0;

function fallbackPayload() {
  return {
    documents: {
      count: 0,
      chunks: 0,
      queryCacheEntries: 0,
      latestIndexedAt: null,
      sourceTypes: [],
    },
    retrieval: {
      ftsEnabled: false,
      chunkSize: null,
      chunkOverlap: null,
      cacheTtlSeconds: null,
    },
    offline: true,
  };
}

function getFreshCache() {
  if (!cachedPayload) return null;
  if (Date.now() - cachedAt > CACHE_TTL_MS) return null;
  return cachedPayload;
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

export async function GET(request) {
  const cached = getFreshCache();
  if (cached) {
    return NextResponse.json(cached, { status: 200 });
  }

  const timeoutMs = cachedPayload ? WARM_TIMEOUT_MS : COLD_TIMEOUT_MS;
  const started = Date.now();
  const headers = traceHeaders(request);

  try {
    const res = await fetch(`${AI()}/knowledge/metrics`, {
      cache: 'no-store',
      signal: AbortSignal.timeout(timeoutMs),
      headers,
    });
    console.info('[athena-proxy] GET /api/knowledge/metrics ->', res.status, `${Date.now() - started}ms`, request.headers.get('x-request-id') || '-');
    if (!res.ok) {
      return NextResponse.json(cachedPayload || fallbackPayload(), { status: 200 });
    }
    const data = await res.json();
    cachedPayload = data;
    cachedAt = Date.now();
    return NextResponse.json(data, { status: 200 });
  } catch {
    console.warn('[athena-proxy] GET /api/knowledge/metrics -> fallback', `${Date.now() - started}ms`, request.headers.get('x-request-id') || '-');
    return NextResponse.json(cachedPayload || fallbackPayload(), { status: 200 });
  }
}
