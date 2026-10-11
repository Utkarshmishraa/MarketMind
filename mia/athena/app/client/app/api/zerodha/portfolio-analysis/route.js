import { serverBackend } from '@/lib/server-backends.js';
import { NextResponse } from 'next/server';
const AI = () => serverBackend('athena');

const CACHE_TTL_MS = 8000;
const inflight = new Map();
const cache = new Map();

function fallbackAnalysisPayload() {
  return {
    concentrationRisk: 'unknown',
    sectorExposure: [],
    pnlCommentary: 'Live portfolio analysis is temporarily unavailable. Showing fallback state.',
    insights: [],
    holdingInsights: [],
    mutualFunds: [],
    mutualFundInsights: [],
    activeBroker: '',
    activeAccount: '',
    generatedAt: new Date().toISOString(),
  };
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
  const q = new URL(request.url).search;
  const key = q || '__default__';
  const cached = getCached(key);
  if (cached) return NextResponse.json(cached.data, { status: 200 });

  if (inflight.has(key)) {
    const pending = await inflight.get(key);
    return NextResponse.json(pending.data, { status: pending.status });
  }

  try {
    const path = `/zerodha/portfolio-analysis${q}`;
    const pending = (async () => {
      const res = await fetch(`${AI()}${path}`, {
        cache: 'no-store',
        signal: AbortSignal.timeout(25000),
        headers: traceHeaders(request, path),
      });
      const data = await res.json().catch(() => ({}));
      console.info('[athena-proxy] GET /api/zerodha/portfolio-analysis ->', res.status, `${Date.now() - start}ms`, request.headers.get('x-request-id') || '-');
      if (res.ok) cache.set(key, { at: Date.now(), data });
      return { status: res.status, data };
    })();
    inflight.set(key, pending);
    const result = await pending;
    if (result.status < 200 || result.status >= 300) {
      const stale = cache.get(key);
      if (stale) return NextResponse.json(stale.data, { status: 200 });
      return NextResponse.json(fallbackAnalysisPayload(), { status: 200 });
    }
    return NextResponse.json(result.data, { status: 200 });
  } catch (e) {
    console.warn('[athena-proxy] GET /api/zerodha/portfolio-analysis -> failed', `${Date.now() - start}ms`, request.headers.get('x-request-id') || '-', e?.message || e);
    const stale = cache.get(key);
    if (stale) return NextResponse.json(stale.data, { status: 200 });
    return NextResponse.json(fallbackAnalysisPayload(), { status: 200 });
  } finally {
    inflight.delete(key);
  }
}
