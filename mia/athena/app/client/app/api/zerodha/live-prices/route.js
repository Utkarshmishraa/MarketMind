import { serverBackend } from '@/lib/server-backends.js';
import { NextResponse } from 'next/server';
const AI = () => serverBackend('athena');

export async function GET(request) {
  try {
    const { searchParams } = new URL(request.url);
    const symbols = searchParams.get('symbols');
    const qs = symbols ? `?symbols=${encodeURIComponent(symbols)}` : '';
    const res = await fetch(`${AI()}/zerodha/live-prices${qs}`, {
      cache: 'no-store',
      signal: AbortSignal.timeout(20000),
    });
    const data = await res.json().catch(() => ({}));
    return NextResponse.json(data, { status: res.ok ? 200 : res.status });
  } catch (e) {
    return NextResponse.json({ source: 'none', prices: [], errors: [String(e)] }, { status: 503 });
  }
}
