import { serverBackend } from '@/lib/server-backends.js';
import { NextResponse } from 'next/server';
const AI = () => serverBackend('athena');

const CACHE_TTL_MS = 20000;
let cachedPayload = null;
let cachedAt = 0;

function fallbackPayload() {
  return {
    symbols: [],
    totalSymbols: 0,
    instruments: { NSE: 0, BSE: 0, NSEfresh: false, BSEfresh: false },
    generatedAt: null,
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

  const started = Date.now();
  const headers = traceHeaders(request);
  try {
    const res = await fetch(`${AI()}/zerodha/offline-data/status`, {
      cache: 'no-store',
      signal: AbortSignal.timeout(8000),
      headers,
    });
    console.info('[athena-proxy] GET /api/zerodha/offline-data/status ->', res.status, `${Date.now() - started}ms`, request.headers.get('x-request-id') || '-');
    if (!res.ok) {
      return NextResponse.json(cachedPayload || fallbackPayload(), { status: 200 });
    }
    const data = await res.json();
    cachedPayload = data;
    cachedAt = Date.now();
    return NextResponse.json(data, { status: 200 });
  } catch {
    console.warn('[athena-proxy] GET /api/zerodha/offline-data/status -> fallback', `${Date.now() - started}ms`, request.headers.get('x-request-id') || '-');
    return NextResponse.json(cachedPayload || fallbackPayload(), { status: 200 });
  }
}
