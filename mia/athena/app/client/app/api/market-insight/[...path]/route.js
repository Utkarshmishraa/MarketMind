import { NextResponse } from 'next/server';
import { insightRelayPath } from '@/components/market-insight/lib/relay-paths';

// T-387: same-origin, read-only relay from the native Market Insight page to MIA's EXISTING Insight data service
// (:8004). Same pattern as /api/data-sources (T-192): the browser never addresses :8004 or a broker, and this handler
// adds no endpoint to the service. Only GET, and only the read paths the original Insight UI used
// (lib/relay-paths.js allow-list); the paper-bot toggle / square-off POSTs are never relayed. No credentials are read
// or forwarded: the request carries no cookies or headers from the browser.

function insightDataUrl(env = process.env) {
  const base = env.INSIGHT_DATA_INTERNAL_URL || `http://127.0.0.1:${env.INSIGHT_DATA_PORT || '8004'}`;
  return String(base).replace(/\/$/, '');
}

export async function GET(request, { params }) {
  const segments = Array.isArray(params?.path) ? params.path : [];
  const query = new URL(request.url).search;
  const target = insightRelayPath(segments, query);
  if (!target) {
    return NextResponse.json({ detail: 'Not an Insight read path', status: 'INVALID' }, { status: 404 });
  }
  let response;
  try {
    response = await fetch(`${insightDataUrl()}${target}`, {
      cache: 'no-store', signal: AbortSignal.timeout(20000), headers: { accept: 'application/json' },
    });
  } catch {
    return NextResponse.json({ detail: 'MIA Insight data service (:8004) unavailable', status: 'UNAVAILABLE', provider: 'KITE' },
      { status: 502, headers: { 'Cache-Control': 'no-store' } });
  }
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    // Keep only the non-secret error fields the service sends (detail, status, provider).
    const detail = body && typeof body.detail === 'string' ? body.detail : `Insight data service returned HTTP ${response.status}`;
    return NextResponse.json({ detail, status: body?.status, provider: body?.provider },
      { status: response.status, headers: { 'Cache-Control': 'no-store' } });
  }
  if (!body || typeof body !== 'object') {
    return NextResponse.json({ detail: 'Insight data service returned non-JSON' }, { status: 502 });
  }
  return NextResponse.json(body, { status: 200, headers: { 'Cache-Control': 'no-store' } });
}
