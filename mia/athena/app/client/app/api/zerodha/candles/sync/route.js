import { NextResponse } from 'next/server';
const AI = () => `http://127.0.0.1:${process.env.AI_PORT || '8000'}`;

export async function POST() {
  try {
    const res = await fetch(`${AI()}/zerodha/candles/sync`, withLocalApiToken({
      method: 'POST',
      cache: 'no-store',
      signal: AbortSignal.timeout(60000),
    }));
    const data = await res.json();
    return NextResponse.json(data, { status: res.status });
  } catch {
    return NextResponse.json({ error: 'AI service offline' }, { status: 503 });
  }
}
import { withLocalApiToken } from '@/lib/server-api-token.js';
