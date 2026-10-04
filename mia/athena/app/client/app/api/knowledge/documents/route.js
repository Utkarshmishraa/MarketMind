import { NextResponse } from 'next/server';

const AI = () => `http://127.0.0.1:${process.env.AI_PORT || '8000'}`;

const CACHE_TTL_MS = 15000;
const COLD_TIMEOUT_MS = 6000;
const WARM_TIMEOUT_MS = 1500;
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
  const query = new URL(request.url).search || '';
  const key = cacheKey(query);
  const cached = getFreshCache(key);
  if (cached) {
    return NextResponse.json(cached, { status: 200 });
  }
  const timeoutMs = cache.has(key) ? WARM_TIMEOUT_MS : COLD_TIMEOUT_MS;
  const started = Date.now();
  const headers = traceHeaders(request);
  try {
    const res = await fetch(`${AI()}/knowledge/documents${query}`, {
      cache: 'no-store',
      signal: AbortSignal.timeout(timeoutMs),
      headers,
    });
    console.info('[athena-proxy] GET /api/knowledge/documents ->', res.status, `${Date.now() - started}ms`, request.headers.get('x-request-id') || '-');
    if (!res.ok) {
      return NextResponse.json(cached || { items: [], count: 0, offline: true }, { status: 200 });
    }
    const data = await res.json();
    setCache(key, data);
    return NextResponse.json(data, { status: 200 });
  } catch {
    console.warn('[athena-proxy] GET /api/knowledge/documents -> fallback', `${Date.now() - started}ms`, request.headers.get('x-request-id') || '-');
    return NextResponse.json(cached || { items: [], count: 0, offline: true }, { status: 200 });
  }
}
