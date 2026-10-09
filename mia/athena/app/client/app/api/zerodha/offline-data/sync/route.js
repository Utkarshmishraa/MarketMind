import { NextResponse } from 'next/server';
const AI = () => `http://127.0.0.1:${process.env.AI_PORT || '8000'}`;

export async function POST(request) {
  let symbols = null;
  try {
    const body = await request.json();
    symbols = body?.symbols ?? null;
  } catch {
    /* no body — full auto-discovery sync */
  }
  try {
    const res = await fetch(`${AI()}/zerodha/offline-data/sync`, withLocalApiToken({
      method: 'POST',
      cache: 'no-store',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ symbols }),
      signal: AbortSignal.timeout(180000),
    }));
    const data = await res.json();
    return NextResponse.json(data, { status: res.status });
  } catch {
    return NextResponse.json({ error: 'AI service offline' }, { status: 503 });
  }
}
import { withLocalApiToken } from '@/lib/server-api-token.js';
