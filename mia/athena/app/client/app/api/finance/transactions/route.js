import { serverBackend } from '@/lib/server-backends.js';
import { NextResponse } from 'next/server';
const AI = () => serverBackend('athena');
export async function GET(request) {
  try {
    const url = new URL(request.url);
    const accountId = url.searchParams.get('account_id');
    const suffix = accountId ? `?account_id=${encodeURIComponent(accountId)}` : '';
    const res = await fetch(`${AI()}/finance/transactions${suffix}`, { cache: 'no-store', signal: AbortSignal.timeout(10000) });
    const data = await res.json();
    return NextResponse.json(data, { status: res.status });
  } catch {
    return NextResponse.json({ transactions: [], offline: true }, { status: 200 });
  }
}
export async function POST(request) {
  try {
    const body = await request.json();
    const res = await fetch(`${AI()}/finance/transactions`, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body), cache: 'no-store', signal: AbortSignal.timeout(10000) });
    const data = await res.json();
    return NextResponse.json(data, { status: res.status });
  } catch {
    return NextResponse.json({ message: 'AI service offline' }, { status: 503 });
  }
}
