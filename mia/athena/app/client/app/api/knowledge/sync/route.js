import { NextResponse } from 'next/server';
import { withLocalApiToken } from '@/lib/server-api-token.js';

const AI = () => `http://127.0.0.1:${process.env.AI_PORT || '8000'}`;

function traceHeaders(request) {
  const h = new Headers();
  const rid = request.headers.get('x-request-id');
  const cid = request.headers.get('x-correlation-id');
  const page = request.headers.get('x-client-page');
  const action = request.headers.get('x-client-action');
  if (rid) h.set('x-request-id', rid);
  if (cid) h.set('x-correlation-id', cid);
  if (page) h.set('x-client-page', page);
  if (action) h.set('x-client-action', action);
  return h;
}

export async function POST(request) {
  try {
    const res = await fetch(`${AI()}/knowledge/sync`, withLocalApiToken({
      method: 'POST',
      cache: 'no-store',
      signal: AbortSignal.timeout(20000),
      headers: traceHeaders(request),
    }));
    const data = await res.json().catch(() => ({}));
    return NextResponse.json(data, { status: res.status });
  } catch {
    return NextResponse.json(
      { status: 'error', message: 'Knowledge sync proxy could not reach the AI service.' },
      { status: 503 }
    );
  }
}
