import { serverBackend } from '@/lib/server-backends.js';
import { NextResponse } from 'next/server';
import { LAN_REFUSAL, lanRouteRefusal } from '../../../../../lib/web-access.mjs';

const AI_BASE = serverBackend('athena');

// Credentials are accepted only on this PC and sent directly to Athena. Never echo either value.
export async function POST(request) {
  const lan = lanRouteRefusal(request, LAN_REFUSAL.KITE);
  if (lan) return lan;

  try {
    const body = await request.json();
    const res = await fetch(`${AI_BASE}/broker/kite/credentials`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ api_key: body?.api_key, api_secret: body?.api_secret }),
      cache: 'no-store',
      signal: AbortSignal.timeout(10000),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      return NextResponse.json({ detail: 'Kite credentials could not be saved. Check both values and try again.' }, { status: res.status });
    }

    // Allow only non-sensitive save confirmation fields through to the browser.
    return NextResponse.json({
      saved: data?.saved === true,
      hasApiKey: data?.hasApiKey === true,
      apiKeyHint: typeof data?.apiKeyHint === 'string' ? data.apiKeyHint : '',
    }, { status: res.status, headers: { 'Cache-Control': 'no-store' } });
  } catch {
    return NextResponse.json({ detail: 'Kite credentials could not be saved because Athena is unavailable.' }, { status: 503 });
  }
}
