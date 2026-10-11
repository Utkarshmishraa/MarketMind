import { serverBackend } from '@/lib/server-backends.js';
import { NextResponse } from 'next/server';
import { LAN_REFUSAL, lanRouteRefusal } from '../../../../../lib/web-access.mjs';

const AI_BASE = serverBackend('athena');

export async function POST(req) {
  const lan = lanRouteRefusal(req, LAN_REFUSAL.KITE);   // T-397: desk PC only, HTTP and HTTPS alike
  if (lan) return lan;
  try {
    const body = await req.json();
    const res = await fetch(`${AI_BASE}/broker/kite/connect`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    const data = await res.json();
    return NextResponse.json(data, { status: res.status });
  } catch {
    return NextResponse.json({ error: 'Token exchange failed' }, { status: 503 });
  }
}
