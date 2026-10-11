import { serverBackend } from '@/lib/server-backends.js';
import { NextResponse } from 'next/server';
const AI = () => serverBackend('athena');

const CACHE_TTL_MS = 8000;
const inflight = new Map();
const cache = new Map();

// T-256 / FT-14: a failed read is reported as a failure with the Athena API's own reason ("No broker account
// configured", "Kite token expired" ...), never as an empty 200 list. An empty list would read as "you have no holdings".
function failure(status, detail) {
  const resp = NextResponse.json({ detail: typeof detail === 'string' && detail ? detail : 'Holdings unavailable' }, { status: status >= 400 ? status : 502 });
  resp.headers.set('X-Holdings-Source', 'unavailable');
  return resp;
}

function traceHeaders(request, path) {
  const h = new Headers();
  const rid = request.headers.get('x-request-id');
  const cid = request.headers.get('x-correlation-id');
  const page = request.headers.get('x-client-page') || (() => {
    try {
      const ref = request.headers.get('referer');
      return ref ? new URL(ref).pathname : '-';
    } catch {
      return '-';
    }
  })();
  const action = request.headers.get('x-client-action') || `GET /api${path}`;
  if (rid) h.set('x-request-id', rid);
  if (cid) h.set('x-correlation-id', cid);
  if (page) h.set('x-client-page', page);
  if (action) h.set('x-client-action', action);
  return h;
}

function getCached(key) {
  const entry = cache.get(key);
  if (!entry) return null;
  if (Date.now() - entry.at > CACHE_TTL_MS) return null;
  return entry;
}

export async function GET(request) {
  const start = Date.now();
  const { searchParams } = new URL(request.url);
  const portfolio = searchParams.get('portfolio') || 'utkarsh';
  const key = portfolio;
  const cached = getCached(key);
  if (cached) {
    const resp = NextResponse.json(cached.data, { status: 200 });
    if (cached.src) resp.headers.set('X-Holdings-Source', cached.src);
    if (cached.syncedAt) resp.headers.set('X-Holdings-Synced-At', cached.syncedAt);
    return resp;
  }

  if (inflight.has(key)) {
    const pending = await inflight.get(key);
    const resp = NextResponse.json(pending.data, { status: pending.status });
    if (pending.src) resp.headers.set('X-Holdings-Source', pending.src);
    if (pending.syncedAt) resp.headers.set('X-Holdings-Synced-At', pending.syncedAt);
    return resp;
  }

  try {
    const path = `/zerodha/holdings?portfolio=${encodeURIComponent(portfolio)}`;
    const pending = (async () => {
      const res = await fetch(`${AI()}${path}`, {
        cache: 'no-store',
        signal: AbortSignal.timeout(12000),
        headers: traceHeaders(request, path),
      });
      const data = await res.json().catch(() => ({}));
      const src = res.headers.get('X-Holdings-Source') || '';
      const syncedAt = res.headers.get('X-Holdings-Synced-At') || '';
      console.info('[athena-proxy] GET /api/zerodha/holdings ->', res.status, `${Date.now() - start}ms`, request.headers.get('x-request-id') || '-');
      if (res.ok) {
        cache.set(key, { at: Date.now(), data, src, syncedAt });
      }
      return { status: res.status, data, src, syncedAt };
    })();
    inflight.set(key, pending);
    const result = await pending;
    if (result.status < 200 || result.status >= 300) {
      const stale = cache.get(key);
      if (stale) {
        const resp = NextResponse.json(stale.data, { status: 200 });
        if (stale.src) resp.headers.set('X-Holdings-Source', stale.src);
        if (stale.syncedAt) resp.headers.set('X-Holdings-Synced-At', stale.syncedAt);
        return resp;
      }
      return failure(result.status, result.data?.detail);
    }
    const resp = NextResponse.json(result.data, { status: 200 });
    // Forward data-source metadata headers to the browser client
    if (result.src) resp.headers.set('X-Holdings-Source', result.src);
    if (result.syncedAt) resp.headers.set('X-Holdings-Synced-At', result.syncedAt);
    return resp;
  } catch (e) {
    console.warn('[athena-proxy] GET /api/zerodha/holdings -> failed', `${Date.now() - start}ms`, request.headers.get('x-request-id') || '-', e?.message || e);
    const stale = cache.get(key);
    if (stale) {
      const resp = NextResponse.json(stale.data, { status: 200 });
      if (stale.src) resp.headers.set('X-Holdings-Source', stale.src);
      if (stale.syncedAt) resp.headers.set('X-Holdings-Synced-At', stale.syncedAt);
      return resp;
    }
    return failure(503, 'Athena API unreachable from the web app');
  } finally {
    inflight.delete(key);
  }
}
