import { NextResponse } from 'next/server';
const AI = () => `http://127.0.0.1:${process.env.AI_PORT || '8000'}`;

export async function POST() {
  try {
    const res = await fetch(`${AI()}/zerodha/live-prices/refresh-snapshot`, withLocalApiToken({
      method: 'POST',
      cache: 'no-store',
      signal: AbortSignal.timeout(25000),
    }));
    const data = await res.json().catch(() => ({}));
    return NextResponse.json(data, { status: res.ok ? 200 : res.status });
  } catch (e) {
    return NextResponse.json({ updated: 0, errors: [String(e)] }, { status: 503 });
  }
}
import { withLocalApiToken } from '@/lib/server-api-token.js';
