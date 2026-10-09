import { NextResponse } from 'next/server';
const AI = () => `http://127.0.0.1:${process.env.AI_PORT || '8000'}`;
export async function GET() {
  try {
    const res = await fetch(`${AI()}/finance/accounts`, { cache: 'no-store', signal: AbortSignal.timeout(10000) });
    const data = await res.json();
    return NextResponse.json(data, { status: res.status });
  } catch {
    return NextResponse.json({ accounts: [], offline: true }, { status: 200 });
  }
}
export async function POST(request) {
  try {
    const body = await request.json();
    const res = await fetch(`${AI()}/finance/accounts`, withLocalApiToken({ method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body), cache: 'no-store', signal: AbortSignal.timeout(10000) }));
    const data = await res.json();
    return NextResponse.json(data, { status: res.status });
  } catch {
    return NextResponse.json({ message: 'AI service offline' }, { status: 503 });
  }
}
import { withLocalApiToken } from '@/lib/server-api-token.js';
