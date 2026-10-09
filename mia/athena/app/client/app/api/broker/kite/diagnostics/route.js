import { NextResponse } from 'next/server';
import { LAN_REFUSAL, lanRouteRefusal } from '../../../../../lib/web-access.mjs';

const AI_BASE = process.env.AI_SERVICE_URL || 'http://127.0.0.1:8000';   // T-477: loopback, never a name lookup

export async function GET(request) {
  const lan = lanRouteRefusal(request, LAN_REFUSAL.KITE);   // T-397: desk PC only, HTTP and HTTPS alike
  if (lan) return lan;
  try {
    const res = await fetch(`${AI_BASE}/broker/kite/diagnostics`, { cache: 'no-store' });
    const data = await res.json();
    return NextResponse.json(data, { status: res.status });
  } catch {
    return NextResponse.json({ connected: false, checks: [], message: 'Diagnostics unavailable' }, { status: 503 });
  }
}

