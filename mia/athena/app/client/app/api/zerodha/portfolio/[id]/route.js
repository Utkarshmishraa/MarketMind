import { NextResponse } from 'next/server';
const AI = () => `http://127.0.0.1:${process.env.AI_PORT || '8000'}`;

export async function DELETE(request, { params }) {
  const { id } = params;
  try {
    const res = await fetch(`${AI()}/zerodha/portfolio/${encodeURIComponent(id)}`, withLocalApiToken({
      method: 'DELETE',
      signal: AbortSignal.timeout(8000),
    }));
    const data = await res.json().catch(() => ({}));
    return NextResponse.json(data, { status: res.status });
  } catch (err) {
    return NextResponse.json({ detail: err?.message || 'Delete failed' }, { status: 500 });
  }
}
import { withLocalApiToken } from '@/lib/server-api-token.js';
