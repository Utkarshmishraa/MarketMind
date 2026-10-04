import { NextResponse } from 'next/server';

const CACHE_TTL_MS = 15000;
let cachedPayload = null;
let cachedAt = 0;

function fallbackPayload() {
  return {
    scanner: { universeSymbols: 0, totalAlerts: 0, lastScanAt: null },
    db: { records: 0, sizeBytes: 0, storageMaxGb: 0, path: 'backend offline' },
    offline: true,
  };
}

function getFreshCache() {
  if (!cachedPayload) return null;
  if (Date.now() - cachedAt > CACHE_TTL_MS) return null;
  return cachedPayload;
}

function aiServiceUrl(pathAndQuery) {
  const port = process.env.AI_PORT || '8000';
  return `http://127.0.0.1:${port}${pathAndQuery}`;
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
    const response = await fetch(aiServiceUrl('/ai/metrics'), {
      cache: 'no-store',
      signal: AbortSignal.timeout(8000),
      headers,
    });
    console.info('[athena-proxy] GET /api/ai/metrics ->', response.status, `${Date.now() - started}ms`, request.headers.get('x-request-id') || '-');
    if (!response.ok) {
      return NextResponse.json(cachedPayload || fallbackPayload(), { status: 200 });
    }
    const data = await response.json();
    cachedPayload = data;
    cachedAt = Date.now();
    return NextResponse.json(data, { status: 200 });
  } catch {
    console.warn('[athena-proxy] GET /api/ai/metrics -> fallback', `${Date.now() - started}ms`, request.headers.get('x-request-id') || '-');
    return NextResponse.json(cachedPayload || fallbackPayload(), { status: 200 });
  }
}
