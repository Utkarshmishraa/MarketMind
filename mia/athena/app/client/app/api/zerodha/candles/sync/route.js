import { serverBackend } from '@/lib/server-backends.js';
import { NextResponse } from 'next/server';
const AI = () => serverBackend('athena');

export async function POST() {
  try {
    const res = await fetch(`${AI()}/zerodha/candles/sync`, {
      method: 'POST',
      cache: 'no-store',
      signal: AbortSignal.timeout(60000),
    });
    const data = await res.json();
    return NextResponse.json(data, { status: res.status });
  } catch {
    return NextResponse.json({ error: 'AI service offline' }, { status: 503 });
  }
}
