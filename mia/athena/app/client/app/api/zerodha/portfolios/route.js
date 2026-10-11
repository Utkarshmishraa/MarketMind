import { serverBackend } from '@/lib/server-backends.js';
import { NextResponse } from 'next/server';
const AI = () => serverBackend('athena');

function traceHeaders(request) {
  const h = new Headers();
  const rid = request.headers.get('x-request-id');
  const cid = request.headers.get('x-correlation-id');
  const page = request.headers.get('x-client-page') || (() => {
    try {
      const ref = request.headers.get('referer');
      return ref ? new URL(ref).pathname : '-';
    } catch {
      return '-';
    }
  })();
  const action = request.headers.get('x-client-action') || 'GET /api/zerodha/portfolios';
  if (rid) h.set('x-request-id', rid);
  if (cid) h.set('x-correlation-id', cid);
  if (page) h.set('x-client-page', page);
  if (action) h.set('x-client-action', action);
  return h;
}

export async function GET(request) {
  try {
    const res = await fetch(`${AI()}/zerodha/portfolios`, {
      cache: 'no-store',
      signal: AbortSignal.timeout(8000),
      headers: traceHeaders(request),
    });
    if (!res.ok) return NextResponse.json([]);
    return NextResponse.json(await res.json());
  } catch {
    return NextResponse.json([]);
  }
}
