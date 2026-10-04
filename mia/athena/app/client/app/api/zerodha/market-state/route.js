import { NextResponse } from 'next/server';
const AI = () => `http://127.0.0.1:${process.env.AI_PORT || '8000'}`;

export async function GET() {
  try {
    const res = await fetch(`${AI()}/zerodha/market-state`, {
      cache: 'no-store',
      signal: AbortSignal.timeout(10000),
    });
    const data = await res.json();
    return NextResponse.json(data, { status: res.status });
  } catch {
    return NextResponse.json({ error: 'AI service offline' }, { status: 503 });
  }
}
