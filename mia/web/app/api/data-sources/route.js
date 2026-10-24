import { serverBackend } from '@/lib/front-door.cjs';
import { NextResponse } from 'next/server';
import { backendUnavailable } from '@/lib/server/backend-unavailable.cjs';

// T-192: same-origin read of MIA's Insight data service (:8004) data-source list (the status bar's data source).
// Only GET `/api/sources` is exposed here; the browser never addresses :8004 or a broker. T-1575: the POST (switch a
// source) had no caller since T-1198 retired the selector and is removed; T-1166 retires the rest.

function insightDataUrl(env = process.env) {
  return serverBackend('insightData', env);
}

async function relay(init) {
  let response;
  try {
    response = await fetch(`${insightDataUrl()}/api/sources`, {
      cache: 'no-store', signal: AbortSignal.timeout(15000), ...init,
    });
  } catch {
    return backendUnavailable('insightData');   // T-1627: 503 + Retry-After
  }
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    // Keep only the non-secret error fields the service sends (detail, status, provider).
    const detail = body && typeof body.detail === 'string' ? body.detail : `Insight data service returned HTTP ${response.status}`;
    return NextResponse.json({ detail, status: body?.status, provider: body?.provider }, { status: response.status });
  }
  if (!body || typeof body !== 'object') {
    return NextResponse.json({ detail: 'Insight data service returned non-JSON' }, { status: 502 });
  }
  return NextResponse.json(body, { status: 200 });
}

export async function GET() {
  return relay({ method: 'GET' });
}
