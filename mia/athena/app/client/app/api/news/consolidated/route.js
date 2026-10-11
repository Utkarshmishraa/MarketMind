import { serverBackend } from '@/lib/server-backends.js';
import { NextResponse } from 'next/server';
const AI = () => serverBackend('athena');
export async function GET(request) {
  try {
    const q = new URL(request.url).search;
    const res = await fetch(`${AI()}/news/consolidated${q}`, { cache: 'no-store', signal: AbortSignal.timeout(15000) });
    const data = await res.json();
    return NextResponse.json(data, { status: res.status });
  } catch {
    return NextResponse.json([], { status: 200 });
  }
}
