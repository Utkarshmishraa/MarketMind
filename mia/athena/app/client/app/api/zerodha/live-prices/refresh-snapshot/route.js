import { serverBackend } from '@/lib/server-backends.js';
import { NextResponse } from 'next/server';
const AI = () => serverBackend('athena');

export async function POST() {
  try {
    const res = await fetch(`${AI()}/zerodha/live-prices/refresh-snapshot`, {
      method: 'POST',
      cache: 'no-store',
      signal: AbortSignal.timeout(25000),
    });
    const data = await res.json().catch(() => ({}));
    return NextResponse.json(data, { status: res.ok ? 200 : res.status });
  } catch (e) {
    return NextResponse.json({ updated: 0, errors: [String(e)] }, { status: 503 });
  }
}
