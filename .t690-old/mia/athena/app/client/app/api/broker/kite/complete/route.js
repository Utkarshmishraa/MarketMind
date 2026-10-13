import { serverBackend } from '@/lib/server-backends.js';
import { NextResponse } from 'next/server';
import { LAN_REFUSAL, lanRouteRefusal } from '../../../../../lib/web-access.mjs';

const AI = () => serverBackend('athena');

export async function POST(request) {
  const lan = lanRouteRefusal(request, LAN_REFUSAL.KITE);   // T-397: desk PC only, HTTP and HTTPS alike
  if (lan) return lan;
  try {
    const body = await request.json();
    const res = await fetch(`${AI()}/broker/kite/complete`, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify(body || {}),
      cache: 'no-store',
      signal: AbortSignal.timeout(20000),
    });
    const data = await res.json().catch(() => ({}));
    return NextResponse.json(data, { status: res.ok ? 200 : res.status });
  } catch (e) {
    return NextResponse.json({ detail: String(e) }, { status: 500 });
  }
}

