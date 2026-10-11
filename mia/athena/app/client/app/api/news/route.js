import { serverBackend } from '@/lib/server-backends.js';
import { NextResponse } from 'next/server';
const AI = () => serverBackend('athena');
let lastPayload = null;
export async function GET(request) {
  try {
    const q = new URL(request.url).search;
    const res = await fetch(`${AI()}/news${q}`, { cache: 'no-store', signal: AbortSignal.timeout(20000) });
    const data = await res.json();
    if (data && typeof data === 'object') {
      lastPayload = data;
    }
    return NextResponse.json(data, { status: res.status });
  } catch (error) {
    if (lastPayload) {
      return NextResponse.json({ ...lastPayload, stale: true }, { status: 200 });
    }
    return NextResponse.json(
      {
        message: 'News service could not be reached.',
        detail: error instanceof Error ? error.message : 'unknown error',
      },
      { status: 503 }
    );
  }
}
