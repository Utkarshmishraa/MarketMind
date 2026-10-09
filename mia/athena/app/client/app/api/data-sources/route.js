import { NextResponse } from 'next/server';
import { withLocalApiToken } from '@/lib/server-api-token.js';

// T-192: same-origin relay to MIA's Insight data service (:8004) data-source selector (T-150 phase 1).
// Only `/api/sources` is exposed here; the browser never addresses :8004 or a broker. POSTs are already refused
// for cross-site browsers by middleware.js (T-214). The selection is persisted by the service, not the browser.
const DATA_TYPE = /^[a-z_]{1,40}$/;
const PROVIDER = /^[A-Z_]{1,40}$/;

function insightDataUrl(env = process.env) {
  const base = env.INSIGHT_DATA_INTERNAL_URL || `http://127.0.0.1:${env.INSIGHT_DATA_PORT || '8004'}`;
  return String(base).replace(/\/$/, '');
}

async function relay(init) {
  let response;
  try {
    response = await fetch(`${insightDataUrl()}/api/sources`, {
      cache: 'no-store', signal: AbortSignal.timeout(15000), ...init,
    });
  } catch {
    return NextResponse.json({ detail: 'MIA Insight data service (:8004) unavailable' }, { status: 502 });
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

export async function POST(request) {
  const body = await request.json().catch(() => null);
  const dataType = body?.data_type, provider = body?.provider;
  if (typeof dataType !== 'string' || !DATA_TYPE.test(dataType) || typeof provider !== 'string' || !PROVIDER.test(provider)) {
    return NextResponse.json({ detail: 'Body must be {data_type, provider}' }, { status: 400 });
  }
  return relay(withLocalApiToken({
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ data_type: dataType, provider }),
  }));
}
