import { NextResponse } from 'next/server';
const AI = () => `http://127.0.0.1:${process.env.AI_PORT || '8000'}`;

export async function POST(req) {
  try {
    const body = await req.json();
    const res = await fetch(`${AI()}/zerodha/portfolio/insights`, withLocalApiToken({
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify(body),
      cache: 'no-store',
      signal: AbortSignal.timeout(45000),
    }));
    const data = await res.json().catch(() => ({ error: 'Invalid response' }));
    return NextResponse.json(data, { status: res.ok ? 200 : res.status });
  } catch (e) {
    return NextResponse.json({ error: e.message || 'Insights unavailable' }, { status: 503 });
  }
}
import { withLocalApiToken } from '@/lib/server-api-token.js';
